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
}

# Matches "key: value", "key=value" and "- api-key: value" lines whose key looks secret.
_SECRET_LINE = re.compile(
    r"^(?P<lead>\s*(?:-\s*)?[\w.\-]*(?:key|secret|password|psid|token|cookie)[\w.\-]*\s*[:=]\s*)(?P<value>\S.*)$",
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
    lines = []
    for line in text.splitlines():
        match = _SECRET_LINE.match(line) or _ROUTER_KEY_LINE.match(line)
        lines.append(match.group("lead") + MASK if match else line)
    return "\n".join(lines)


def _expand(path: str) -> Path:
    return Path(os.path.expanduser(path))


def read_file(path: Path, reveal: bool) -> dict[str, Any]:
    entry: dict[str, Any] = {"path": str(path)}
    if path.is_dir():
        entry["listing"] = sorted(p.name for p in path.iterdir())[:200]
    elif path.is_file():
        data = path.read_bytes()[:MAX_FILE_BYTES].decode("utf-8", "replace")
        entry["content"] = data if reveal else redact(data)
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
    files = []
    for key in ("config", "credential_path"):
        value = card.get(key) or ""
        if value and "<" not in value:
            files.append(read_file(_expand(value), reveal) | {"role": key})
    secrets_env = read_env_file(paths.secrets_file)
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
