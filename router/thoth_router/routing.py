"""Route table: alias -> ordered target chain, plus the routing policies
(cooldowns, privacy filter, coordinator escalation)."""

from __future__ import annotations

import fnmatch
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class Target:
    backend: str          # "ollama" or "cliproxy"
    model: str            # model name sent upstream
    provider: str         # provider name from providers.yaml (or "ollama")
    tier: int = 0
    privacy_ok: bool = True

    @property
    def key(self) -> str:
        return f"{self.backend}:{self.provider}:{self.model}"


@dataclass
class Alias:
    name: str
    description: str = ""
    targets: list[Target] = field(default_factory=list)
    escalate_to: str | None = None


class RouteTable:
    def __init__(self, aliases: dict[str, Alias], match: dict[str, str], default_alias: str,
                 backends: dict[str, str]):
        self.aliases = aliases
        self.match = match
        self.default_alias = default_alias
        self.backends = backends

    @classmethod
    def load(cls, path: Path, ollama_url: str, cliproxy_url: str) -> "RouteTable":
        data: dict[str, Any] = {}
        if path.exists():
            data = yaml.safe_load(path.read_text()) or {}
        aliases: dict[str, Alias] = {}
        for name, spec in (data.get("aliases") or {}).items():
            targets = [Target(**t) for t in spec.get("targets", [])]
            aliases[name] = Alias(name, spec.get("description", ""), targets, spec.get("escalate_to"))
        if "thoth-coordinator" not in aliases:
            # A fresh install still works before the first render.
            aliases["thoth-coordinator"] = Alias(
                "thoth-coordinator", "Local coordinator",
                [Target("ollama", "thoth-coordinator", "ollama")])
        backends = {"ollama": ollama_url, "cliproxy": cliproxy_url}
        backends.update(data.get("backends") or {})
        return cls(aliases, data.get("match") or {}, data.get("default_alias", "thoth-coordinator"), backends)

    def resolve(self, model: str | None) -> Alias:
        """Exact alias, then glob match, then the default alias."""
        if model and model in self.aliases:
            return self.aliases[model]
        for pattern, alias_name in self.match.items():
            if model and fnmatch.fnmatch(model, pattern) and alias_name in self.aliases:
                return self.aliases[alias_name]
        return self.aliases[self.default_alias]


class Cooldowns:
    """Skips a target after a 429 until its retry time passes."""

    def __init__(self) -> None:
        self._until: dict[str, float] = {}

    def hit(self, target: Target, seconds: float) -> None:
        self._until[target.key] = time.monotonic() + max(seconds, 1.0)

    def active(self, target: Target) -> bool:
        until = self._until.get(target.key)
        return until is not None and until > time.monotonic()

    def snapshot(self) -> dict[str, float]:
        now = time.monotonic()
        return {k: round(v - now) for k, v in self._until.items() if v > now}


def retry_after_seconds(header: str | None, default: float = 60.0) -> float:
    try:
        return float(header) if header else default
    except ValueError:
        return default


# Patterns that suggest secrets or .env content. Requests matching any of
# these never go to providers marked privacy_ok: false.
_SENSITIVE_PATTERNS = [
    re.compile(r"sk-(ant|proj|live|or)-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"(?m)^\s*[A-Z][A-Z0-9_]*(SECRET|TOKEN|PASSWORD|API_KEY)[A-Z0-9_]*\s*=\s*\S{8,}"),
    re.compile(r"\.env(\.[a-z]+)?\b.{0,40}(=|:)", re.IGNORECASE),
]


def contains_sensitive(body: dict[str, Any]) -> bool:
    text = json.dumps(body.get("messages", []), ensure_ascii=False)
    text += json.dumps(body.get("system", ""), ensure_ascii=False)
    # JSON escaping turns newlines into \n; undo it so line-anchored patterns work.
    text = text.replace("\\n", "\n")
    return any(p.search(text) for p in _SENSITIVE_PATTERNS)


def should_escalate(body: dict[str, Any]) -> bool:
    """True when the last two tool results in an Anthropic request are
    identical errors: the coordinator is looping, so a stronger model takes
    this turn."""
    errors: list[str] = []
    for message in body.get("messages", []):
        content = message.get("content")
        if message.get("role") != "user" or not isinstance(content, list):
            continue
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                if block.get("is_error"):
                    errors.append(json.dumps(block.get("content"), sort_keys=True))
                else:
                    errors.clear()
    return len(errors) >= 2 and errors[-1] == errors[-2]


def candidate_targets(alias: Alias, cooldowns: Cooldowns, sensitive: bool) -> list[Target]:
    return [
        t for t in alias.targets
        if not cooldowns.active(t) and (t.privacy_ok or not sensitive)
    ]
