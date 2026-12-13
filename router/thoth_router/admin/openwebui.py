"""Registers the thoth MCP server in Open WebUI.

Open WebUI (0.14) keeps its settings as one row per key in the `config` table
of webui.db and reads them from there on every request. TOOL_SERVER_CONNECTIONS
in the environment only seeds that row on the very first start, so thoth
upserts its own entry in the row instead: Open WebUI picks it up without a
restart, and connections the user added in Admin Settings are left alone.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from .paths import Paths, read_env_file

CONFIG_KEY = "tool_server.connections"
THOTH_ID = "thoth"


def thoth_connection(key: str, url: str = "http://127.0.0.1:4000/mcp") -> dict[str, Any]:
    """Open WebUI's native MCP client speaks Streamable HTTP, which the router's /mcp is."""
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


def merge_connection(connections: list[dict[str, Any]], entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Replaces thoth's own entry (by info.id) and keeps everything else in order.
    A user's choice to switch thoth off in Open WebUI is kept."""
    merged, found = [], False
    for conn in connections:
        if isinstance(conn, dict) and (conn.get("info") or {}).get("id") == THOTH_ID:
            updated = dict(entry)
            enabled = (conn.get("config") or {}).get("enable", True)
            updated["config"] = {**(conn.get("config") or {}), **entry["config"], "enable": enabled}
            merged.append(updated)
            found = True
        else:
            merged.append(conn)
    if not found:
        merged.append(entry)
    return merged


def register(db: Path, entry: dict[str, Any]) -> bool:
    """Upserts thoth's connection; True when the stored value changed."""
    con = sqlite3.connect(db, timeout=30)
    try:
        columns = {row[1] for row in con.execute("PRAGMA table_info(config)")}
        if not {"key", "value"} <= columns:
            raise RuntimeError(f"{db}: unexpected Open WebUI config table (columns: {sorted(columns)})")
        row = con.execute("SELECT value FROM config WHERE key = ?", (CONFIG_KEY,)).fetchone()
        current = json.loads(row[0]) if row and row[0] else []
        if not isinstance(current, list):
            current = []
        merged = merge_connection(current, entry)
        if merged == current:
            return False
        value = json.dumps(merged)
        if row:
            con.execute("UPDATE config SET value = ?, updated_at = ? WHERE key = ?",
                        (value, int(time.time()), CONFIG_KEY))
        else:
            con.execute("INSERT INTO config (key, value, updated_at) VALUES (?, ?, ?)",
                        (CONFIG_KEY, value, int(time.time())))
        con.commit()
        return True
    finally:
        con.close()


def register_from_paths(paths: Paths) -> str:
    db = paths.var / "open-webui" / "webui.db"
    if not db.exists():
        return f"skipped: {db} does not exist yet (Open WebUI has not started)"
    secret = read_env_file(paths.secrets_file).get("ROUTER_KEY_open_webui", "")
    if not secret:
        return "skipped: no router key for open-webui"
    changed = register(db, thoth_connection(f"thk-{secret}"))
    return "registered" if changed else "already registered"
