"""Read-only Docker access for thoth's Docker MCP preset.

Usage: docker-readonly.py [--allow-write] -- <command> [args...]

Starts a private Unix socket that forwards only GET and HEAD requests to the
Docker socket, then runs the MCP server with DOCKER_HOST pointing at it. So
the agent can list containers, read logs and inspect things, but cannot
create, start, stop, exec into or delete anything, whatever its tools try.
Every forwarded request is sent with "Connection: close" so a kept-alive
connection cannot slip a second, unchecked request through.
--allow-write skips the proxy and runs the server against the real socket.
"""

import os
import socket
import subprocess
import sys
import tempfile
import threading

DOCKER_SOCKET = os.environ.get("THOTH_DOCKER_SOCKET", "/var/run/docker.sock")
ALLOWED_METHODS = {b"GET", b"HEAD"}
MAX_HEAD = 64 * 1024


def read_head(client: socket.socket) -> bytes:
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = client.recv(4096)
        if not chunk:
            return b""
        data += chunk
        if len(data) > MAX_HEAD:
            return b""
    return data


def refuse(client: socket.socket, method: str) -> None:
    body = ('{"message": "thoth: this Docker connection is read-only; %s requests are blocked"}' % method).encode()
    client.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Type: application/json\r\nConnection: close\r\n"
                   b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)


def pipe(source: socket.socket, target: socket.socket) -> None:
    try:
        while True:
            chunk = source.recv(65536)
            if not chunk:
                break
            target.sendall(chunk)
    except OSError:
        pass
    finally:
        try:
            target.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def handle(client: socket.socket) -> None:
    try:
        data = read_head(client)
        if not data:
            return
        head, rest = data.split(b"\r\n\r\n", 1)
        lines = head.split(b"\r\n")
        method = lines[0].split(b" ", 1)[0].upper()
        headers = [l for l in lines[1:] if not l.lower().startswith((b"connection:", b"upgrade:"))]
        if method not in ALLOWED_METHODS:
            refuse(client, method.decode(errors="replace"))
            return
        upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        upstream.connect(DOCKER_SOCKET)
        upstream.sendall(b"\r\n".join([lines[0], *headers, b"Connection: close"]) + b"\r\n\r\n" + rest)
        replies = threading.Thread(target=pipe, args=(upstream, client), daemon=True)
        replies.start()
        replies.join()
        upstream.close()
    except OSError:
        pass
    finally:
        client.close()


def listen(path: str) -> socket.socket:
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    os.chmod(path, 0o600)
    server.listen(16)
    return server


def serve(server: socket.socket) -> None:
    while True:
        client, _ = server.accept()
        threading.Thread(target=handle, args=(client,), daemon=True).start()


def main() -> int:
    args = sys.argv[1:]
    allow_write = "--allow-write" in args
    if "--" not in args:
        print(__doc__, file=sys.stderr)
        return 2
    command = args[args.index("--") + 1:]
    env = dict(os.environ)
    if allow_write:
        env["DOCKER_HOST"] = "unix://" + DOCKER_SOCKET
        return subprocess.call(command, env=env)
    folder = tempfile.mkdtemp(prefix="thoth-docker-ro-")
    path = os.path.join(folder, "docker.sock")
    # Listen before the server starts, so its first request finds the socket.
    threading.Thread(target=serve, args=(listen(path),), daemon=True).start()
    env["DOCKER_HOST"] = "unix://" + path
    try:
        return subprocess.call(command, env=env)
    finally:
        try:
            os.unlink(path)
            os.rmdir(folder)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
