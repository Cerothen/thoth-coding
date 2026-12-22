"""Thoth Hub: one page listing every service, its health, how to log in, where
its config lives and the commands to manage it. Signed-in users can open a
service's details (secrets masked until revealed), start/stop/restart it,
follow its log live, add and fix providers, and, if turned on, open a root
terminal. The privileged parts run in thoth-hub-agent (see hubapi.py)."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

import yaml

from .config import Settings
from . import geministatus

_STATIC = Path(__file__).parent / "static"
PAGE = (_STATIC / "hub.html").read_text()
_LOGIN = (_STATIC / "login.html").read_text()


def login_page(message: str = "") -> str:
    escaped = html.escape(message)
    return _LOGIN.replace("{{MESSAGE}}", f'<p class="err">{escaped}</p>' if message else "")


def _load(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def credential_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"ok": 0, "expiring": 0, "failing": 0, "disabled": 0, "unchecked": 0}
    for row in rows:
        state = row.get("state", "failing")
        counts[state] = counts.get(state, 0) + 1
    return counts


def provider_rows(settings: Settings, checked: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every configured provider, with its last check result if it has one, so
    a provider added, disabled or enabled a moment ago shows up right away."""
    try:
        configured = (yaml.safe_load((settings.etc_dir / "providers.yaml").read_text()) or {}).get("providers") or []
    except (OSError, yaml.YAMLError):
        return checked
    by_name = {row.get("name"): row for row in checked}
    rows = []
    for provider in configured:
        row = dict(by_name.get(provider["name"], {"state": "unchecked"}))
        row.update(name=provider["name"], type=provider.get("type"), tier=provider.get("tier"),
                   weight=provider.get("weight", 0),
                   enabled=provider.get("enabled", True))
        if not row["enabled"]:
            row["state"] = "disabled"
        elif row.get("state") == "disabled":
            row["state"] = "unchecked"
        rows.append(row)
    return rows


def hub_data(settings: Settings, health: dict[str, Any], state: Any) -> dict[str, Any]:
    services = _load(settings.hub_dir / "services.json", [])
    for svc in services:
        svc["health"] = health["services"].get(svc["name"])
    credentials = _load(settings.hub_dir / "credentials.json", {"providers": [], "checked_at": None})
    credentials["providers"] = geministatus.overlay(provider_rows(settings, credentials.get("providers", [])))
    install_state = _load(settings.state_file, {})
    aliases = [
        {"name": a.name, "description": a.description, "escalate_to": a.escalate_to,
         "targets": [f"{t.backend}/{t.provider}/{t.model}" for t in a.targets]}
        for a in state.table.aliases.values()
    ]
    return {
        "services": services,
        "credentials": credentials,
        "credential_counts": credential_counts(credentials.get("providers", [])),
        "aliases": aliases,
        "health": health,
        "usage": state.ledger.summary(24),
        "versions": {name: c.get("version") for name, c in (install_state.get("components") or {}).items()},
        "setup": _load(settings.hub_dir / "setup.json", {}),
        "updates": _load(settings.hub_dir / "updates.json", {}),
        "notify": _load(settings.hub_dir / "notify.json", {}),
    }


