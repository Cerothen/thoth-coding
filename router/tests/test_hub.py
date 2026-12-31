"""The Hub end to end: router -> Unix socket -> a real hub agent."""

from __future__ import annotations

import json
import os
import socket
import stat
import sys
import threading
from pathlib import Path
import time
import types
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import uvicorn
import yaml
from fastapi.testclient import TestClient

from thoth_router import hubconfig
from thoth_router.admin import cli
from thoth_router.agent import app as agent_app
from thoth_router.agent import services
from thoth_router.app import create_app
from thoth_router.config import Settings

CSRF = {"x-thoth-hub": "1"}
FAKE_CLI = """#!/usr/bin/env python3
import getpass, sys
print("args:", " ".join(sys.argv[1:]), flush=True)
secret = getpass.getpass("API key: ")
answer = input("Pick models [1]: ")
print(f"got key of length {len(secret)} and answer {answer!r}", flush=True)
print("Open https://example.test/oauth?x=1&y=2 to sign in", flush=True)
"""


@pytest.fixture
def hub(thoth_dirs, tmp_path, monkeypatch):
    paths = thoth_dirs
    (paths.hub_dir).mkdir(parents=True)
    config_file = paths.etc / "cliproxyapi" / "config.yaml"
    config_file.parent.mkdir()
    config_file.write_text("server:\n  port: 8317\naccess:\n  api-keys: [abc]\napi-keys:\n  claude:\n    - keys:\n        - api-key: sk-real\n")
    (paths.hub_dir / "services.json").write_text(json.dumps([
        {"name": "cliproxyapi", "title": "CLIProxyAPI", "unit": "thoth-cliproxyapi", "config": str(config_file),
         "component": "cliproxyapi"},
        {"name": "claude-code", "title": "Claude Code", "unit": "(none: run claude)", "config": "~/nowhere",
         "component": "claude-code"},
    ]))
    paths.router_keys_file.write_text("claude-code thk-secret\n")
    fake_cli = tmp_path / "fake-thoth"
    fake_cli.write_text(FAKE_CLI.replace("/usr/bin/env python3", sys.executable))
    fake_cli.chmod(fake_cli.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("THOTH_CLI", str(fake_cli))
    calls = []
    # Only the services module's systemctl calls are faked, not subprocess everywhere.
    fake_run = (lambda argv, **kw: calls.append(argv) or
                type("R", (), {"returncode": 0, "stdout": "ActiveState=active\nSubState=running\n", "stderr": ""})())
    monkeypatch.setattr(services, "subprocess", types.SimpleNamespace(run=fake_run))
    monkeypatch.setattr(services, "log_command", lambda unit, lines=100: [sys.executable, "-c", "print('line one'); print('line two')"])

    sock = tmp_path / "agent.sock"
    agent = agent_app.create_app(paths, password_check=lambda user, password: password == "right")
    server = uvicorn.Server(uvicorn.Config(agent, uds=str(sock), log_level="warning", ws="websockets-sansio"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if sock.exists():
            break
        time.sleep(0.05)

    routes = tmp_path / "routes.yaml"
    routes.write_text(yaml.safe_dump({"default_alias": "thoth-coordinator", "aliases": {}}))
    settings = Settings(etc_dir=paths.etc, var_dir=paths.var, routes_file=routes, keys_file=paths.router_keys_file,
                        ledger_file=tmp_path / "ledger.db", state_file=tmp_path / "state.json",
                        ollama_url="http://127.0.0.1:9", cliproxy_url="http://127.0.0.1:9",
                        hub_agent_socket=sock, hub_static_dir=tmp_path / "static")
    with TestClient(create_app(settings), base_url="http://hub.test") as client:
        client.paths, client.calls = paths, calls
        yield client
    server.should_exit = True
    thread.join(timeout=5)


def sign_in(client, password="right"):
    return client.post("/hub/login", json={"username": "root", "password": password})


def test_page_needs_sign_in(hub):
    assert "Sign in" in hub.get("/").text
    assert hub.get("/hub.json").status_code == 401
    assert hub.get("/hub/api/services/cliproxyapi").status_code == 401
    assert hub.get("/health").status_code == 200  # monitoring stays open


def test_branding_loads_before_sign_in(hub):
    page = hub.get("/").text
    for name in ("favicon.svg", "apple-touch-icon.png", "outfit.woff2"):
        assert f"hub/static/{name}" in page
        assert hub.get(f"/hub/static/{name}").status_code == 200


def test_hub_branding_matches_the_branding_folder():
    repo = Path(__file__).resolve().parents[2]
    static = repo / "router" / "thoth_router" / "static"
    copies = {"favicon.svg": "favicon.svg", "outfit.woff2": "fonts/outfit-latin.woff2", "outfit-license.txt": "fonts/OFL.txt"}
    for copy, original in copies.items():
        assert (static / copy).read_bytes() == (repo / "branding" / original).read_bytes()


def test_sign_in_and_out(hub, built_app):
    assert sign_in(hub, "wrong").status_code == 401
    response = sign_in(hub)
    assert response.status_code == 200
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "<title>Thoth Hub</title>" in hub.get("/").text
    data = hub.get("/hub.json").json()
    assert data["me"]["user"] == "root"
    hub.post("/hub/logout")
    assert hub.get("/hub.json").status_code == 401


def test_only_listed_users_may_sign_in(hub):
    response = hub.post("/hub/login", json={"username": "coder", "password": "right"})
    assert response.status_code == 401


def test_lockout_after_repeated_failures(hub):
    for _ in range(5):
        sign_in(hub, "wrong")
    assert sign_in(hub).status_code == 429


def test_service_details_mask_secrets_until_revealed(hub):
    sign_in(hub)
    details = hub.get("/hub/api/services/cliproxyapi").json()
    content = details["files"][0]["content"]
    assert "sk-real" not in content and "api-key: " + services.MASK in content
    assert details["secrets"]["CLIPROXY_CLIENT_KEY"] == services.MASK
    revealed = hub.get("/hub/api/services/cliproxyapi?reveal=true").json()
    assert "sk-real" in revealed["files"][0]["content"]
    assert revealed["secrets"]["CLIPROXY_CLIENT_KEY"] == "client-key"


def test_service_actions_need_csrf_header_and_a_thoth_unit(hub):
    sign_in(hub)
    assert hub.post("/hub/api/services/cliproxyapi/restart").status_code == 403
    assert hub.post("/hub/api/services/cliproxyapi/restart", headers=CSRF).status_code == 200
    assert ["systemctl", "restart", "--no-block", "thoth-cliproxyapi"] in hub.calls
    assert hub.post("/hub/api/services/cliproxyapi/reboot", headers=CSRF).status_code == 400
    assert hub.post("/hub/api/services/claude-code/stop", headers=CSRF).status_code == 400
    assert hub.post("/hub/api/services/nope/stop", headers=CSRF).status_code == 404


def test_live_log_streams(hub):
    sign_in(hub)
    with hub.stream("GET", "/hub/api/services/cliproxyapi/logs") as response:
        body = b"".join(response.iter_raw()).decode()
    assert "data: line one\n\n" in body and "data: line two" in body


def test_provider_job_prompts_for_secret_and_input(hub):
    sign_in(hub)
    catalog = hub.get("/hub/api/catalog").json()
    assert any(t["type"] == "openai-compatible" and t["needs_base_url"] for t in catalog["types"])
    bad = hub.post("/hub/api/jobs", headers=CSRF, json={"action": "add", "type": "claude", "name": "Bad Name"})
    assert bad.status_code == 400
    job = hub.post("/hub/api/jobs", headers=CSRF, json={"action": "add", "type": "claude", "name": "work", "tier": 1}).json()

    def wait_for(predicate):
        snap = {}
        for _ in range(100):
            snap = hub.get(f"/hub/api/jobs/{job['id']}").json()
            if predicate(snap):
                return snap
            time.sleep(0.05)
        raise AssertionError(snap)

    snap = wait_for(lambda s: s["secret_prompt"])  # getpass turned echo off
    assert "args: provider add claude --name work --tier 1" in snap["output"]
    hub.post(f"/hub/api/jobs/{job['id']}/input", headers=CSRF, json={"text": "sk-12345"})
    wait_for(lambda s: "Pick models" in s["output"] and not s["secret_prompt"])
    hub.post(f"/hub/api/jobs/{job['id']}/input", headers=CSRF, json={"text": "2"})
    snap = wait_for(lambda s: not s["running"])
    assert snap["exit_code"] == 0
    assert "got key of length 8 and answer '2'" in snap["output"]
    assert "sk-12345" not in snap["output"]  # never echoed
    assert "https://example.test/oauth?x=1&y=2" in snap["output"]


def test_jobs_only_for_known_providers(hub):
    sign_in(hub)
    response = hub.post("/hub/api/jobs", headers=CSRF, json={"action": "test", "name": "ghost"})
    assert response.status_code == 404


def test_terminal_is_off_by_default_and_works_when_on(hub):
    sign_in(hub)
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with hub.websocket_connect("/hub/api/terminal",
                                   headers={"cookie": f"thoth_hub={hub.cookies.get('thoth_hub')}"}) as ws:
            ws.receive_bytes()
    config = hubconfig.load(hub.paths.etc / "hub.yaml")
    config["terminal"]["enabled"] = True
    hubconfig.save(hub.paths.etc / "hub.yaml", config)
    cookie = {"cookie": f"thoth_hub={hub.cookies.get('thoth_hub')}"}
    with hub.websocket_connect("/hub/api/terminal", headers=cookie) as ws:
        ws.send_text(json.dumps({"resize": [30, 100]}))
        ws.send_bytes(b"echo hub-$((40+2))\n")
        seen = b""
        deadline = time.time() + 10
        while b"hub-42" not in seen and time.time() < deadline:
            seen += ws.receive_bytes()
        assert b"hub-42" in seen
        ws.send_bytes(b"exit\n")


def test_terminal_refuses_other_origins(hub):
    sign_in(hub)
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with hub.websocket_connect("/hub/api/terminal", headers={"origin": "http://evil.test",
                                   "cookie": f"thoth_hub={hub.cookies.get('thoth_hub')}"}) as ws:
            ws.receive_bytes()


# ---------- forward_auth and the CLI ----------

def test_forward_auth_rules():
    config = hubconfig.load(__import__("pathlib").Path("/nonexistent"))
    headers = {"Remote-User": "alice", "Remote-Groups": "devs,admins"}
    assert hubconfig.forward_auth_user(config, "10.0.0.2", headers) is None  # off by default
    config["forward_auth"].update(enabled=True, trusted_proxies=["10.0.0.0/24"], allowed_groups=["admins"])
    assert hubconfig.forward_auth_user(config, "10.0.0.2", headers) == "alice"
    assert hubconfig.forward_auth_user(config, "10.0.1.9", headers) is None  # not the proxy
    assert hubconfig.forward_auth_user(config, "10.0.0.2", {"Remote-User": "bob", "Remote-Groups": "devs"}) is None
    config["forward_auth"]["allowed_users"] = ["bob"]
    assert hubconfig.forward_auth_user(config, "10.0.0.2", {"remote-user": "bob"}) == "bob"


def test_hub_cli_edits_config(thoth_dirs, capsys):
    cli.main(["hub", "forward-auth", "on", "--trusted-proxies", "10.0.0.5", "--allowed-groups", "admins",
              "--user-header", "X-Forwarded-User"])
    cli.main(["hub", "terminal", "on"])
    config = hubconfig.load(thoth_dirs.etc / "hub.yaml")
    assert config["forward_auth"]["enabled"] and config["forward_auth"]["user_header"] == "X-Forwarded-User"
    assert config["terminal"]["enabled"]
    with pytest.raises(SystemExit):
        cli.main(["hub", "forward-auth", "on", "--trusted-proxies", ""])
    cli.main(["hub", "show"])
    assert "10.0.0.5" in capsys.readouterr().out


def test_pasted_callback_reaches_the_waiting_login():
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.handle_request, daemon=True).start()
    port = server.server_address[1]
    message = cli.deliver_callback(f"http://localhost:{port}/callback?code=abc&state=xyz")
    assert "delivered" in message and hits == ["/callback?code=abc&state=xyz"]
    assert "isn't the localhost" in cli.deliver_callback("https://evil.test/callback?code=1")
    server.server_close()


def test_debug_report_is_redacted_and_resettable(hub):
    sign_in(hub)
    (hub.paths.credentials_dir).mkdir(parents=True, exist_ok=True)
    (hub.paths.credentials_dir / "op.key").write_text("op-secret-value-123\n")
    hub.paths.providers_file.write_text("providers:\n  - name: op\n    note: op-secret-value-123 owner me@example.com\n")
    report = hub.get("/hub/api/debug").json()["report"]
    assert "# Thoth debug report" in report and "## Services" in report
    for secret in ("op-secret-value-123", "client-key", "mgmt", "thk-secret", "sk-real", "me@example.com"):
        assert secret not in report, secret
    assert hub.post("/hub/api/debug/reset").status_code == 403  # CSRF header required
    since = hub.post("/hub/api/debug/reset", headers=CSRF).json()["since"]
    assert hub.get("/hub/api/debug").json()["since"] == since


def test_redaction_patterns():
    from thoth_router.agent import debug
    text = ("Authorization: Bearer abc.def\nurl http://localhost:54545/callback?code=SECRETCODE&state=S1\n"
            "key sk-ant-oat01-ABCDEFGHIJKLMNOP\npassword: hunter22\n")
    out = debug.redact(text, set())
    for leaked in ("abc.def", "SECRETCODE", "S1", "ABCDEFGHIJKLMNOP", "hunter22"):
        assert leaked not in out, leaked


def test_provider_rows_and_toggle_jobs(hub):
    sign_in(hub)
    hub.paths.providers_file.write_text(yaml.safe_dump({"providers": [
        {"name": "op", "type": "oneprovider", "plan": "standard", "tier": 2, "enabled": False},
        {"name": "work", "type": "claude", "plan": "max", "tier": 1}]}))
    rows = {r["name"]: r for r in hub.get("/hub.json").json()["credentials"]["providers"]}
    assert rows["op"]["state"] == "disabled" and rows["work"]["state"] == "unchecked"
    job = hub.post("/hub/api/jobs", headers=CSRF, json={"action": "enable", "name": "op"}).json()
    for _ in range(100):
        snap = hub.get(f"/hub/api/jobs/{job['id']}").json()
        if "args:" in snap["output"]:
            break
        time.sleep(0.05)
    assert "args: provider enable op" in snap["output"]
    hub.post(f"/hub/api/jobs/{job['id']}/cancel", headers=CSRF)


def run_job(hub, body):
    job = hub.post("/hub/api/jobs", headers=CSRF, json=body)
    assert job.status_code == 200, job.text
    for _ in range(100):
        snap = hub.get(f"/hub/api/jobs/{job.json()['id']}").json()
        if not snap["running"]:
            return snap
        time.sleep(0.05)
    raise AssertionError("the job did not finish")


def test_bulk_job_runs_every_row_and_checks_them_first(hub, tmp_path, monkeypatch):
    sign_in(hub)
    hub.paths.providers_file.write_text(yaml.safe_dump({"providers": [
        {"name": n, "type": "claude", "plan": "max", "tier": 1} for n in ("one", "two")]}))
    cli = tmp_path / "bulk-thoth"
    cli.write_text('#!/bin/sh\necho "ran $*"\n[ "$3" != "one" ]\n')
    cli.chmod(0o755)
    monkeypatch.setenv("THOTH_CLI", str(cli))

    snap = run_job(hub, {"action": "bulk", "items": [
        {"action": "provider-set", "name": "one", "tier": 2, "privacy_ok": False},
        {"action": "disable", "name": "two"},
        {"action": "alias-set", "alias": "opus", "local_fallback": True}]})
    assert "ran provider set one --tier=2 --no-privacy-ok" in snap["output"]
    assert "ran provider disable two" in snap["output"]  # goes on after the failure of "one"
    # Only what was given is passed on, so the alias keeps its models and purpose.
    assert "ran alias set opus --local-fallback\n" in snap["output"]
    assert "3 changes, 1 failed" in snap["output"] and snap["exit_code"] == 1

    for items in ([], [{"action": "disable", "name": "one"}, {"action": "disable", "name": "nobody"}],
                  [{"action": "bulk", "items": []}], [{"action": "reauth", "name": "one"}],
                  [{"action": "provider-set", "name": "one"}], [{"action": "provider-set", "name": "one", "tier": 9}],
                  [{"action": "provider-set", "name": "one", "plan": "; rm -rf /"}]):
        assert hub.post("/hub/api/jobs", headers=CSRF, json={"action": "bulk", "items": items}).status_code in (400, 404), items


def test_expose_job_only_for_services_with_ports(hub):
    sign_in(hub)
    cards = json.loads((hub.paths.hub_dir / "services.json").read_text())
    cards[0]["port"] = 8317
    (hub.paths.hub_dir / "services.json").write_text(json.dumps(cards))
    ok = hub.post("/hub/api/jobs", headers=CSRF, json={"action": "expose", "service": "cliproxyapi", "mode": "all"})
    assert ok.status_code == 200 and ok.json()["title"] == "Listen: cliproxyapi -> all"
    hub.post(f"/hub/api/jobs/{ok.json()['id']}/cancel", headers=CSRF)
    for body in ({"service": "claude-code", "mode": "all"}, {"service": "cliproxyapi", "mode": "0.0.0.0"}):
        assert hub.post("/hub/api/jobs", headers=CSRF, json={"action": "expose", **body}).status_code == 400


def test_render_honours_listen_overrides(thoth_dirs, monkeypatch):
    from thoth_router.admin import render
    monkeypatch.setattr(render, "_systemctl", lambda *a: 0)
    (thoth_dirs.etc / "state.json").write_text(json.dumps({"components": {
        "cliproxyapi": {"version": "1", "listen": "all"}, "router": {"version": "1", "listen": "local"},
        "ollama": {"version": "1"}}}))
    render.render_all(thoth_dirs)
    config = yaml.safe_load(thoth_dirs.cliproxy_config.read_text())
    assert config["server"]["host"] == "0.0.0.0"
    cards = {c["name"]: c for c in json.loads((thoth_dirs.hub_dir / "services.json").read_text())}
    assert cards["router"]["bind"] == "127.0.0.1" and not cards["router"]["public"]
    assert cards["cliproxyapi"]["bind"] == "0.0.0.0" and cards["cliproxyapi"]["public"]
    assert cards["ollama"]["bind"] == "127.0.0.1" and cards["ollama"]["listen"] == "default"


def test_router_keys_managed_from_the_hub(hub, tmp_path, monkeypatch):
    sign_in(hub)
    keys = hub.get("/hub/api/keys").json()["keys"]
    assert keys == [{"client": "claude-code", "key": services.MASK, "builtin": True}]
    assert hub.get("/hub/api/keys?reveal=true").json()["keys"][0]["key"] == "thk-secret"
    # A stand-in for `thoth key add|remove` that edits the same file.
    fake = tmp_path / "fake-key-cli"
    fake.write_text(f"""#!{sys.executable}
import sys
path = {str(hub.paths.router_keys_file)!r}
lines = [l for l in open(path).read().splitlines() if l.strip()]
action, client = sys.argv[2], sys.argv[3]
if action == "add":
    lines.append(client + " thk-new-" + client)
else:
    lines = [l for l in lines if l.split()[0] != client]
open(path, "w").write("\\n".join(lines) + "\\n")
""")
    fake.chmod(0o755)
    monkeypatch.setenv("THOTH_CLI", str(fake))
    added = hub.post("/hub/api/keys", headers=CSRF, json={"client": "laptop"}).json()
    assert added == {"client": "laptop", "key": "thk-new-laptop"}
    assert hub.post("/hub/api/keys/claude-code/remove", headers=CSRF).status_code == 400
    assert hub.post("/hub/api/keys/laptop/remove", headers=CSRF).status_code == 200
    assert [k["client"] for k in hub.get("/hub/api/keys").json()["keys"]] == ["claude-code"]


def test_mcp_panel_lists_checks_disables_and_shows_logs(hub, tmp_path, monkeypatch):
    from thoth_router.agent import mcp
    sign_in(hub)
    home = tmp_path / "devhome"
    home.mkdir()
    config = {"mcpServers": {"context7": {"command": "npx", "args": ["-y", "@upstash/context7-mcp"]},
                             "gh": {"type": "http", "url": "https://mcp.example/", "headers": {"Authorization": "x"}}}}
    (home / ".claude.json").write_text(json.dumps(config))
    (home / ".local" / "bin").mkdir(parents=True)
    (home / ".local" / "bin" / "claude").write_text("")  # run_claude is faked below
    log_dir = home / ".cache" / "claude-cli-nodejs" / "-home-coder-app" / "mcp-logs-context7"
    log_dir.mkdir(parents=True)
    (log_dir / "a.jsonl").write_text(json.dumps({"debug": "Starting connection", "timestamp": "t1", "cwd": "/x"}) + "\n")
    monkeypatch.setattr(mcp, "_home", lambda user: home)
    monkeypatch.setattr(mcp, "_trust_check_dir", lambda user: home)
    calls = []

    def fake_claude(user, args, timeout=180, cwd=None, stdin=None):
        calls.append(args)
        if args[:2] == ["mcp", "list"]:
            out = "Checking MCP server health…\n\ncontext7: npx -y @upstash/context7-mcp - ✓ Connected\n" \
                  "gh: https://mcp.example/ (HTTP) - ✗ Failed to connect\n"
            return type("R", (), {"returncode": 0, "stdout": out, "stderr": ""})()
        if args[:2] == ["mcp", "remove"]:
            servers = json.loads((home / ".claude.json").read_text())
            servers["mcpServers"].pop(args[2])
            (home / ".claude.json").write_text(json.dumps(servers))
        if args[:2] == ["mcp", "add-json"]:
            servers = json.loads((home / ".claude.json").read_text())
            servers["mcpServers"][args[2]] = json.loads(stdin)
            (home / ".claude.json").write_text(json.dumps(servers))
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(mcp, "run_claude", fake_claude)
    listed = {m["name"]: m for m in hub.get("/hub/api/mcp?check=true").json()["servers"]}
    assert listed["context7"]["state"] == "ok" and listed["gh"]["state"] == "failing"
    assert listed["gh"]["config"]["headers"] == {"Authorization": services.MASK}
    assert hub.post("/hub/api/mcp/gh/disable", headers=CSRF).status_code == 200
    listed = {m["name"]: m for m in hub.get("/hub/api/mcp").json()["servers"]}
    assert listed["gh"]["state"] == "disabled" and not listed["gh"]["enabled"]
    assert hub.post("/hub/api/mcp/gh/enable", headers=CSRF).status_code == 200
    assert "gh" in json.loads((home / ".claude.json").read_text())["mcpServers"]
    with hub.stream("GET", "/hub/api/mcp/context7/logs") as response:
        for line in response.iter_lines():
            if line.startswith("data:"):
                assert "[debug] Starting connection" in line
                break


def test_mcp_custom_add_job_keeps_secrets_off_the_command_line(hub, tmp_path, monkeypatch):
    import pwd as pwd_module
    from thoth_router.agent import mcp
    sign_in(hub)
    home = tmp_path / "devhome"
    home.mkdir()
    monkeypatch.setattr(mcp, "dev_user", lambda paths: pwd_module.getpwuid(os.getuid()).pw_name)
    monkeypatch.setattr(mcp, "_home", lambda user: home)
    seen = {}

    def fake_add_job(paths, name, config, install="", files=None, client_secret="", replace=False):
        seen.update(name=name, config=config, client_secret=client_secret)
        return [sys.executable, "-c", "print('added')"]
    monkeypatch.setattr(mcp, "add_job", fake_add_job)
    job = hub.post("/hub/api/jobs", headers=CSRF, json={
        "action": "mcp-add", "name": "gh", "kind": "npx", "package": "@scope/srv@1.2", "args": "--read-only",
        "env": "TOKEN=abc"}).json()
    assert job["title"] == "Add MCP server gh"
    assert seen["config"] == {"type": "stdio", "command": "npx", "args": ["-y", "@scope/srv@1.2", "--read-only"],
                              "env": {"TOKEN": "abc"}}
    hub.post("/hub/api/jobs", headers=CSRF, json={
        "action": "mcp-add", "name": "remote", "kind": "http", "url": "https://mcp.example/mcp",
        "headers": "X-Team: core", "client_id": "cid", "client_secret": "shh", "callback_port": "8765"})
    assert seen["config"] == {"type": "http", "url": "https://mcp.example/mcp", "headers": {"X-Team": "core"},
                              "oauth": {"clientId": "cid", "callbackPort": 8765}}
    assert seen["client_secret"] == "shh"
    for bad in ({"kind": "http", "url": "file:///etc/passwd"}, {"kind": "npx", "package": "x; rm -rf /"},
                {"kind": "stdio", "command": ""}, {"kind": "http", "url": "https://x", "callback_port": "80"}):
        assert hub.post("/hub/api/jobs", headers=CSRF, json={"action": "mcp-add", "name": "x", **bad}).status_code == 400
    assert hub.post("/hub/api/jobs", headers=CSRF, json={"action": "mcp-add", "name": "a.b", "kind": "npx",
                                                          "package": "p"}).status_code == 400


def test_vnc_relay_needs_sign_in_and_pipes_bytes(hub):
    import socketserver

    class Echo(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.sendall(b"RFB 003.008\n")
            data = self.request.recv(100)
            self.request.sendall(b"echo:" + data)

    server = socketserver.TCPServer(("127.0.0.1", 0), Echo)
    threading.Thread(target=server.handle_request, daemon=True).start()
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with hub.websocket_connect("/hub/api/vnc") as ws:
            ws.receive_bytes()
    sign_in(hub)
    cookie = {"cookie": f"thoth_hub={hub.cookies.get('thoth_hub')}"}
    hub_settings_port(hub, server.server_address[1])
    with hub.websocket_connect("/hub/api/vnc", headers=cookie) as ws:
        assert ws.receive_bytes() == b"RFB 003.008\n"
        ws.send_bytes(b"hello")
        assert ws.receive_bytes() == b"echo:hello"
    server.server_close()


def hub_settings_port(client, port):
    # The vnc route closes over the Settings object; change its port in place.
    for route in client.app.routes:
        if getattr(route, "path", "") == "/hub/api/vnc":
            for cell in route.endpoint.__closure__ or []:
                value = cell.cell_contents
                if isinstance(value, Settings):
                    value.vnc_port = port


def test_mcp_presets_render_and_register_without_exposing_tokens(thoth_dirs, tmp_path, monkeypatch):
    import pwd as pwd_module
    from thoth_router.agent import mcp
    presets = mcp.load_presets(thoth_dirs)
    assert {"github", "gitea", "forgejo", "context7"} <= set(presets)
    home = tmp_path / "devhome"
    gh = mcp.render_preset(presets["github"], {"token": "ghp_x"}, home)
    assert gh == {"type": "http", "url": "https://api.githubcopilot.com/mcp/readonly",
                  "headers": {"Authorization": "Bearer ghp_x"}}
    gitea = mcp.render_preset(presets["gitea"], {"host": "https://git.example", "token": "t0k"}, home)
    assert gitea["command"] == f"{home}/go/bin/gitea-mcp" and gitea["args"][-1] == "https://git.example"
    assert gitea["env"] == {"GITEA_ACCESS_TOKEN": "t0k"}
    c7 = mcp.render_preset(presets["context7"], {}, home)
    assert c7["args"] == ["-y", "@upstash/context7-mcp"]  # empty optional key drops its flag
    with pytest.raises(mcp.McpError):
        mcp.render_preset(presets["forgejo"], {"url": "https://codeberg.org"}, home)  # token required

    me = pwd_module.getpwuid(os.getuid()).pw_name
    home.mkdir()
    monkeypatch.setattr(mcp, "dev_user", lambda paths: me)
    monkeypatch.setattr(mcp, "_home", lambda user: home)
    argv = mcp.preset_job(thoth_dirs, "gitea", "gitea-work", {"host": "https://git.example", "token": "t0k"})
    assert "t0k" not in " ".join(argv)
    pending = list((home / ".cache").glob("thoth-mcp-*.json"))
    assert len(pending) == 1 and oct(pending[0].stat().st_mode)[-3:] == "600"
    assert json.loads(pending[0].read_text())["env"]["GITEA_ACCESS_TOKEN"] == "t0k"
    assert "go install gitea.com/gitea/gitea-mcp@latest" in argv[-1]


def test_mcp_config_edit_keeps_masked_secrets(thoth_dirs, tmp_path, monkeypatch):
    from thoth_router.agent import mcp
    home = tmp_path / "devhome"
    home.mkdir()
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {
        "gitea": {"command": "gitea-mcp", "args": ["-t", "stdio"], "env": {"GITEA_ACCESS_TOKEN": "old", "DEBUG": "1"}}}}))
    monkeypatch.setattr(mcp, "_home", lambda user: home)
    calls = []

    def fake_claude(user, args, timeout=180, cwd=None, stdin=None):
        calls.append((args, stdin))
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(mcp, "run_claude", fake_claude)
    mcp.update_config(thoth_dirs, "gitea", {"env": {"GITEA_ACCESS_TOKEN": services.MASK, "DEBUG": None, "NEW": "v"},
                                            "args": ["-t", "stdio", "-d"]})
    assert calls[0][0][:2] == ["mcp", "remove"]
    added = json.loads(calls[1][1])
    assert added["env"] == {"GITEA_ACCESS_TOKEN": "old", "NEW": "v"} and added["args"][-1] == "-d"
    assert calls[1][0] == ["mcp", "add-json", "gitea", "-", "--scope", "user"]  # token via stdin only


