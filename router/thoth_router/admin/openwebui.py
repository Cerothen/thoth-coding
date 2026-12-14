"""Shares Claude Code's MCP servers with Open WebUI (`thoth-admin mcp-sync`).

Claude Code's user-scope list (~dev/.claude.json) is the one source of truth:
the code-server extension and CloudCLI run the same claude and already see it.
Open WebUI gets every server too:

- the thoth server and other Streamable HTTP servers as native MCP connections;
- stdio and SSE servers through the MCP bridge (mcp-proxy, components/mcpo.sh),
  which serves each one as a native MCP server at
  http://127.0.0.1:8811/servers/<name>/mcp. Native rather than OpenAPI because
  Open WebUI shows tool images to the user only for MCP servers;
- servers that sign in with OAuth are skipped: their tokens live in Claude
  Code's own store, so they have to be signed in to in Open WebUI itself.

Open WebUI (0.14) keeps its settings as one row per key in the `config` table
of webui.db. MCP connections are read from there on every request; OpenAPI
tool servers are read once at start, so a change to those restarts it.
Entries thoth manages carry an info.id starting with "thoth"; everything else
in the list belongs to the user and is left alone.
"""

from __future__ import annotations

import json
import os
import pwd
import sqlite3
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .paths import Paths, read_env_file

CONFIG_KEY = "tool_server.connections"
THOTH_ID = "thoth"
MANAGED_PREFIX = "thoth-mcp-"
BRIDGE_URL = "http://127.0.0.1:8811"


# ---------- Open WebUI connection entries ----------

def thoth_connection(key: str, url: str = "http://127.0.0.1:4000/mcp") -> dict[str, Any]:
    """The router's own MCP server (Streamable HTTP), keyed as the open-webui client."""
    return {
        "type": "mcp",
        "url": url,
        "path": "",
        "auth_type": "bearer",
        "key": key,
        # No access grants: admins only, like every connection added in Admin Settings.
        "config": {"enable": True, "access_grants": []},
        "info": {"id": THOTH_ID, "name": "thoth",
                 "description": "thoth status, providers, usage, routing, sub-agents and MCP servers"},
    }


def bridged_connection(name: str, key: str) -> dict[str, Any]:
    return {
        "type": "mcp",
        "url": f"{BRIDGE_URL}/servers/{name}/mcp",
        "path": "",
        "auth_type": "bearer",
        "key": key,
        "config": {"enable": True, "access_grants": []},
        "info": {"id": MANAGED_PREFIX + name, "name": name,
                 "description": f"Claude Code MCP server {name} (via the thoth MCP bridge)"},
    }


def native_connection(name: str, server: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "mcp",
        "url": server["url"],
        "path": "",
        "auth_type": "none",  # any credentials are in the headers, as for Claude Code
        "headers": dict(server.get("headers") or {}),
        "key": "",
        "config": {"enable": True, "access_grants": []},
        "info": {"id": MANAGED_PREFIX + name, "name": name,
                 "description": f"Claude Code MCP server {name}"},
    }


def _is_managed(conn: Any) -> bool:
    entry_id = (conn.get("info") or {}).get("id", "") if isinstance(conn, dict) else ""
    return entry_id == THOTH_ID or entry_id.startswith(MANAGED_PREFIX)


def merge_managed(connections: list[Any], desired: list[dict[str, Any]]) -> list[Any]:
    """Puts thoth's entries in place of the old ones (same position when it
    can), drops managed entries no longer wanted and keeps the user's own.
    A server switched off in Open WebUI stays off."""
    wanted = {entry["info"]["id"]: entry for entry in desired}
    merged: list[Any] = []
    placed: set[str] = set()
    for conn in connections:
        if not _is_managed(conn):
            merged.append(conn)
            continue
        entry_id = conn["info"]["id"]
        if entry_id not in wanted or entry_id in placed:
            continue
        updated = dict(wanted[entry_id])
        enabled = (conn.get("config") or {}).get("enable", True)
        updated["config"] = {**(conn.get("config") or {}), **updated["config"], "enable": enabled}
        merged.append(updated)
        placed.add(entry_id)
    merged.extend(entry for entry_id, entry in wanted.items() if entry_id not in placed)
    return merged


