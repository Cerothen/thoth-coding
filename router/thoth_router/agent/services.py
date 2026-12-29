"""Service details and start/stop/restart for the Hub's service popups."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from ..admin.paths import Paths, read_env_file

ACTIONS = ("start", "stop", "restart")
MAX_FILE_BYTES = 64 * 1024
MASK = "••••••••"

# Values in secrets.env that belong to each service.
SERVICE_SECRETS = {
    "cliproxyapi": ["CLIPROXY_CLIENT_KEY", "CLIPROXY_MANAGEMENT_KEY"],
    "gemini-fastapi": ["GEMINI_FASTAPI_KEY"],
    "code-server": ["CODE_SERVER_PASSWORD"],
    "open-webui": ["OPEN_WEBUI_SECRET"],
    "cloudcli": ["CLOUDCLI_PASSWORD"],
}

# Matches "key: value", "key=value" and "- api-key: value" lines whose key looks secret.
_SECRET_LINE = re.compile(
    r"^(?P<lead>\s*(?:-\s*)?[\w.\-]*(?:key|secret|password|psid|token|cookie)[\w.\-]*\s*[:=]\s*)(?P<value>\S.*)$",
    re.IGNORECASE)
_SECRET_KEY_ONLY = re.compile(r"^\s*(?:-\s*)?[\w.\-]*(?:key|secret|password|psid|token|cookie)[\w.\-]*\s*:\s*$",
                              re.IGNORECASE)
# Router keys file lines: "<client> thk-...".
_ROUTER_KEY_LINE = re.compile(r"^(?P<lead>\S+\s+)(?P<value>thk-\S+)$")


class ServiceError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def load_cards(paths: Paths) -> dict[str, dict[str, Any]]:
    try:
        cards = json.loads((paths.hub_dir / "services.json").read_text())
    except (OSError, ValueError):
        cards = []
    return {card["name"]: card for card in cards}


def card_for(paths: Paths, name: str) -> dict[str, Any]:
    card = load_cards(paths).get(name)
    if not card:
        raise ServiceError(404, f"unknown service {name}")
    return card


def managed_unit(card: dict[str, Any]) -> str | None:
    """Only thoth's own units can be controlled from the Hub."""
    unit = card.get("unit", "")
    return unit if unit.startswith("thoth-") else None


def redact(text: str) -> str:
    """Masks secret-looking values, including YAML lists under a secret key
    ("api-keys:" followed by "- value" lines)."""
    lines = []
    list_indent: int | None = None  # indentation of a secret key whose value is a list
    for line in text.splitlines():
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()
        if list_indent is not None:
            if stripped.startswith("- ") and indent >= list_indent and ":" not in stripped:
                lines.append(line[:line.index("- ") + 2] + MASK)
                continue
            if stripped and not stripped.startswith("- "):
                list_indent = None
        match = _SECRET_LINE.match(line) or _ROUTER_KEY_LINE.match(line)
        if match:
            lines.append(match.group("lead") + MASK)
            continue
        if _SECRET_KEY_ONLY.match(line):
            list_indent = indent
        elif re.match(r"^\s*[\w.\-]*(?:key|secret|password|token)s?[\w.\-]*:\s*\[.+\]\s*$", line, re.IGNORECASE):
            line = line[:line.index("[")] + "[" + MASK + "]"  # inline list: api-keys: [a, b]
        lines.append(line)
    return "\n".join(lines)


def _expand(path: str) -> Path:
    return Path(os.path.expanduser(path))


def read_file(path: Path, reveal: bool, known: set[str] = frozenset()) -> dict[str, Any]:
    entry: dict[str, Any] = {"path": str(path)}
    if path.is_dir():
        entry["listing"] = sorted(p.name for p in path.iterdir())[:200]
    elif path.is_file():
        data = path.read_bytes()[:MAX_FILE_BYTES].decode("utf-8", "replace")
        if not reveal:
            # Known secret values go first, wherever they appear; then anything secret-shaped.
            for value in sorted(known, key=len, reverse=True):
                data = data.replace(value, MASK)
            data = redact(data)
        entry["content"] = data
        entry["truncated"] = path.stat().st_size > MAX_FILE_BYTES
    else:
        entry["missing"] = True
    return entry


def unit_status(unit: str) -> dict[str, str]:
    props = "ActiveState,SubState,ActiveEnterTimestamp,MainPID,MemoryCurrent,NRestarts,UnitFileState"
    result = subprocess.run(["systemctl", "show", unit, f"--property={props}"],
                            capture_output=True, text=True, check=False)
    status = {}
    for line in result.stdout.splitlines():
        key, _, value = line.partition("=")
        status[key] = value
    return status


def details(paths: Paths, name: str, reveal: bool) -> dict[str, Any]:
    card = card_for(paths, name)
    unit = managed_unit(card)
    secrets_env = read_env_file(paths.secrets_file)
    known = {v for v in secrets_env.values() if len(v) >= 6}
    files = []
    for key in ("config", "credential_path"):
        value = card.get(key) or ""
        if value and "<" not in value:
            files.append(read_file(_expand(value), reveal, known) | {"role": key})
    secrets = {key: (secrets_env.get(key, "") if reveal else MASK)
               for key in SERVICE_SECRETS.get(name, []) if key in secrets_env}
    if name == "router" and paths.router_keys_file.exists():
        for line in paths.router_keys_file.read_text().splitlines():
            parts = line.split()
            if len(parts) == 2:
                secrets[f"router key: {parts[0]}"] = parts[1] if reveal else MASK
    return {
        "name": name,
        "title": card.get("title", name),
        "unit": unit,
        "status": unit_status(unit) if unit else {},
        "files": files,
        "secrets": secrets,
        "revealed": reveal,
    }


def run_action(paths: Paths, name: str, action: str) -> str:
    if action not in ACTIONS:
        raise ServiceError(400, f"action must be one of {', '.join(ACTIONS)}")
    unit = managed_unit(card_for(paths, name))
    if not unit:
        raise ServiceError(400, f"{name} has no service to {action}")
    # --no-block: restarting thoth-router would otherwise cut this very request.
    result = subprocess.run(["systemctl", action, "--no-block", unit], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise ServiceError(500, result.stderr.strip() or f"systemctl {action} {unit} failed")
    return unit


def log_command(unit: str, lines: int = 100) -> list[str]:
    return ["journalctl", "-u", unit, "-n", str(lines), "-f", "-o", "short-iso", "--no-pager"]