def test_redact_masks_yaml_secret_lists():
    text = "access:\n  api-keys:\n  - SECRET1\n  - SECRET2\nother:\n- visible\napi-keys: [S3, S4]\n"
    out = services.redact(text)
    for leaked in ("SECRET1", "SECRET2", "S3", "S4"):
        assert leaked not in out
    assert "- visible" in out


def test_log_download_and_report_that_points_to_it(hub):
    sign_in(hub)
    file = hub.get("/hub/api/debug/logfile?window=15m").json()
    assert file["filename"].startswith("thoth-logs-") and file["filename"].endswith(".txt")
    assert "# thoth service logs, the last 15 minutes" in file["content"]
    assert hub.get("/hub/api/debug/logfile?window=1y").status_code == 400
    report = hub.get("/hub/api/debug?attach=" + file["filename"]).json()["report"]
    assert f"attached file {file['filename']}" in report
    assert hub.get("/hub/api/debug?attach=../etc/shadow").status_code == 400


def test_chat_lists_models_and_streams_through_the_agent(hub, monkeypatch):
    from thoth_router.agent import chat
    sign_in(hub)
    hub.paths.providers_file.write_text(yaml.safe_dump({"providers": [
        {"name": "op", "type": "openai-compatible", "plan": "custom", "tier": 2, "models": ["m1"],
         "base_url": "http://x/v1"},
        {"name": "off", "type": "openai-compatible", "plan": "custom", "tier": 2, "models": ["m1"], "enabled": False}]}))
    assert hub.get("/hub/api/chat/models?provider=op").json()["models"] == ["m1"]
    assert hub.get("/hub/api/chat/models?provider=off").status_code == 400

    seen = {}

    async def fake_stream(paths, upstream, messages):
        seen.update(upstream=upstream, messages=messages)
        yield b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\ndata: [DONE]\n\n'
    monkeypatch.setattr(chat, "stream", fake_stream)
    body = {"provider": "op", "model": "m1", "messages": [{"role": "user", "content": "hello"}]}
    assert hub.post("/hub/api/chat/stream", json=body).status_code == 403  # CSRF header required
    response = hub.post("/hub/api/chat/stream", json=body, headers=CSRF)
    assert response.status_code == 200 and '"hi"' in response.text
    assert seen["upstream"].endswith("m1") and seen["messages"][0]["content"] == "hello"
    bad = dict(body, model="not-offered")
    assert hub.post("/hub/api/chat/stream", json=bad, headers=CSRF).status_code == 400


