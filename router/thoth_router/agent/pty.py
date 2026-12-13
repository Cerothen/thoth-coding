"""Processes on a pseudo-terminal, so prompts (getpass, the model picker) behave
exactly as they do in a real terminal."""

from __future__ import annotations

import fcntl
import os
import re
import secrets
import select
import signal
import struct
import subprocess
import termios
import threading
import time
from typing import Any

MAX_OUTPUT_CHARS = 512 * 1024
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][A-Z0-9]")


def spawn(argv: list[str], env: dict[str, str], rows: int = 40, cols: int = 120,
          cwd: str | None = None) -> tuple[subprocess.Popen, int, int]:
    """Starts argv with the PTY as its controlling terminal. Returns (process, master, slave)."""
    master, slave = os.openpty()
    set_size(master, rows, cols)

    def make_controlling_tty() -> None:
        # After setsid (start_new_session), claim the PTY so /dev/tty works for getpass.
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)

    process = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, env=env, cwd=cwd,
                               start_new_session=True, preexec_fn=make_controlling_tty, close_fds=True)
    return process, master, slave


def set_size(fd: int, rows: int, cols: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def echo_off(slave: int) -> bool:
    """True while the program reads a password (getpass turns echo off)."""
    try:
        return not termios.tcgetattr(slave)[3] & termios.ECHO
    except (termios.error, OSError):
        return False


def terminate(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=5)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def clean(text: str) -> str:
    """Plain text for the Hub's job window: no colours, no carriage-return redraws."""
    text = _ANSI.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
    return "".join(ch for ch in text if ch == "\n" or ch == "\t" or ch >= " ")


class Job:
    """A thoth command run for the Hub, with its output kept for polling."""

    def __init__(self, title: str, argv: list[str], user: str, env: dict[str, str]):
        self.id = secrets.token_hex(8)
        self.title = title
        self.user = user
        self.started = time.time()
        self.finished: float | None = None
        self.exit_code: int | None = None
        self.process, self._master, self._slave = spawn(argv, env)
        self._output = ""
        self._dropped = 0  # characters trimmed from the front once output passes the cap
        self._lock = threading.Lock()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        # The slave stays open here (to read its echo flag), so EOF never comes:
        # poll the process and drain what is left once it exits.
        while True:
            ready, _, _ = select.select([self._master], [], [], 0.3)
            if ready:
                try:
                    data = os.read(self._master, 65536)
                except OSError:
                    data = b""
                if data:
                    self._append(data.decode("utf-8", "replace"))
                    continue
            if self.process.poll() is not None and not ready:
                break
        self.exit_code = self.process.returncode
        self.finished = time.time()
        for fd in (self._master, self._slave):
            try:
                os.close(fd)
            except OSError:
                pass

    def _append(self, text: str) -> None:
        with self._lock:
            self._output += clean(text)
            overflow = len(self._output) - MAX_OUTPUT_CHARS
            if overflow > 0:
                self._output = self._output[overflow:]
                self._dropped += overflow

    @property
    def running(self) -> bool:
        return self.finished is None

    def send(self, text: str) -> None:
        if not self.running:
            raise ValueError("the command has already finished")
        os.write(self._master, (text + "\n").encode())

    def cancel(self) -> None:
        terminate(self.process)

    def snapshot(self, since: int = 0) -> dict[str, Any]:
        with self._lock:
            start = max(since - self._dropped, 0)
            text = self._output[start:]
            offset = self._dropped + len(self._output)
        return {
            "id": self.id, "title": self.title, "user": self.user, "running": self.running,
            "exit_code": self.exit_code, "output": text, "offset": offset,
            "secret_prompt": self.running and echo_off(self._slave),
        }