def _openapi_part(connections: list[Any]) -> list[Any]:
    return [c for c in connections if isinstance(c, dict) and c.get("type", "openapi") == "openapi"]


def write_connections(db: Path, desired: list[dict[str, Any]]) -> tuple[bool, bool]:
    """Upserts the managed entries. Returns (changed, OpenAPI servers changed)."""
    con = sqlite3.connect(db, timeout=30)
    try:
        columns = {row[1] for row in con.execute("PRAGMA table_info(config)")}
        if not {"key", "value"} <= columns:
            raise RuntimeError(f"{db}: unexpected Open WebUI config table (columns: {sorted(columns)})")
        row = con.execute("SELECT value FROM config WHERE key = ?", (CONFIG_KEY,)).fetchone()
        current = json.loads(row[0]) if row and row[0] else []
        if not isinstance(current, list):
            current = []
        merged = merge_managed(current, desired)
        if merged == current:
            return False, False
        value = json.dumps(merged)
        if row:
            con.execute("UPDATE config SET value = ?, updated_at = ? WHERE key = ?",
                        (value, int(time.time()), CONFIG_KEY))
        else:
            con.execute("INSERT INTO config (key, value, updated_at) VALUES (?, ?, ?)",
                        (CONFIG_KEY, value, int(time.time())))
        con.commit()
        return True, _openapi_part(merged) != _openapi_part(current)
    finally:
        con.close()


# Open WebUI keys a tool by server type: "server:<id>" for OpenAPI servers,
# "server:mcp:<id>" for MCP ones. thoth's servers moved from the OpenAPI bridge
# (mcpo) to MCP (mcp-proxy), so tools ticked on models or automations before
# that move point at ids that no longer exist and the model silently gets none.
OLD_TOOL_ID = "server:" + MANAGED_PREFIX
NEW_TOOL_ID = "server:mcp:" + MANAGED_PREFIX
# (table, JSON column) pairs that hold selected tool ids.
TOOL_ID_COLUMNS = [("model", "meta"), ("automation", "data")]


