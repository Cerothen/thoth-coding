"""CI check of the Thoth Hub on a real install: sign-in through PAM, service
popups and actions, the live log, a provider added and removed through the Hub
(answering its prompts), forward_auth and the debug report.

Standard library only: it runs on the runner's system Python.
Usage: python3 -I tests/hub_e2e.py <root password> <a secret that must never appear>
"""

from __future__ import annotations

import http.cookiejar
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request

HUB = "http://127.0.0.1:4000"
PASSWORD, SECRET = sys.argv[1], sys.argv[2]
jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(path: str, body: dict | None = None, headers: dict | None = None, use_jar: bool = True):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(HUB + path, data=data, headers={
        "content-type": "application/json", "x-thoth-hub": "1", **(headers or {})})
    try:
        with (opener if use_jar else urllib.request.build_opener()).open(request, timeout=120) as response:
            raw = response.read().decode()
            return response.status, (json.loads(raw) if raw.startswith(("{", "[")) else raw)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


def check(condition: bool, what: str) -> None:
    print(("ok   " if condition else "FAIL ") + what, flush=True)
    if not condition:
        sys.exit(1)


def run_job(body: dict, answers: dict[str, str], key: str = "") -> dict:
    status, job = call("/hub/api/jobs", body)
    check(status == 200, f"job started: {body}")
    answered: set[str] = set()
    sent_key = False
    deadline = time.time() + 240
    snap = job
    while time.time() < deadline:
        _, snap = call(f"/hub/api/jobs/{job['id']}")
        if not snap["running"]:
            break
        if snap["secret_prompt"] and not sent_key:
            call(f"/hub/api/jobs/{job['id']}/input", {"text": key})
            sent_key = True
        for prompt, answer in answers.items():
            if prompt in snap["output"] and prompt not in answered:
                call(f"/hub/api/jobs/{job['id']}/input", {"text": answer})
                answered.add(prompt)
        time.sleep(0.5)
    _, snap = call(f"/hub/api/jobs/{job['id']}")
    print(snap["output"])
    return snap


status, page = call("/", use_jar=False)
check(status == 200 and "Sign in" in page, "signed-out visitors get the sign-in page")
check(call("/hub.json", use_jar=False)[0] == 401, "hub data needs sign-in")
check(call("/hub/login", {"username": "root", "password": "wrong"})[0] == 401, "wrong password refused")
check(call("/hub/login", {"username": "root", "password": PASSWORD})[0] == 200, "root signs in with the system password")
status, data = call("/hub.json")
check(status == 200 and data["me"]["user"] == "root", "hub data after sign-in")

status, details = call("/hub/api/services/cliproxyapi")
check(details["status"].get("ActiveState") == "active", "service popup shows systemd status")
check(SECRET not in json.dumps(details), "secrets masked until revealed")
status, revealed = call("/hub/api/services/cliproxyapi?reveal=true")
check(SECRET in json.dumps(revealed), "reveal shows the real secret")
check(call("/hub/api/services/cliproxyapi/restart", {})[0] == 200, "restart from the Hub")
time.sleep(3)
check(call("/hub/api/services/cliproxyapi")[1]["status"].get("ActiveState") == "active", "service back after restart")

log = subprocess.run(["curl", "-sN", "--max-time", "4", "-b", "thoth_hub=" + next(c.value for c in jar if c.name == "thoth_hub"),
                      HUB + "/hub/api/services/router/logs"], capture_output=True, text=True).stdout
check("data:" in log, "live log streams journal lines")

snap = run_job({"action": "add", "type": "openai-compatible", "name": "hubfake", "base_url": "http://127.0.0.1:9999/v1"},
               {"Use which?": "all"}, key="sk-fake-upstream")
check(snap["exit_code"] == 0 and "Test: ok" in snap["output"], "provider added through the Hub, prompts answered")
check("sk-fake-upstream" not in snap["output"], "the typed key was not echoed")
rows = {r["name"]: r for r in call("/hub.json")[1]["credentials"]["providers"]}
check("hubfake" in rows, "new provider listed")
check(run_job({"action": "disable", "name": "hubfake"}, {})["exit_code"] == 0, "provider disabled")
rows = {r["name"]: r for r in call("/hub.json")[1]["credentials"]["providers"]}
check(rows["hubfake"]["state"] == "disabled", "provider shows as disabled")
check(run_job({"action": "remove", "name": "hubfake"}, {})["exit_code"] == 0, "provider removed through the Hub")

status, keys = call("/hub/api/keys")
check(status == 200 and any(k["client"] == "claude-code" and k["builtin"] for k in keys["keys"]), "router keys listed")
status, added = call("/hub/api/keys", {"client": "ci-laptop"})
check(status == 200 and added["key"].startswith("thk-"), "router key created from the Hub")
check(call("/hub/api/keys/ci-laptop/remove", {})[0] == 200, "router key removed from the Hub")
check(call("/hub/api/keys/claude-code/remove", {})[0] == 400, "built-in keys can't be removed")

status, mcp = call("/hub/api/mcp?check=true")
# CI's minimal install skips claude-code: the panel must say so instead of failing.
check(status == 200 and (any(m["name"] == "context7" for m in mcp["servers"]) or "not installed" in mcp["error"]),
      f"MCP panel answers: {mcp}")
status, catalog = call("/hub/api/mcp/catalog")
check({"github", "gitea", "forgejo"} <= {p["preset"] for p in catalog["presets"]}, "MCP presets offered")

status, report = call("/hub/api/debug")
check(status == 200 and "# Thoth debug report" in report["report"], "debug report builds")
check(SECRET not in report["report"], "debug report is redacted")
check(call("/hub/api/debug/reset", {})[0] == 200, "debug error recording resets")

subprocess.run(["sudo", "thoth", "hub", "forward-auth", "on", "--trusted-proxies", "127.0.0.1",
                "--allowed-users", "alice"], check=True)
check(call("/hub.json", headers={"Remote-User": "alice"}, use_jar=False)[0] == 200, "forward_auth user allowed")
check(call("/hub.json", headers={"Remote-User": "mallory"}, use_jar=False)[0] == 401, "other forward_auth user refused")
subprocess.run(["sudo", "thoth", "hub", "forward-auth", "off"], check=True)
check(call("/hub.json", headers={"Remote-User": "alice"}, use_jar=False)[0] == 401, "header ignored once turned off")

call("/hub/logout", {})
check(call("/hub.json")[0] == 401, "signed out")
print("Hub end to end: all checks passed")
