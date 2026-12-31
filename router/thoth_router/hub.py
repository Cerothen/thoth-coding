"""Thoth Hub: one page listing every service, its health, how to log in, where
its config lives and the commands to manage it. Signed-in users can open a
service's details (secrets masked until revealed), start/stop/restart it,
follow its log live, add and fix providers, and, if turned on, open a root
terminal. The privileged parts run in thoth-hub-agent (see hubapi.py)."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml

from .config import Settings
from . import geministatus

_STATIC = Path(__file__).parent / "static"
APP_DIR = _STATIC / "app"  # built from router/web; not in git
_LOGIN = (_STATIC / "login.html").read_text()


_NOT_BUILT = """<!DOCTYPE html><html lang="en"><meta charset="utf-8"><title>Thoth Hub</title>
<body style="font: 16px/1.5 system-ui, sans-serif; max-width: 40rem; margin: 3rem auto; padding: 0 1rem">
<h1>Thoth Hub</h1><p>The Hub's pages are missing from this installation. Run <code>thoth install</code> as root to
build them. The router itself works without them.</p>"""


def app_page(appearance: dict[str, Any] | None = None) -> str:
    """The web app. The look is written into the page, so that it never flashes in the wrong colours first."""
    try:
        page = (APP_DIR / "index.html").read_text()
    except OSError:
        return _NOT_BUILT
    look = "".join(f' data-{name}="{html.escape(str(value))}"' for name, value in (appearance or {}).items())
    return page.replace("<html", "<html" + look, 1)


def app_file(path: str) -> Path | None:
    """A file of the web app, or None for anything outside its folder."""
    target = (APP_DIR / path).resolve()
    return target if target.is_relative_to(APP_DIR.resolve()) and target.is_file() else None


def login_page(message: str = "", options: dict[str, Any] | None = None, base: str = "",
               next_page: str = "") -> str:
    """The sign-in page. `base` is the way back to the Hub's root when the page
    is served from a deeper URL, so its relative links keep working."""
    options = options or {"password": True, "oidc": None}
    provider = options.get("oidc")
    query = f"?next={quote(next_page, safe='')}" if next_page else ""
    button = (f'<a class="sso" href="{html.escape(provider["url"] + query)}">Sign in with {html.escape(provider["name"])}</a>'
              if provider else "")
    # With no way in at all, the form stays: its error says what is wrong.
    show_form = options.get("password") or not provider
    parts = {
        "{{SCHEME}}": html.escape(options.get("scheme") or "light dark"),
        "{{BASE}}": f'<base href="{html.escape(base)}">' if base else "",
        "{{MESSAGE}}": f'<p class="err" role="alert">{html.escape(message)}</p>' if message else "",
        "{{SSO}}": button,
        "{{NEXT}}": html.escape(next_page),
        "{{FORM_HIDDEN}}": "" if show_form else "hidden",
    }
    return re.sub(r"\{\{[A-Z_]+\}\}", lambda match: parts[match.group()], _LOGIN)


def safe_next(page: str) -> str:
    """A path on this same site to open after sign-in, or "" for anything else."""
    if not page.startswith("/") or page.startswith("//") or "\\" in page or any(ord(c) < 32 for c in page):
        return ""
    return page


def signed_in_page(next_page: str = "") -> str:
    """Sends the browser on to the Hub from a page of ours. A plain redirect
    would still count as coming from the provider's site, and the browser
    would leave the SameSite=Strict session cookie out of it."""
    target = html.escape(quote(next_page, safe="/%?&=+:@,~!*()") or "../")
    return ('<!DOCTYPE html><meta charset="utf-8"><title>Thoth Hub</title>'
            f'<meta http-equiv="refresh" content="0;url={target}"><p>Signed in. <a href="{target}">Continue</a></p>')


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