def test_chat_stream_decodes_a_gzipped_gateway_reply_and_json_replies():
    import asyncio
    import gzip
    import httpx
    from thoth_router.agent import chat
    sse = b'data: {"choices":[{"delta":{"content":"Hello"}}]}\n\ndata: [DONE]\n\n'

    def gzipped(request):
        return httpx.Response(200, content=gzip.compress(sse),
                              headers={"content-type": "text/event-stream", "content-encoding": "gzip"})

    def plain_json(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "Hi there"}}]})

    async def collect(handler):
        out = b""
        async for chunk in chat.stream(_paths_with_key(), "m", [{"role": "user", "content": "x"}],
                                       transport=httpx.MockTransport(handler)):
            out += chunk
        return out.decode()

    assert collect_text(asyncio.run(collect(gzipped))) == "Hello"
    assert collect_text(asyncio.run(collect(plain_json))) == "Hi there"


def _paths_with_key():
    import tempfile
    from pathlib import Path
    from thoth_router.admin.paths import Paths
    root = Path(tempfile.mkdtemp())
    (root / "secrets.env").write_text("CLIPROXY_CLIENT_KEY=k\n")
    return Paths(etc=root, var=root, home=root)


def collect_text(sse_text):
    text = ""
    for line in sse_text.splitlines():
        if line.startswith("data:") and line[5:].strip() not in ("", "[DONE]"):
            text += json.loads(line[5:])["choices"][0]["delta"].get("content", "")
    return text


