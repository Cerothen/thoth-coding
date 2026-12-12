"""Webhook alerts: generic JSON (HMAC-signed when a secret is set), Discord,
Slack or ntfy. Delivery retries 3 times with backoff."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from pathlib import Path
from typing import Any

import httpx
import yaml

from .paths import Paths, write_private

FORMATS = ("generic", "discord", "slack", "ntfy")


def load_config(paths: Paths) -> dict[str, Any] | None:
    if not paths.notify_file.exists():
        return None
    return yaml.safe_load(paths.notify_file.read_text()) or None


def save_config(paths: Paths, url: str, fmt: str, secret_file: str | None) -> None:
    if fmt not in FORMATS:
        raise ValueError(f"format must be one of {', '.join(FORMATS)}")
    write_private(paths.notify_file, yaml.safe_dump({"url": url, "format": fmt, "secret_file": secret_file or ""}))
    _write_status(paths, {"configured": True, "format": fmt})


def clear_config(paths: Paths) -> None:
    paths.notify_file.unlink(missing_ok=True)
    _write_status(paths, {"configured": False})


def _write_status(paths: Paths, update: dict[str, Any]) -> None:
    """Hub-visible status. Never includes the URL: webhook URLs often embed tokens."""
    status_file = paths.hub_dir / "notify.json"
    status: dict[str, Any] = {}
    if status_file.exists():
        status = json.loads(status_file.read_text())
    status.update(update)
    write_private(status_file, json.dumps(status, indent=2), 0o644)


def _summary(event: dict[str, Any]) -> str:
    if event["event"].startswith("credential"):
        line = f"thoth: provider {event['name']} is {event['state']}"
        if event.get("expires_at"):
            line += f" (expires {event['expires_at']})"
        if event.get("last_error"):
            line += f": {event['last_error']}"
        if event.get("reauth_cmd"):
            line += f". Fix: {event['reauth_cmd']}"
        return line
    return f"thoth: {event['event']} {json.dumps({k: v for k, v in event.items() if k != 'event'})}"


def build_request(config: dict[str, Any], event: dict[str, Any]) -> tuple[dict[str, str], bytes]:
    fmt = config.get("format", "generic")
    headers = {"content-type": "application/json", "user-agent": "thoth-notify"}
    if fmt == "discord":
        body = json.dumps({"content": _summary(event)[:1900]}).encode()
    elif fmt == "slack":
        body = json.dumps({"text": _summary(event)}).encode()
    elif fmt == "ntfy":
        headers = {"content-type": "text/plain", "title": "thoth alert", "tags": "warning"}
        body = _summary(event).encode()
    else:
        body = json.dumps(event, sort_keys=True).encode()
        secret_file = config.get("secret_file")
        if secret_file and Path(secret_file).exists():
            secret = Path(secret_file).read_text().strip().encode()
            signature = hmac.new(secret, body, hashlib.sha256).hexdigest()
            headers["x-thoth-signature"] = f"sha256={signature}"
    return headers, body


def send(paths: Paths, event: dict[str, Any], attempts: int = 3, sleep=time.sleep) -> bool:
    config = load_config(paths)
    if not config:
        return False
    headers, body = build_request(config, event)
    last_error = ""
    for attempt in range(attempts):
        try:
            response = httpx.post(config["url"], content=body, headers=headers, timeout=10)
            if response.status_code < 300:
                _write_status(paths, {"last_delivery": time.strftime("%Y-%m-%d %H:%M"), "last_error": ""})
                return True
            last_error = f"HTTP {response.status_code}"
        except httpx.HTTPError as exc:
            last_error = type(exc).__name__
        if attempt < attempts - 1:
            sleep(2 ** attempt * 2)
    _write_status(paths, {"last_error": f"delivery failed: {last_error}"})
    return False
