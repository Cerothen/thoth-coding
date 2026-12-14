"""Runtime settings, read from the environment (see /etc/thoth/env/router.env)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Settings:
    etc_dir: Path = field(default_factory=lambda: Path(os.environ.get("THOTH_ETC", "/etc/thoth")))
    var_dir: Path = field(default_factory=lambda: Path(os.environ.get("THOTH_VAR", "/var/lib/thoth")))
    routes_file: Path = field(default_factory=lambda: Path(os.environ.get("THOTH_ROUTES", "/etc/thoth/routes.yaml")))
    keys_file: Path = field(default_factory=lambda: Path(os.environ.get("THOTH_KEYS_FILE", "/etc/thoth/router-keys")))
    ledger_file: Path = field(default_factory=lambda: Path(os.environ.get("THOTH_LEDGER", "/var/lib/thoth/router/ledger.db")))
    state_file: Path = field(default_factory=lambda: Path(os.environ.get("THOTH_STATE_FILE", "/etc/thoth/state.json")))
    ollama_url: str = field(default_factory=lambda: os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"))
    cliproxy_url: str = field(default_factory=lambda: os.environ.get("CLIPROXY_URL", "http://127.0.0.1:8317"))
    cliproxy_key: str = field(default_factory=lambda: os.environ.get("CLIPROXY_KEY", ""))
    bind: str = field(default_factory=lambda: os.environ.get("THOTH_BIND", "0.0.0.0"))
    hub_agent_socket: Path = field(default_factory=lambda: Path(os.environ.get(
        "THOTH_HUB_AGENT_SOCKET", "/run/thoth-hub/agent.sock")))
    vnc_port: int = field(default_factory=lambda: int(os.environ.get("THOTH_VNC_PORT", "5900")))
    # xterm.js for the optional root terminal, fetched by the installer.
    hub_static_dir: Path = field(default_factory=lambda: Path(os.environ.get(
        "THOTH_HUB_STATIC", "/opt/thoth/router/current/static")))

    @property
    def requests_file(self) -> Path:
        return self.ledger_file.parent / "requests.db"

    @property
    def hub_dir(self) -> Path:
        return self.var_dir / "hub"


def load_keys(path: Path) -> dict[str, str]:
    """Maps router key -> client name. File lines: '<client> <key>'."""
    keys: dict[str, str] = {}
    if not path.exists():
        return keys
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) == 2 and not line.startswith("#"):
            client, key = parts
            keys[key] = client
    return keys