def test_subagents_list_edit_remove_reset_and_chat(hub, tmp_path, monkeypatch):
    import os
    import pwd
    import shutil
    from types import SimpleNamespace
    from thoth_router.agent import chat, subagents
    home = tmp_path / "devhome"
    me = pwd.getpwuid(os.getuid())
    monkeypatch.setattr(subagents, "_owner", lambda paths: SimpleNamespace(pw_dir=str(home), pw_uid=me.pw_uid, pw_gid=me.pw_gid))
    agents = home / ".claude" / "agents"
    agents.mkdir(parents=True)
    for template in (hub.paths.home / "templates" / "claude" / "agents").glob("*.md"):
        shutil.copy(template, agents / template.name)
    sign_in(hub)

    listed = {a["name"]: a for a in hub.get("/hub/api/agents").json()["agents"]}
    assert {"lookup", "triage", "specialist", "single-file-coder"} <= set(listed)
    assert listed["triage"]["model"] == "haiku" and not listed["triage"]["modified"]

    edit = dict(listed["triage"], model="thoth-review", description="Faster triage")
    assert hub.post("/hub/api/agents/triage/save", json=edit, headers=CSRF).status_code == 200
    listed = {a["name"]: a for a in hub.get("/hub/api/agents").json()["agents"]}
    assert listed["triage"]["model"] == "thoth-review" and listed["triage"]["modified"]

    assert hub.post("/hub/api/agents/triage/remove", headers=CSRF).status_code == 200
    listed = {a["name"]: a for a in hub.get("/hub/api/agents").json()["agents"]}
    assert listed["triage"].get("removed")
    assert "triage" in (agents / ".thoth-removed").read_text()
    assert hub.post("/hub/api/agents/triage/reset", headers=CSRF).status_code == 200
    assert (agents / "triage.md").exists() and "triage" not in (agents / ".thoth-removed").read_text()

    new = {"name": "sql-reviewer", "description": "Reviews SQL", "model": "thoth-review", "disallowedTools": "Edit, Write",
           "prompt": "You review SQL."}
    assert hub.post("/hub/api/agents/create", json=new, headers=CSRF).status_code == 200
    assert hub.post("/hub/api/agents/create", json=new, headers=CSRF).status_code == 409
    assert hub.post("/hub/api/agents/create", json=dict(new, name="Bad Name"), headers=CSRF).status_code == 400
    text = (agents / "sql-reviewer.md").read_text()
    assert text.startswith("---\nname: sql-reviewer\n") and "disallowedTools: Edit, Write" in text

    seen = {}

    async def fake_stream(paths, model, messages, transport=None, url="", key=None):
        seen.update(model=model, messages=messages, url=url)
        yield b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
    monkeypatch.setattr(chat, "stream", fake_stream)
    response = hub.post("/hub/api/agents/sql-reviewer/chat/stream", headers=CSRF,
                        json={"messages": [{"role": "user", "content": "check this"}]})
    assert response.status_code == 200 and '"ok"' in response.text
    assert seen["model"] == "thoth-review" and seen["url"] == chat.ROUTER_CHAT_URL
    assert seen["messages"][0] == {"role": "system", "content": "You review SQL."}


