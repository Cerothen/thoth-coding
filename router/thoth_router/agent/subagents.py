"""Claude Code sub-agents of the dev user (~/.claude/agents/*.md), for the Hub.

Each file is YAML front matter (name, description, model, tools,
disallowedTools) followed by the agent's prompt. `model` is a router alias
(thoth-local, thoth-single-file, haiku, ...): Claude Code sends it to the
router, which picks the provider. thoth's installer leaves agents edited here
alone and does not bring back ones removed here (see claude_sync_agents).
"""

from __future__ import annotations

import os
import pwd
import re
from pathlib import Path
from typing import Any

import yaml

from ..admin.paths import Paths
from .mcp import dev_user

NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
FIELDS = ("name", "description", "model", "tools", "disallowedTools")
REMOVED_FILE = ".thoth-removed"
SHIPPED_DIR = ".thoth-shipped"


class AgentError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _owner(paths: Paths) -> pwd.struct_passwd:
    try:
        return pwd.getpwnam(dev_user(paths))
    except KeyError as exc:
        raise AgentError(503, "the dev user does not exist; is claude-code installed?") from exc


def agents_dir(paths: Paths) -> Path:
    return Path(_owner(paths).pw_dir) / ".claude" / "agents"


def templates_dir(paths: Paths) -> Path:
    return paths.home / "templates" / "claude" / "agents"


def parse(text: str) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    prompt = text
    if text.startswith("---"):
        _, _, rest = text.partition("\n")
        header, sep, body = rest.partition("\n---")
        if sep:
            try:
                meta = yaml.safe_load(header) or {}
            except yaml.YAMLError:
                # Hand-written files often have an unquoted ": " in the description.
                meta = dict(line.split(":", 1) for line in header.splitlines() if ":" in line)
                meta = {k.strip(): v.strip() for k, v in meta.items()}
            prompt = body.partition("\n")[2]
    agent = {field: str(meta.get(field) or "") for field in FIELDS}
    agent["prompt"] = prompt.strip()
    return agent


def render(agent: dict[str, Any]) -> str:
    lines = ["---"]
    for field in FIELDS:
        value = str(agent.get(field) or "").strip()
        if value:
            # Quote only when YAML would otherwise misread the value.
            dumped = yaml.safe_dump({field: value}, default_flow_style=False, width=10_000).strip()
            lines.append(dumped)
    lines += ["---", str(agent.get("prompt") or "").strip(), ""]
    return "\n".join(lines)


def _check_name(name: str) -> None:
    if not NAME.match(name):
        raise AgentError(400, "agent names use lower-case letters, digits and dashes (max 64)")


def _removed(directory: Path) -> set[str]:
    try:
        return {line.strip() for line in (directory / REMOVED_FILE).read_text().splitlines() if line.strip()}
    except OSError:
        return set()


def _write(paths: Paths, path: Path, text: str) -> None:
    owner = _owner(paths)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    os.chown(tmp, owner.pw_uid, owner.pw_gid)
    tmp.chmod(0o644)
    tmp.replace(path)


def list_agents(paths: Paths) -> list[dict[str, Any]]:
    directory = agents_dir(paths)
    shipped = {p.stem: p.read_text() for p in templates_dir(paths).glob("*.md")}
    agents = []
    for file in sorted(directory.glob("*.md")):
        text = file.read_text(errors="replace")
        agent = parse(text)
        agent["name"] = agent["name"] or file.stem
        agent["file"] = file.name
        agent["shipped"] = file.stem in shipped
        agent["modified"] = file.stem in shipped and text != shipped[file.stem]
        agents.append(agent)
    present = {a["file"][:-3] for a in agents}
    removed = sorted(_removed(directory) & set(shipped) - present)
    return agents + [{"name": name, "file": f"{name}.md", "shipped": True, "removed": True,
                      **{k: v for k, v in parse(shipped[name]).items() if k != "name"}} for name in removed]


def save(paths: Paths, name: str, fields: dict[str, Any], create: bool) -> dict[str, Any]:
    _check_name(name)
    directory = agents_dir(paths)
    path = directory / f"{name}.md"
    if create and path.exists():
        raise AgentError(409, f"an agent named {name} already exists")
    if not create and not path.exists():
        raise AgentError(404, f"no agent named {name}")
    agent = {field: str(fields.get(field) or "").strip() for field in FIELDS}
    agent["name"] = name
    agent["prompt"] = str(fields.get("prompt") or "").strip()
    if not agent["description"]:
        raise AgentError(400, "a description is required: Claude Code picks agents by it")
    if not agent["prompt"]:
        raise AgentError(400, "the prompt is empty")
    if "\n" in agent["description"]:
        raise AgentError(400, "the description must be one line")
    _write(paths, path, render(agent))
    _forget_removed(paths, directory, name)
    return parse(path.read_text())


def remove(paths: Paths, name: str) -> None:
    _check_name(name)
    directory = agents_dir(paths)
    path = directory / f"{name}.md"
    if not path.exists():
        raise AgentError(404, f"no agent named {name}")
    path.unlink()
    if (templates_dir(paths) / f"{name}.md").exists():
        # A shipped agent: remember, so the next install or update leaves it out.
        removed = _removed(directory) | {name}
        _write(paths, directory / REMOVED_FILE, "\n".join(sorted(removed)) + "\n")


def reset(paths: Paths, name: str) -> dict[str, Any]:
    """Puts back thoth's own version of a shipped agent (also one removed earlier)."""
    _check_name(name)
    template = templates_dir(paths) / f"{name}.md"
    if not template.exists():
        raise AgentError(404, f"{name} is not one of thoth's agents")
    directory = agents_dir(paths)
    text = template.read_text()
    _write(paths, directory / f"{name}.md", text)
    _write(paths, directory / SHIPPED_DIR / f"{name}.md", text)
    _forget_removed(paths, directory, name)
    return parse(text)


def _forget_removed(paths: Paths, directory: Path, name: str) -> None:
    removed = _removed(directory)
    if name in removed:
        _write(paths, directory / REMOVED_FILE, "\n".join(sorted(removed - {name})) + "\n")


def get(paths: Paths, name: str) -> dict[str, Any]:
    _check_name(name)
    path = agents_dir(paths) / f"{name}.md"
    if not path.exists():
        raise AgentError(404, f"no agent named {name}")
    return parse(path.read_text())


def model_choices(paths: Paths) -> list[dict[str, str]]:
    """Router aliases an agent can use, with what each routes to now."""
    try:
        routes = yaml.safe_load((paths.etc / "routes.yaml").read_text()) or {}
    except (OSError, yaml.YAMLError):
        routes = {}
    choices = [{"name": "inherit", "routes_to": "the main session's model"}]
    for alias, spec in (routes.get("aliases") or {}).items():
        targets = [f"{t.get('provider') or t.get('backend')}/{t.get('model')}" for t in spec.get("targets") or []]
        choices.append({"name": alias, "description": spec.get("description", ""),
                        "routes_to": " -> ".join(targets) or "nothing yet (add a provider)"})
    return choices