def _renamed_tool_ids(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(OLD_TOOL_ID):
        return NEW_TOOL_ID + value[len(OLD_TOOL_ID):]
    if isinstance(value, list):
        return [_renamed_tool_ids(item) for item in value]
    if isinstance(value, dict):
        return {key: _renamed_tool_ids(item) for key, item in value.items()}
    return value


def migrate_tool_ids(db: Path) -> int:
    """Rewrites old OpenAPI-bridge tool ids to MCP ones. Returns rows changed."""
    con = sqlite3.connect(db, timeout=30)
    changed = 0
    try:
        tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        for table, column in TOOL_ID_COLUMNS:
            if table not in tables:
                continue
            rows = con.execute(f"SELECT rowid, {column} FROM {table} WHERE {column} LIKE ?",
                               (f"%{OLD_TOOL_ID}%",)).fetchall()
            for rowid, raw in rows:
                try:
                    data = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                renamed = _renamed_tool_ids(data)
                if renamed != data:
                    con.execute(f"UPDATE {table} SET {column} = ? WHERE rowid = ?", (json.dumps(renamed), rowid))
                    changed += 1
        con.commit()
    finally:
        con.close()
    return changed


# Open WebUI starts every chat with the model's toolIds ticked, and models
# without their own list take them from this global default. thoth keeps its
# own servers in it so they are on in every chat without picking them in "+".
DEFAULTS_KEY = "models.default_metadata"


def _is_managed_tool_id(tool_id: Any) -> bool:
    return isinstance(tool_id, str) and (tool_id == "server:mcp:" + THOTH_ID or tool_id.startswith(NEW_TOOL_ID))


def write_default_tools(db: Path, tool_ids: list[str]) -> bool:
    """Puts thoth's tool ids into the global model defaults, keeping the user's own."""
    con = sqlite3.connect(db, timeout=30)
    try:
        row = con.execute("SELECT value FROM config WHERE key = ?", (DEFAULTS_KEY,)).fetchone()
        try:
            current = json.loads(row[0]) if row and row[0] else {}
        except ValueError:
            current = {}
        if not isinstance(current, dict):
            current = {}
        own = [t for t in current.get("toolIds") or [] if not _is_managed_tool_id(t)]
        wanted = dict(current, toolIds=own + tool_ids)
        if wanted == current:
            return False
        value = json.dumps(wanted)
        if row:
            con.execute("UPDATE config SET value = ?, updated_at = ? WHERE key = ?",
                        (value, int(time.time()), DEFAULTS_KEY))
        else:
            con.execute("INSERT INTO config (key, value, updated_at) VALUES (?, ?, ?)",
                        (DEFAULTS_KEY, value, int(time.time())))
        con.commit()
        return True
    finally:
        con.close()


# Open WebUI's own web search (the globe in the chat box) uses the local
# SearXNG (components/searxng.sh). Only an unset engine is claimed: a search
# engine the user picked in Admin Settings, Web Search, is left alone.
SEARXNG_QUERY_URL = "http://127.0.0.1:8888/search"


def _read_config(con: sqlite3.Connection, key: str) -> Any:
    row = con.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone()
    if not row or row[0] is None:
        return None
    try:
        return json.loads(row[0])
    except ValueError:
        return None


def _write_config(con: sqlite3.Connection, key: str, value: Any) -> None:
    now = int(time.time())
    if con.execute("SELECT 1 FROM config WHERE key = ?", (key,)).fetchone():
        con.execute("UPDATE config SET value = ?, updated_at = ? WHERE key = ?", (json.dumps(value), now, key))
    else:
        con.execute("INSERT INTO config (key, value, updated_at) VALUES (?, ?, ?)", (key, json.dumps(value), now))


def write_web_search(db: Path, query_url: str = SEARXNG_QUERY_URL) -> bool:
    """Points Open WebUI's web search at SearXNG unless another engine is set."""
    con = sqlite3.connect(db, timeout=30)
    try:
        engine = _read_config(con, "web.search.engine") or ""
        if engine not in ("", "searxng"):
            return False
        changed = False
        if not engine:
            # First time: switch web search on along with the engine.
            _write_config(con, "web.search.engine", "searxng")
            _write_config(con, "web.search.enable", True)
            changed = True
        if not _read_config(con, "web.search.searxng_query_url"):
            _write_config(con, "web.search.searxng_query_url", query_url)
            changed = True
        con.commit()
        return changed
    finally:
        con.close()


# ---------- planning ----------

# Playwright returns a screenshot's image only when no file name is given; this
# relay (run with the bridge's Python) drops the file name so Open WebUI gets the image.
BRIDGE_PYTHON = "/opt/thoth/mcpo/current/venv/bin/python"
BRIDGE_PROXY = "/opt/thoth/mcpo/current/venv/bin/mcp-proxy"
SCREENSHOT_RELAY = "/opt/thoth/app/current/templates/mcpo/inline_screenshots.py"


def _is_playwright(entry: dict[str, Any]) -> bool:
    return any("@playwright/mcp" in str(a) for a in [entry.get("command", ""), *entry.get("args", [])])


def plan(servers: dict[str, Any], screenshot_relay: list[str] | None = None, proxy: str = BRIDGE_PROXY
         ) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]], dict[str, str]]:
    """Splits Claude Code's servers into (bridge config, native HTTP servers, how each one is shared).
    screenshot_relay: argv prefix that wraps Playwright servers (see inline_screenshots.py).
    proxy: mcp-proxy, which also turns an SSE server into a stdio one for the bridge."""
    bridged: dict[str, Any] = {}
    native: list[tuple[str, dict[str, Any]]] = []
    via: dict[str, str] = {}
    for name, server in sorted(servers.items()):
        if not isinstance(server, dict):
            continue
        if name == THOTH_ID:
            via[name] = "native (thoth)"
            continue
        kind = server.get("type") or ("stdio" if server.get("command") else "sse")
        if "--ignore-https-errors" in [str(a) for a in server.get("args") or []]:
            # Claude Code asks before this browser opens a site; Open WebUI could not ask.
            via[name] = "skipped: accepts untrusted certificates, so only Claude Code (which asks first) gets it"
        elif server.get("oauth") or server.get("headersHelper"):
            via[name] = "skipped: signs in with OAuth; add it in Open WebUI (Admin, Connectors) and sign in there"
        elif kind == "stdio" and server.get("command"):
            entry = {"command": server["command"], "args": list(server.get("args") or [])}
            if server.get("env"):
                entry["env"] = {str(k): str(v) for k, v in server["env"].items()}
            # mcp-proxy starts every server in its own working directory (the dev user's home).
            if screenshot_relay and _is_playwright(entry):
                entry["args"] = [*screenshot_relay[1:], entry["command"], *entry["args"]]
                entry["command"] = screenshot_relay[0]
            bridged[name] = entry
            via[name] = "bridge"
        elif kind == "http" and server.get("url"):
            native.append((name, server))
            via[name] = "native"
        elif kind == "sse" and server.get("url"):
            # Open WebUI's MCP client speaks Streamable HTTP only: mcp-proxy in
            # client mode turns the SSE server into a stdio one the bridge serves.
            args = [server["url"]]
            for header, value in (server.get("headers") or {}).items():
                args += ["--headers", str(header), str(value)]
            bridged[name] = {"command": proxy, "args": args}
            via[name] = "bridge"
        else:
            via[name] = f"skipped: unsupported server type {kind}"
    return {"mcpServers": bridged}, native, via