def test_every_mcp_preset_documents_its_risk_and_renders(thoth_dirs, tmp_path):
    from thoth_router.agent import mcp
    presets = mcp.load_presets(thoth_dirs)
    assert len(presets) >= 33
    for name, spec in presets.items():
        for key in ("label", "category", "vendor", "description", "purpose", "risks", "access", "safe_defaults", "docs"):
            assert spec.get(key), f"{name} lacks {key}"
        assert spec["risk_level"] in mcp.RISK_LEVELS
        values = {f["key"]: (f["options"][0]["value"] if f.get("type") == "choice" else "x")
                  for f in spec.get("fields", []) if f.get("required") and f.get("default") is None}
        values["confirm_risk"] = "yes"
        config = mcp.render_preset(spec, values, tmp_path, name)
        assert "{{" not in json.dumps(config), name
        assert config.get("url") or config.get("command")


def test_mcp_preset_safe_defaults_and_guards(thoth_dirs, tmp_path):
    from thoth_router.agent import mcp
    presets = mcp.load_presets(thoth_dirs)
    fetch = mcp.render_preset(presets["fetch"], {}, tmp_path)
    assert fetch["args"] == ["mcp-server-fetch"]  # the server's own private-address guard stays on
    fetch = mcp.render_preset(presets["fetch"], {"allow_private": "true", "allowed_hosts": "docs.lan"}, tmp_path)
    assert fetch["args"] == ["mcp-server-fetch", "--allow-private-ips", "--allowed-hosts", "docs.lan"]
    docker = mcp.render_preset(presets["docker"], {"confirm_risk": "yes"}, tmp_path, "docker", tmp_path)
    assert "--allow-write" not in docker["args"] and docker["args"][-2:] == ["uvx", "mcp-server-docker"]
    with pytest.raises(mcp.McpError, match="confirm"):
        mcp.render_preset(presets["docker"], {}, tmp_path)
    with pytest.raises(mcp.McpError, match="live"):
        mcp.render_preset(presets["stripe"], {"api_key": "rk_live_abc", "confirm_risk": "yes"}, tmp_path)
    with pytest.raises(mcp.McpError, match="full live secret"):
        mcp.render_preset(presets["stripe"], {"api_key": "sk_live_abc", "allow_live": "true", "confirm_risk": "yes"}, tmp_path)
    stripe = mcp.render_preset(presets["stripe"], {"api_key": "rk_test_abc", "confirm_risk": "yes"}, tmp_path)
    assert stripe["headers"] == {"Authorization": "Bearer rk_test_abc"}
    assert "headers" not in mcp.render_preset(presets["stripe"], {"confirm_risk": "yes"}, tmp_path)  # OAuth instead
    supa = mcp.render_preset(presets["supabase"], {"project_ref": "abc"}, tmp_path)
    assert supa["url"] == "https://mcp.supabase.com/mcp?project_ref=abc&read_only=true"
    atl = mcp.render_preset(presets["atlassian"], {"email": "me@x.io", "api_token": "t"}, tmp_path)
    assert atl["headers"]["Authorization"] == "Basic bWVAeC5pbzp0"
    slack = mcp.render_preset(presets["slack"], {"client_id": "c", "client_secret": "s"}, tmp_path)
    assert "chat:write" not in slack["oauth"]["scopes"] and slack["oauth"]["callbackPort"] == 8766
    files = mcp.render_files(presets["kubernetes"], {"confirm_risk": "yes"}, tmp_path, "k8s")
    assert files[0][0] == f"{tmp_path}/.config/thoth-mcp/k8s.toml"
    assert "read_only = true" in files[0][1] and f'kubeconfig = "{tmp_path}/.kube/config"' in files[0][1]
    aws = mcp.render_preset(presets["aws"], {}, tmp_path)
    assert aws["env"]["READ_OPERATIONS_ONLY"] == "true" and aws["args"] == ["awslabs.aws-api-mcp-server@latest"]


def test_mcp_preset_job_writes_private_files_and_passes_the_oauth_secret_by_file(thoth_dirs, tmp_path, monkeypatch):
    import pwd as pwd_module
    from thoth_router.agent import mcp
    home = tmp_path / "devhome"
    home.mkdir()
    monkeypatch.setattr(mcp, "dev_user", lambda paths: pwd_module.getpwuid(os.getuid()).pw_name)
    monkeypatch.setattr(mcp, "_home", lambda user: home)
    argv = mcp.preset_job(thoth_dirs, "slack", "slack-work", {"client_id": "cid", "client_secret": "topsecret"})
    script = argv[-1]
    assert "topsecret" not in " ".join(argv) and "--client-secret" in script and "MCP_CLIENT_SECRET" in script
    secrets_files = list((home / ".cache").glob("thoth-mcp-*.secret"))
    assert secrets_files and secrets_files[0].read_text() == "topsecret"
    argv = mcp.preset_job(thoth_dirs, "kubernetes", "k8s", {"confirm_risk": "yes"})
    assert f"{home}/.config/thoth-mcp/k8s.toml" in argv[-1]
    argv = mcp.preset_job(thoth_dirs, "memory", "mem", {})
    assert f"mkdir -p {home}/.local/share/thoth-mcp/" in argv[-1]
    assert mcp.login_job(thoth_dirs, "slack-work")[-3:] == ["mcp", "login", "slack-work"]


def test_docker_readonly_proxy_passes_reads_and_blocks_writes(tmp_path):
    import socket
    import subprocess as sp
    upstream_path = str(tmp_path / "docker.sock")
    upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    upstream.bind(upstream_path)
    upstream.listen(4)

    def fake_docker():
        while True:
            try:
                conn, _ = upstream.accept()
            except OSError:
                return
            request = conn.recv(4096)
            body = b'{"seen": "' + request.split(b" ")[1] + b'"}'
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
            conn.close()
    threading.Thread(target=fake_docker, daemon=True).start()
    client = (
        "import os, socket\n"
        "path = os.environ['DOCKER_HOST'][len('unix://'):]\n"
        "for line in ('GET /containers/json HTTP/1.1', 'POST /containers/x/kill HTTP/1.1'):\n"
        "    s = socket.socket(socket.AF_UNIX); s.connect(path)\n"
        "    s.sendall((line + '\\r\\nHost: docker\\r\\n\\r\\n').encode())\n"
        "    print(s.recv(4096).decode().splitlines()[0])\n"
    )
    script = Path(__file__).resolve().parents[2] / "templates" / "mcp" / "docker-readonly.py"
    result = sp.run([sys.executable, str(script), "--", sys.executable, "-c", client], capture_output=True, text=True,
                    timeout=20, env={**os.environ, "THOTH_DOCKER_SOCKET": upstream_path})
    upstream.close()
    lines = result.stdout.split("\n")
    assert lines[0].startswith("HTTP/1.1 200"), result.stderr
    assert lines[1].startswith("HTTP/1.1 403"), result.stdout


