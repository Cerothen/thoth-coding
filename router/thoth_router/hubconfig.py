"""Thoth Hub access settings, kept in /etc/thoth/hub.yaml (no secrets in it).

Shared by the hub agent, which enforces them, and thoth-admin, which edits them.
"""

from __future__ import annotations

import copy
import ipaddress
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit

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
    # Sign in through an OpenID Connect provider. Set with: thoth hub oidc
    # (the client secret is HUB_OIDC_CLIENT_SECRET in secrets.env).
    "oidc": {
        "enabled": False,
        "name": "SSO",  # shown on the sign-in button
        "issuer": "",
        "client_id": "",
        # Where browsers open the Hub; the provider sends them back to <public_url>/oidc/callback.
        "public_url": "",
        "scopes": "openid profile email",
        "user_claim": "preferred_username",
        "groups_claim": "groups",
        "allowed_users": [],
        "allowed_groups": [],
        "ca_file": "",
        # False: OIDC (or forward_auth) is the only way in while OIDC is on.
        "password_login": True,
        # Give Open WebUI the same provider (written to env/open-webui-oidc.env).
        "openwebui": True,
        # Where browsers open Open WebUI; empty: worked out from public_url.
        "openwebui_url": "",
    },
    # Root shell in the browser. Off unless turned on with: thoth hub terminal on
    "terminal": {"enabled": False},
    # How the Hub looks, the same for everyone. Set on its Settings page. Empty: as the device.
    "appearance": {
        "theme": "",
        "language": "",
        "scheme": "",  # "light" or "dark", all that the sign-in page needs of the theme
    },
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


def oidc_problem(oidc: Mapping[str, Any]) -> str | None:
    """Why these OIDC settings can't be turned on, or None if they can."""
    if not oidc.get("client_id"):
        return "OIDC needs a client id"
    if not is_safe_url(str(oidc.get("issuer") or "")):
        return "OIDC needs the provider's issuer URL, starting with https://"
    public_url = urlsplit(str(oidc.get("public_url") or ""))
    if public_url.scheme not in ("http", "https") or not public_url.hostname or public_url.query or public_url.fragment:
        return "OIDC needs the address you open the Hub at, such as https://thoth.lan/hub/"
    if "openid" not in str(oidc.get("scopes") or "").split():
        return "the OIDC scopes must include openid"
    if not (oidc.get("allowed_users") or oidc.get("allowed_groups")):
        return "OIDC needs allowed users or groups, otherwise everyone at the provider could get in"
    return None


def oidc_active(config: Mapping[str, Any]) -> bool:
    return bool(config["oidc"].get("enabled")) and not oidc_problem(config["oidc"])


def password_users(config: Mapping[str, Any]) -> list[str]:
    """Accounts that may use the system password right now. Turning OIDC off
    always brings the password back, so that can't lock anyone out."""
    if oidc_active(config) and not config["oidc"].get("password_login", True):
        return []
    return list(config.get("login_users") or [])


def openwebui_url(oidc: Mapping[str, Any]) -> str:
    """Open WebUI's address: as set, or the site root when Caddy serves the Hub under /hub."""
    if oidc.get("openwebui_url"):
        return str(oidc["openwebui_url"]).rstrip("/")
    parts = urlsplit(str(oidc.get("public_url") or ""))
    return f"{parts.scheme}://{parts.netloc}" if parts.path.rstrip("/") == "/hub" else ""


def openwebui_redirect_uri(oidc: Mapping[str, Any]) -> str:
    base = openwebui_url(oidc)
    return base + "/oauth/oidc/login/callback" if base else ""


def oidc_redirect_uri(oidc: Mapping[str, Any]) -> str:
    return str(oidc["public_url"]).rstrip("/") + "/oidc/callback"


def oidc_login_url(oidc: Mapping[str, Any]) -> str:
    """Absolute, so the sign-in cookie lands on the host the provider returns to."""
    return str(oidc["public_url"]).rstrip("/") + "/oidc/login"


def is_safe_url(url: str) -> bool:
    """https, or plain http to this machine only."""
    parts = urlsplit(url)
    return bool(parts.hostname) and (
        parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1")))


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