# ---------- the sync ----------

def _dev_user(paths: Paths) -> str:
    return read_env_file(paths.thoth_env).get("THOTH_DEV_USER", "coder")


def _claude_servers(user: str) -> dict[str, Any]:
    try:
        home = Path(pwd.getpwnam(user).pw_dir)
        return json.loads((home / ".claude.json").read_text()).get("mcpServers") or {}
    except (KeyError, OSError, ValueError):
        return {}


def _systemctl(*args: str) -> int:
    return subprocess.run(["systemctl", *args], check=False, capture_output=True).returncode


def _unit_state(unit: str) -> str:
    """active, activating, inactive, failed... (systemctl is-active)."""
    try:
        result = subprocess.run(["systemctl", "is-active", unit], check=False, capture_output=True, text=True)
    except OSError:
        return ""
    return result.stdout.strip()


def _unit_exists(unit: str) -> bool:
    return Path("/etc/systemd/system", unit).exists()


def _write_bridge_config(path: Path, config: dict[str, Any], user: str) -> bool:
    content = json.dumps(config, indent=2, sort_keys=True) + "\n"
    if path.exists() and path.read_text() == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(content)
    os.chmod(tmp, 0o600)  # holds the servers' env, tokens included
    try:
        entry = pwd.getpwnam(user)
        os.chown(tmp, entry.pw_uid, entry.pw_gid)
    except (KeyError, PermissionError):
        pass
    tmp.replace(path)
    return True