def test_models_job_passes_hub_checkboxes_and_detection_endpoint(hub, monkeypatch):
    from thoth_router.admin import discover
    sign_in(hub)
    hub.paths.providers_file.write_text(yaml.safe_dump({"providers": [
        {"name": "op", "type": "oneprovider", "plan": "standard", "tier": 2}]}))
    monkeypatch.setattr(discover, "discover", lambda *a: ["m1", "m2"])
    detected = hub.get("/hub/api/providers/op/models").json()
    assert detected["available"] == ["m1", "m2"] and detected["blocked"] == {} and detected["suggested"]
    assert hub.get("/hub/api/providers/ghost/models").status_code == 404
    bad = hub.post("/hub/api/jobs", headers=CSRF, json={"action": "models", "name": "op", "models": ["m1; rm"]})
    assert bad.status_code == 400
    refresh = hub.post("/hub/api/jobs", headers=CSRF, json={"action": "models-refresh"})
    assert refresh.status_code == 200
    hub.post(f"/hub/api/jobs/{refresh.json()['id']}/cancel", headers=CSRF)
    job = hub.post("/hub/api/jobs", headers=CSRF, json={"action": "models", "name": "op", "models": ["m1", "m2"]}).json()
    for _ in range(100):
        snap = hub.get(f"/hub/api/jobs/{job['id']}").json()
        if "args:" in snap["output"]:
            break
        time.sleep(0.05)
    assert "args: provider models op --choose --pick m1,m2" in snap["output"]
    hub.post(f"/hub/api/jobs/{job['id']}/cancel", headers=CSRF)


@pytest.fixture
def built_app(tmp_path, monkeypatch):
    """Stands in for the web app, which only `npm run build` in router/web makes."""
    from thoth_router import hub as hub_module
    folder = tmp_path / "app"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text('<!doctype html><html lang="en"><title>Thoth Hub</title></html>')
    (folder / "assets" / "index-abc.js").write_text("run()")
    (tmp_path / "outside.js").write_text("secret")
    monkeypatch.setattr(hub_module, "APP_DIR", folder)
    return folder


def test_app_files_are_served_only_from_their_folder(hub, built_app):
    answer = hub.get("/hub/static/app/assets/index-abc.js")
    assert answer.text == "run()" and "javascript" in answer.headers["content-type"]
    assert "immutable" in answer.headers["cache-control"]
    assert hub.get("/hub/static/app/assets/index-old.js").status_code == 404
    assert hub.get("/hub/static/app/%2e%2e/outside.js").status_code == 404
    assert hub.get("/hub/static/app/assets").status_code == 404


def test_the_hub_says_so_when_its_pages_were_not_built(hub, built_app):
    sign_in(hub)
    (built_app / "index.html").unlink()
    page = hub.get("/")
    assert page.status_code == 200 and "thoth install" in page.text


def test_theme_and_language_are_shared_by_everyone(hub, built_app):
    look = {"theme": "ink", "language": "en", "scheme": "dark"}
    assert hub.post("/hub/api/appearance", headers=CSRF, json=look).status_code == 401
    assert "color-scheme:light dark" in hub.get("/").text  # nothing chosen: as the device
    sign_in(hub)
    assert hub.get("/hub.json").json()["me"]["appearance"] == {"theme": "", "language": "", "scheme": ""}
    assert hub.post("/hub/api/appearance", headers=CSRF, json=look).status_code == 200
    assert hub.get("/hub.json").json()["me"]["appearance"] == look
    assert '<html data-theme="ink" data-language="en" data-scheme="dark" lang="en">' in hub.get("/").text
    assert hubconfig.load(hub.paths.etc / "hub.yaml")["login_users"] == ["root"]  # the rest is kept
    for wrong in ({"theme": '"><script>'}, {"scheme": "blue"}):
        assert hub.post("/hub/api/appearance", headers=CSRF, json=wrong).status_code == 400
    # Another browser gets the same look, already on the sign-in page.
    hub.cookies.clear()
    assert "color-scheme:dark" in hub.get("/").text


def test_ollama_model_info_and_job(hub):
    sign_in(hub)
    (hub.paths.home / "templates" / "ollama").mkdir(parents=True, exist_ok=True)
    (hub.paths.home / "templates" / "ollama" / "suggestions.tsv").write_text("# tag\tsize\tnote\nqwen3:4b\tsmaller\tfast\n")
    (hub.paths.home / "versions.lock").write_text("OLLAMA_COORDINATOR_BASE=qwen3.5:9b\n")
    info = hub.get("/hub/api/ollama/model").json()
    assert info["model"] == "qwen3.5:9b" and info["suggestions"][0]["tag"] == "qwen3:4b"
    assert hub.post("/hub/api/jobs", headers=CSRF, json={"action": "ollama-model", "model": "x; rm"}).status_code == 400
    job = hub.post("/hub/api/jobs", headers=CSRF, json={"action": "ollama-model", "model": "qwen3:4b"}).json()
    for _ in range(100):
        snap = hub.get(f"/hub/api/jobs/{job['id']}").json()
        if "args:" in snap["output"]:
            break
        time.sleep(0.05)
    assert "args: ollama model qwen3:4b" in snap["output"]
    hub.post(f"/hub/api/jobs/{job['id']}/cancel", headers=CSRF)


