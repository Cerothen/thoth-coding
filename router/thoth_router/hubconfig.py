"""Thoth Hub access settings, kept in /etc/thoth/hub.yaml (no secrets in it).

Shared by the hub agent, which enforces them, and thoth-admin, which edits them.
"""

from __future__ import annotations

import copy
import ipaddress
from pathlib import Path
from typing import Any, Mapping

import yaml

DEFAULTS: dict[str, Any] = {
    # Accounts allowed to sign in with their system password (checked through PAM).
    "login_users": ["root"],
    "session_hours": 12,
    # Trust a user/group header set by your reverse proxy's forward_auth.
    # Only requests that arrive from a trusted_proxies address may use it,
    # otherwise anyone on the LAN could send the header themselves.
    "forward_auth": {
        "enabled": False,
        "trusted_proxies": [],
        "user_header": "Remote-User",
        "groups_header": "Remote-Groups",
        "allowed_users": [],
        "allowed_groups": [],
    },
    # Root shell in the browser. Off unless turned on with: thoth hub terminal on
    "terminal": {"enabled": False},
}


def _merge(base: dict[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except FileNotFoundError:
        data = {}
    return _merge(DEFAULTS, data)


def save(path: Path, config: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    header = "# Thoth Hub access. Edit with: thoth hub ...\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(header + yaml.safe_dump(config, sort_keys=False))
    tmp.chmod(0o644)
    tmp.replace(path)


def _peer_trusted(peer: str, trusted: list[str]) -> bool:
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return False
    for entry in trusted:
        try:
            if address in ipaddress.ip_network(str(entry), strict=False):
                return True
        except ValueError:
            continue
    return False


def split_groups(raw: str) -> list[str]:
    # Proxies separate groups with commas (Authelia, Authentik) or spaces.
    return [g for g in raw.replace(",", " ").split() if g]


def forward_auth_user(config: dict[str, Any], peer: str, headers: Mapping[str, str]) -> str | None:
    """The user named by the proxy's header, if the request may use it and is allowed."""
    fa = config["forward_auth"]
    if not fa.get("enabled") or not _peer_trusted(peer, fa.get("trusted_proxies") or []):
        return None
    lowered = {k.lower(): v for k, v in headers.items()}
    user = lowered.get(str(fa.get("user_header", "")).lower(), "").strip()
    groups = split_groups(lowered.get(str(fa.get("groups_header", "")).lower(), ""))
    if not user:
        return None
    allowed_users = set(fa.get("allowed_users") or [])
    allowed_groups = set(fa.get("allowed_groups") or [])
    if user in allowed_users or allowed_groups.intersection(groups):
        return user
    return None