def _wait_for_bridge(names: list[str], key: str, timeout: float = 120) -> list[str]:
    """Waits until the bridge lists each server as running; returns the ones that never came up."""
    pending = list(names)
    deadline = time.monotonic() + timeout
    while pending and time.monotonic() < deadline:
        request = urllib.request.Request(f"{BRIDGE_URL}/status", headers={"Authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                instances = json.loads(response.read()).get("server_instances") or {}
            pending = [name for name in pending if instances.get(name) != "configured"]
        except (urllib.error.URLError, OSError, ValueError):
            pass
        if pending:
            time.sleep(2)
    return pending


def status_file(paths: Paths) -> Path:
    return paths.hub_dir / "mcp-openwebui.json"


def sync(paths: Paths, restart_bridge: bool = False) -> dict[str, Any]:
    user = _dev_user(paths)
    secrets = read_env_file(paths.secrets_file)
    relay = [BRIDGE_PYTHON, SCREENSHOT_RELAY] if Path(BRIDGE_PYTHON).exists() and Path(SCREENSHOT_RELAY).exists() else None
    bridge_config, native, via = plan(_claude_servers(user), relay)
    bridged = sorted(bridge_config["mcpServers"])
    report: dict[str, Any] = {"at": time.time(), "servers": via, "notes": []}

    bridge_installed = _unit_exists("thoth-mcpo.service")
    mcpo_key = secrets.get("MCPO_API_KEY", "")
    if not bridge_installed and bridged:
        for name in bridged:
            via[name] = "skipped: the MCP bridge is not installed (thoth install --components mcpo)"
        bridged = []
    if bridge_installed:
        changed = _write_bridge_config(paths.etc / "mcpo" / "config.json", bridge_config, user)
        # A bridge still starting (an update's earlier sync) already has this
        # config: restarting it again only kills its start-up.
        state = _unit_state("thoth-mcpo")
        if bridged and (changed or (restart_bridge and state != "activating") or state not in ("active", "activating")):
            _systemctl("reset-failed", "thoth-mcpo")
            # --no-block: a bridge that cannot start must not hold up the sync
            # (or the update that runs it); the wait below has its own limit.
            _systemctl("restart", "--no-block", "thoth-mcpo")
            for name in _wait_for_bridge(bridged, mcpo_key, timeout=90):
                via[name] = "bridge: not answering yet, see journalctl -u thoth-mcpo"
        elif not bridged:
            _systemctl("stop", "thoth-mcpo")

    desired: list[dict[str, Any]] = []
    router_secret = secrets.get("ROUTER_KEY_open_webui", "")
    if router_secret:
        desired.append(thoth_connection(f"thk-{router_secret}"))
    desired += [bridged_connection(name, mcpo_key) for name in bridged]
    desired += [native_connection(name, server) for name, server in native]

    db = paths.var / "open-webui" / "webui.db"
    if not db.exists():
        report["notes"].append("Open WebUI has not started yet; it is registered on its first start")
    else:
        changed, openapi_changed = write_connections(db, desired)
        report["openwebui_changed"] = changed
        tool_ids = ["server:mcp:" + entry["info"]["id"] for entry in desired]
        if write_default_tools(db, tool_ids):
            report["notes"].append("turned thoth's MCP servers on by default for every model")
        if _unit_exists("thoth-searxng.service") and write_web_search(db):
            report["notes"].append("pointed Open WebUI's web search at SearXNG")
        migrated = migrate_tool_ids(db)
        if migrated:
            report["notes"].append(f"pointed {migrated} model/automation tool selections at the MCP servers")
        if openapi_changed and _systemctl("is-active", "--quiet", "thoth-open-webui") == 0:
            # Open WebUI reads OpenAPI tool servers once at start (only the
            # move off the old mcpo bridge changes those now).
            _systemctl("restart", "thoth-open-webui")
            report["notes"].append("restarted Open WebUI to load the changed tool servers")
    try:
        status_file(paths).parent.mkdir(parents=True, exist_ok=True)
        status_file(paths).write_text(json.dumps(report, indent=2) + "\n")
    except OSError:
        pass
    return report


def register_from_paths(paths: Paths) -> str:
    """Kept for older installers that call `thoth-admin openwebui-mcp`."""
    report = sync(paths)
    return "; ".join(report["notes"]) or "registered"