def test_thoth_mcp_server_follows_hub_access(hub, monkeypatch):
    from thoth_router.agent import thoth_mcp
    ran = []
    monkeypatch.setattr(thoth_mcp, "_thoth", lambda argv: ran.append(argv) or "ok")
    key = {"authorization": "Bearer thk-secret"}
    hub.paths.providers_file.write_text(yaml.safe_dump({"providers": [
        {"name": "op", "type": "oneprovider", "plan": "standard", "tier": 2}]}))

    def rpc(method, params=None, headers=key):
        return hub.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})

    assert rpc("tools/list", headers={}).status_code == 401  # router key required
    init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}}).json()
    assert init["result"]["serverInfo"]["name"] == "thoth"
    assert hub.post("/mcp", headers=key, json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
    names = {t["name"] for t in rpc("tools/list").json()["result"]["tools"]}
    assert "thoth_providers" in names and "thoth_provider_update" not in names  # read-only by default
    result = rpc("tools/call", {"name": "thoth_providers", "arguments": {}}).json()["result"]
    assert result["structuredContent"]["providers"][0]["name"] == "op"
    for tool in ("thoth_status", "thoth_usage", "thoth_routing"):
        assert not rpc("tools/call", {"name": tool, "arguments": {}}).json()["result"].get("isError"), tool
    # No dev user in tests: the tool reports it instead of failing the request.
    missing = rpc("tools/call", {"name": "thoth_subagents", "arguments": {}}).json()["result"]
    assert missing["isError"] and "dev user" in missing["content"][0]["text"]
    denied = rpc("tools/call", {"name": "thoth_provider_update", "arguments": {"name": "op", "tier": 1}}).json()["result"]
    assert denied["isError"] and "Thoth MCP" in denied["content"][0]["text"]

    # A browser can't reach the server through the Hub proxy, even signed in.
    sign_in(hub)
    assert hub.post("/hub/api/thoth-mcp", headers={**CSRF, "x-thoth-mcp-client": "claude-code"},
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 401

    # The Hub tab grants write for this client and turns usage off.
    access = hub.get("/hub/api/thoth-mcp/access").json()
    assert access["clients"] == ["claude-code"] and access["access"]["defaults"]["usage"] == "read"
    saved = hub.post("/hub/api/thoth-mcp/access", headers=CSRF, json={
        "defaults": {"usage": "off"}, "clients": {"claude-code": {"providers": "write", "routing": "default"}}})
    assert saved.status_code == 200
    assert hub.post("/hub/api/thoth-mcp/access", headers=CSRF, json={"defaults": {"usage": "all"}}).status_code == 400
    names = {t["name"] for t in rpc("tools/list").json()["result"]["tools"]}
    assert "thoth_provider_update" in names and "thoth_usage" not in names
    done = rpc("tools/call", {"name": "thoth_provider_update", "arguments": {"name": "op", "tier": 1}}).json()["result"]
    assert not done.get("isError") and ran == [["provider", "set", "op", "--tier", "1"]]


def test_code_server_certificate_download(hub):
    sign_in(hub)
    assert hub.get("/hub/api/code-server/cert").status_code == 404
    (hub.paths.etc / "code-server").mkdir()
    (hub.paths.etc / "code-server" / "tls.crt").write_text("-----BEGIN CERTIFICATE-----\nAAA\n-----END CERTIFICATE-----\n")
    response = hub.get("/hub/api/code-server/cert")
    assert response.status_code == 200 and "BEGIN CERTIFICATE" in response.text
    assert "thoth-code-server.crt" in response.headers["content-disposition"]
    # Caddy's certificate comes from the same endpoint; nothing else does.
    (hub.paths.etc / "caddy").mkdir()
    (hub.paths.etc / "caddy" / "tls.crt").write_text("-----BEGIN CERTIFICATE-----\nBBB\n-----END CERTIFICATE-----\n")
    assert "thoth-caddy.crt" in hub.get("/hub/api/caddy/cert").headers["content-disposition"]
    assert hub.get("/hub/api/router/cert").status_code == 404


def test_code_server_card_is_https_only_when_turned_on():
    from thoth_router.admin import render
    on = render.build_services({"code-server": {"version": "4", "tls": "on"}}, "0.0.0.0", "coder", False)[0]
    assert on["scheme"] == "https" and on["probe"].startswith("https://") and on["links"][0]["hub"] == "code-server/cert"
    off = render.build_services({"code-server": {"version": "4"}}, "0.0.0.0", "coder", False)[0]
    assert "scheme" not in off and off["probe"].startswith("http://")


def test_caddy_card_and_https_links_next_to_the_port_links():
    from thoth_router.admin import render
    components = {"caddy": {"version": "2"}, "router": {"version": "1"}, "cloudcli": {"version": "1"},
                  "cliproxyapi": {"version": "8"}}
    cards = {c["name"]: c for c in render.build_services(components, "0.0.0.0", "coder", False)}
    assert cards["caddy"]["scheme"] == "https" and cards["caddy"]["links"][0]["hub"] == "caddy/cert"
    assert [l["https"] for l in cards["router"]["links"]] == ["/hub/", "/v1"]
    assert cards["cloudcli"]["links"] == [{"label": "Over HTTPS", "https": ":3443/.thoth/login"}]
    # The management panel's direct port link stays; the Caddy ones are added after it.
    assert cards["cliproxyapi"]["links"][0]["path"] == "/management.html"
    assert cards["cliproxyapi"]["links"][-1]["https"] == "/proxyadmin"
    # Caddy kept to loopback (thoth expose caddy local): no HTTPS links.
    local = render.build_services({**components, "caddy": {"version": "2", "listen": "local"}}, "0.0.0.0", "coder", False)
    assert not any(l.get("https") for c in local for l in c.get("links") or [])
    # No Caddy, no HTTPS links.
    plain = render.build_services({"router": {"version": "1"}}, "0.0.0.0", "coder", False)
    assert "links" not in plain[0]


def test_thoth_mcp_registration_status_and_register(hub, monkeypatch, tmp_path):
    from thoth_router.agent import mcp as agent_mcp
    sign_in(hub)
    home = tmp_path / "devhome"
    home.mkdir()
    monkeypatch.setattr(agent_mcp, "_home", lambda user: home)
    status = hub.get("/hub/api/thoth-mcp/access").json()["registration"]
    assert status["registered"] is False and "not in Claude Code" in status["problem"]
    calls = []

    def fake_run(user, args, timeout=180, cwd=None, stdin=None):
        calls.append(args)
        if args[:2] == ["mcp", "add"]:
            (home / ".claude.json").write_text(json.dumps({"mcpServers": {"thoth": {
                "type": "http", "url": args[7], "headers": {"Authorization": args[-1].split(": ", 1)[1]}}}}))
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(agent_mcp, "run_claude", fake_run)
    done = hub.post("/hub/api/thoth-mcp/register", headers=CSRF, json={}).json()
    assert done["registered"] and done["key_ok"] and done["url"] == "http://127.0.0.1:4000/mcp"
    assert calls[-1][:6] == ["mcp", "add", "--scope", "user", "--transport", "http"]


def test_playwright_untrusted_certs_option_makes_claude_code_ask(thoth_dirs, tmp_path, monkeypatch):
    import pwd as pwd_module
    import subprocess
    from thoth_router.agent import mcp
    home = tmp_path / "devhome"
    home.mkdir()
    monkeypatch.setattr(mcp, "dev_user", lambda paths: pwd_module.getpwuid(os.getuid()).pw_name)
    monkeypatch.setattr(mcp, "_home", lambda user: home)
    strict = mcp.preset_job(thoth_dirs, "playwright", "pw", {})
    assert "permissions.ask" not in strict[-1]
    loose = mcp.preset_job(thoth_dirs, "playwright", "pw-lab", {"ignore_https_errors": "true"})
    assert "permissions.ask" in loose[-1]
    config = mcp.render_preset(mcp.load_presets(thoth_dirs)["playwright"], {"ignore_https_errors": "true"}, home)
    assert mcp.accepts_untrusted_certs(config)
    # The step itself keeps the user's own rules and adds ours once.
    claude_dir = home / ".claude"
    claude_dir.mkdir()
    (claude_dir / "settings.json").write_text(json.dumps({"permissions": {"ask": ["Bash(git push *)"]}, "model": "m"}))
    for _ in range(2):
        subprocess.run(["bash", "-c", mcp._ask_rules_step("pw-lab")], env={"HOME": str(home), "PATH": os.environ["PATH"]},
                       check=True, capture_output=True)
    settings = json.loads((claude_dir / "settings.json").read_text())
    assert settings["model"] == "m"
    assert sorted(settings["permissions"]["ask"]) == sorted(["Bash(git push *)", *mcp.untrusted_ask_rules("pw-lab")])


def test_untrusted_browser_guard_asks_for_hostnames_and_allows_ip_addresses(tmp_path):
    import subprocess
    from pathlib import Path
    hook = Path(__file__).resolve().parents[2] / "templates" / "claude" / "untrusted-browser-guard.sh"
    (tmp_path / ".claude.json").write_text(json.dumps({"mcpServers": {
        "playwright": {"command": "npx", "args": ["@playwright/mcp"]},
        "playwright-insecure": {"command": "npx", "args": ["@playwright/mcp", "--ignore-https-errors"]},
    }}))

    def decision(tool, url=None):
        payload = {"tool_name": tool, "tool_input": {"url": url} if url else {"action": "list"}}
        result = subprocess.run(["bash", str(hook)], input=json.dumps(payload), capture_output=True, text=True,
                                env={"HOME": str(tmp_path), "PATH": os.environ["PATH"]}, check=True)
        return json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"] if result.stdout.strip() else None

    insecure = "mcp__playwright-insecure__browser_navigate"
    assert decision(insecure, "https://10.20.20.1:8443/login") == "allow"
    assert decision(insecure, "https://admin:pw@192.168.1.1/") == "allow"
    assert decision(insecure, "https://[fd00::1]:8443/") == "allow"
    assert decision(insecure, "https://router.lan:8443/") == "ask"
    assert decision(insecure, "https://10.20.20.1.evil.example/") == "ask"
    assert decision("mcp__playwright-insecure__browser_tabs") is None  # no URL, no site opened
    assert decision("mcp__playwright__browser_navigate", "https://example.com") is None  # checks certificates


def test_debug_window_defaults_to_the_shorter_of_15_minutes_and_the_last_clear(thoth_dirs):
    from thoth_router.agent import debug
    now = 1_800_000_000.0
    start, described = debug.window_start(thoth_dirs, "auto", now)
    assert start == now - 900 and described == "the last 15 minutes"  # never cleared
    debug.marker_file(thoth_dirs).parent.mkdir(parents=True, exist_ok=True)
    debug.marker_file(thoth_dirs).write_text(f"{now - 300}\n")
    start, described = debug.window_start(thoth_dirs, "auto", now)
    assert start == now - 300 and "last clear" in described
    debug.marker_file(thoth_dirs).write_text(f"{now - 7200}\n")
    assert debug.window_start(thoth_dirs, "auto", now)[0] == now - 900
    assert debug.window_start(thoth_dirs, "reset", now)[0] == now - 7200
    assert debug.window_start(thoth_dirs, "6h", now)[0] == now - 6 * 3600
    with pytest.raises(ValueError):
        debug.window_start(thoth_dirs, "1y", now)


def run_access_hook(etc, home, payload, **env):
    """Runs the hook as Claude Code does; returns its hookSpecificOutput."""
    import subprocess
    from pathlib import Path
    hook = Path(__file__).resolve().parents[2] / "templates" / "claude" / "tool-access-guard.py"
    result = subprocess.run([sys.executable, str(hook)], input=json.dumps(payload), capture_output=True, text=True, check=True,
                            env={"PATH": os.environ["PATH"], "HOME": str(home), "THOTH_ETC": str(etc),
                                 "ANTHROPIC_MODEL": "thoth-coordinator", **env})
    return json.loads(result.stdout)["hookSpecificOutput"] if result.stdout.strip() else {}


def test_default_tool_access_refuses_only_the_coordinators_edits(tmp_path):
    def decision(payload, **env):
        return run_access_hook(tmp_path, tmp_path, payload, **env).get("permissionDecision")

    edit = {"tool_name": "Edit", "tool_input": {"file_path": "a.py"}}
    assert decision(edit) == "deny"
    assert decision({**edit, "agent_id": "a1", "agent_type": "single-file-coder"}) is None
    assert decision(edit, THOTH_COORDINATOR_MAY_EDIT="1") is None
    assert decision({**edit, "model": "claude-sonnet-5-5"}) is None
    assert decision({"tool_name": "mcp__serena__replace_content", "tool_input": {}}) == "deny"
    assert decision({"tool_name": "mcp__serena__find_symbol", "tool_input": {}}) is None

    def bash(command):
        return decision({"tool_name": "Bash", "tool_input": {"command": command}})
    for writes in ("sed -i 's/a/b/' x.py", "echo hi > notes.md", "cat a >> b.txt", "ls | tee out.txt", "perl -pi -e 's/a/b/' f"):
        assert bash(writes) == "deny", writes
    for reads in ("git status", "pytest -q 2>&1 | tail", "ls > /dev/null", "grep -n foo src/x.py", "make test 2>/dev/null"):
        assert bash(reads) is None, reads

    (tmp_path / "tool-access.json").write_text("{broken")
    assert decision(edit) == "deny"


def test_tool_access_layers_and_rules():
    from thoth_router.admin.toolaccess import guard
    settings = {
        "default": {"web": "ask"},
        "models": {"thoth-coordinator": {"files": "allow", "bash": "deny", "rules": {"allow": ["Bash(git *)", "Bash(ls)"]}},
                   "opus": {"bash": "auto"}, "claude-*": {"mcp": "deny", "rules": {"allow": ["mcp__searxng__*"]}}},
        "agents": {"triage": {"bash": "ask", "rules": {"deny": ["Bash(git push *)"]}}},
    }

    def mode(tool, value="", model="thoth-coordinator", agent=""):
        key = "command" if tool == "Bash" else "file_path"
        return guard.decide(guard.access_for(settings, model, agent), tool, {key: value})[0]

    assert mode("Edit", "a.py") == "allow"
    assert mode("WebSearch") == "ask"
    # Exceptions must cover every command of the line, and don't lift the files setting.
    assert mode("Bash", "git status && ls") == "allow"
    for refused in ("git status; rm -rf x", "git log $(rm x)", "git log `rm x`", "make", "git status\nrm x", "git status & rm x"):
        assert mode("Bash", refused) == "deny", refused
    assert mode("Bash", "echo hi > a", model="opus") == "allow"  # the stricter of bash auto and files allow
    assert mode("Bash", "make", model="opus[1m]") == "auto"
    assert mode("Bash", "make", model="opus", agent="triage") == "ask"
    # Never rules hit when any command of the line matches.
    assert mode("Bash", "cd x && git push origin dev", agent="triage") == "deny"
    assert mode("Bash", "git push", agent="triage") == "deny"
    # A sub-agent that inherits the coordinator's model isn't held to the coordinator's entry.
    assert mode("Bash", "make", agent="general-purpose") == "allow"
    assert mode("mcp__github__list_issues", model="claude-sonnet-5-5") == "deny"
    assert mode("mcp__searxng__searxng_web_search", model="claude-sonnet-5-5") == "allow"


def test_changed_tool_access_is_told_once_per_change(tmp_path):
    def note(event, **extra):
        return run_access_hook(tmp_path, tmp_path, {"hook_event_name": event, "session_id": "s1", **extra}).get("additionalContext")

    assert note("SessionStart") is None and note("UserPromptSubmit") is None  # defaults: CLAUDE.md already says it
    settings = tmp_path / "tool-access.json"
    settings.write_text(json.dumps({"default": {}, "models": {}, "agents": {"triage": {"web": "deny"}}}))
    assert "files" in note("UserPromptSubmit")
    assert note("UserPromptSubmit") is None
    assert note("SessionStart")  # after a compaction the note is gone
    assert "Refused: web" in note("SubagentStart", agent_id="a", agent_type="triage")
    assert note("SubagentStart", agent_id="b", agent_type="reviewer") is None
    settings.unlink()
    assert "Refused: files" in note("UserPromptSubmit")
    assert note("UserPromptSubmit") is None


def test_tool_access_from_the_hub_and_the_cli(hub, tmp_path, monkeypatch, capsys):
    from thoth_router.admin import cli
    from thoth_router.agent import subagents
    monkeypatch.setattr(subagents, "agents_dir", lambda paths: paths.home / "templates" / "claude" / "agents")
    assert hub.get("/hub/api/tool-access").status_code == 401
    sign_in(hub)
    state = hub.get("/hub/api/tool-access").json()
    assert state["settings"]["models"] == {"thoth-coordinator": {"files": "deny"}} and not state["customised"]
    assert "triage" in {a["name"] for a in state["agents"]}

    settings = state["settings"]
    settings["models"]["thoth-coordinator"]["files"] = "allow"
    settings["agents"]["triage"] = {"bash": "deny", "web": "default", "rules": {"allow": ["Bash(jq *)", ""]}}
    saved = hub.post("/hub/api/tool-access", headers=CSRF, json={"settings": settings}).json()
    assert saved["customised"] and saved["settings"]["agents"]["triage"] == {"bash": "deny", "rules": {"allow": ["Bash(jq *)"]}}
    file = hub.paths.etc / "tool-access.json"
    assert stat.S_IMODE(file.stat().st_mode) == 0o644  # the dev user's hook reads it
    edit = {"tool_name": "Edit", "tool_input": {"file_path": "a.py"}, "model": "thoth-coordinator"}
    assert run_access_hook(hub.paths.etc, tmp_path, edit) == {}
    for bad in ({"default": {"files": "maybe"}}, {"default": {"nope": "deny"}}, {"agents": {"a b": {}}},
                {"default": {"rules": {"deny": ["Bash(unclosed"]}}}):
        assert hub.post("/hub/api/tool-access", headers=CSRF, json={"settings": bad}).status_code == 400

    cli.main(["access", "set", "coordinator", "files=deny", "bash=ask", "--deny", "Bash(git push *)"])
    cli.main(["access", "test", "coordinator", "Bash", "git push origin dev"])
    assert capsys.readouterr().out.strip().endswith("refused (from: rule Bash(git push *))")
    cli.main(["access", "test", "triage", "Bash", "jq . x.json"])
    assert capsys.readouterr().out.startswith("allow")
    with pytest.raises(SystemExit):
        cli.main(["access", "set", "nobody", "files=deny"])
    cli.main(["access", "reset", "coordinator"])
    entry = json.loads(file.read_text())
    assert entry["models"] == {"thoth-coordinator": {"files": "deny"}} and "triage" in entry["agents"]
    assert hub.post("/hub/api/tool-access", headers=CSRF, json={"reset": True}).json()["customised"] is False


def test_sign_ins_survive_an_agent_restart_and_store_no_cookie(tmp_path):
    from thoth_router.agent.auth import Sessions
    path = tmp_path / "hub" / "sessions.json"
    token = Sessions(path).create("root", "password", 12)
    assert token not in path.read_text() and oct(path.stat().st_mode & 0o777) == "0o600"
    restarted = Sessions(path)
    assert restarted.get(token).user == "root"
    restarted.drop(token)
    assert Sessions(path).get(token) is None
    expired = Sessions(path).create("root", "password", -1)
    assert Sessions(path).get(expired) is None


def test_update_runs_as_its_own_unit_and_its_log_is_readable(hub, monkeypatch):
    from thoth_router.agent import app as agent_app
    sign_in(hub)
    calls = []

    def fake_run(argv):
        calls.append(argv)
        active = argv[:2] == ["systemctl", "is-active"] and any(c[0] == "systemd-run" for c in calls)
        return type("R", (), {"returncode": 0 if active or argv[0] != "systemctl" or argv[1] != "is-active" else 3,
                              "stdout": "", "stderr": ""})()
    monkeypatch.setattr(agent_app, "subprocess_run", fake_run)
    assert hub.get("/hub/api/update/status").json()["running"] is False
    assert hub.post("/hub/api/update/start", json={}).status_code == 403  # CSRF header missing
    assert hub.post("/hub/api/update/start", json={}, headers=CSRF).status_code == 200
    unit = next(c for c in calls if c[0] == "systemd-run")
    assert "--unit=thoth-hub-update" in unit and "update --yes" in unit[-1]
    assert hub.post("/hub/api/update/start", json={}, headers=CSRF).status_code == 409  # already running
    assert hub.get("/hub/api/update/status").json()["running"] is True


def test_request_history_endpoints_after_sign_in(hub):
    sign_in(hub)
    data = hub.get("/hub/api/requests").json()
    assert data == {"live": [], "rows": []}
    assert hub.get("/hub/api/requests/tools?group=server&range=24h").json()["rows"] == []
    assert hub.get("/hub/api/requests/tools?group=nope").status_code == 400
    assert hub.post("/hub/api/requests/stop", json={"session": "s1"}, headers=CSRF).json() == {"stopped": []}
    assert hub.get("/hub/api/requests/99").status_code == 404
