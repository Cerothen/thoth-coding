"""Filesystem layout. Every path can be moved with THOTH_ETC / THOTH_VAR /
THOTH_HOME so tests run in a temp dir."""

from __future__ import annotations

import grp
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    etc: Path
    var: Path
    home: Path

    @classmethod
    def from_env(cls) -> "Paths":
        return cls(
            etc=Path(os.environ.get("THOTH_ETC", "/etc/thoth")),
            var=Path(os.environ.get("THOTH_VAR", "/var/lib/thoth")),
            home=Path(os.environ.get("THOTH_HOME", "/opt/thoth/app/current")),
        )

    @property
    def providers_file(self) -> Path: return self.etc / "providers.yaml"
    @property
    def aliases_file(self) -> Path:
        override = self.etc / "aliases.yaml"
        return override if override.exists() else self.home / "templates" / "aliases.yaml"
    @property
    def alias_changes_file(self) -> Path: return self.etc / "aliases.local.yaml"
    @property
    def routing_file(self) -> Path: return self.etc / "routing.yaml"
    @property
    def catalog_dir(self) -> Path: return self.home / "providers.d"
    @property
    def mcp_catalog_dir(self) -> Path: return self.home / "mcp.d"
    @property
    def credentials_dir(self) -> Path: return self.etc / "credentials"
    @property
    def secrets_file(self) -> Path: return self.etc / "secrets.env"
    @property
    def backups_dir(self) -> Path: return self.etc / "backups"
    @property
    def routes_file(self) -> Path: return self.etc / "routes.yaml"
    @property
    def cliproxy_config(self) -> Path: return self.etc / "cliproxyapi" / "config.yaml"
    @property
    def cliproxy_auth_dir(self) -> Path: return self.var / "cliproxyapi" / "auth"
    @property
    def gemini_env(self) -> Path: return self.etc / "env" / "gemini-fastapi.env"
    @property
    def notify_file(self) -> Path: return self.etc / "notify.yaml"
    @property
    def hub_dir(self) -> Path: return self.var / "hub"
    @property
    def credcheck_dir(self) -> Path: return self.var / "credcheck"
    @property
    def ledger_file(self) -> Path: return self.var / "router" / "ledger.db"
    @property
    def requests_file(self) -> Path: return self.var / "router" / "requests.db"
    @property
    def router_keys_file(self) -> Path: return self.etc / "router-keys"
    @property
    def thoth_env(self) -> Path: return self.etc / "thoth.env"


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return values


def set_env_value(path: Path, key: str, value: str) -> None:
    """Sets (or with an empty value, removes) one KEY=value line and keeps the rest."""
    lines = path.read_text().splitlines() if path.exists() else []
    lines = [line for line in lines if line.split("=", 1)[0].strip() != key]
    if value:
        lines.append(f"{key}={value}")
    write_private(path, "\n".join(lines) + "\n")


def write_private(path: Path, content: str, mode: int = 0o600, group: str | None = None) -> bool:
    """Writes atomically with the given mode; returns True if content changed.

    The group is set before the rename: CLIProxyAPI reloads the moment the file
    appears and never looks again, so a root-only file would be missed for good.
    """
    if path.exists() and path.read_text() == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as handle:
        handle.write(content)
    os.chmod(tmp, mode)
    if group:
        _set_group(tmp, group)
    os.replace(tmp, path)
    return True


def _set_group(path: Path, group: str) -> None:
    """Lets a service user read a root-written file (best effort outside the LXC)."""
    try:
        os.chown(path, -1, grp.getgrnam(group).gr_gid)
    except (KeyError, PermissionError, FileNotFoundError):
        pass
