"""What each model and sub-agent may do in Claude Code: the settings behind
`thoth access` and the Hub's Tool access table.

Saved in /etc/thoth/tool-access.json: root writes it, the dev user's Claude
Code hook (templates/claude/tool-access-guard.py) reads it on every tool call.
The rules themselves live in that hook file, which is loaded here, so there is
one implementation. A saved file replaces the hook's defaults completely.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import yaml

from .paths import Paths, write_private

HOOK_FILE = "templates/claude/tool-access-guard.py"


def _load_hook():
    # Next to this package in the release, whatever THOTH_HOME says.
    path = Path(__file__).resolve().parents[3] / HOOK_FILE
    if not path.exists():
        path = Paths.from_env().home / HOOK_FILE
    spec = importlib.util.spec_from_file_location("thoth_tool_access_guard", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = _load_hook()
AREAS, MODES, RULE_KINDS, COORDINATOR = guard.AREAS, guard.MODES, guard.RULE_KINDS, guard.COORDINATOR
MODE_HELP = {
    "auto": "runs without asking",
    "allow": "Claude Code's own permission prompts apply",
    "ask": "always asks you first",
    "deny": "refused",
}
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:*-]{0,127}$")
RULE = re.compile(r"^[A-Za-z][A-Za-z0-9_*-]*(\(.+\))?$")
EVERYONE = ("everyone", "default")


class AccessError(Exception):
    pass


def settings_file(paths: Paths) -> Path:
    return paths.etc / "tool-access.json"


def load(paths: Paths) -> dict[str, Any]:
    settings = copy.deepcopy(guard.load_settings(settings_file(paths)))
    for section in ("default", "models", "agents"):
        settings.setdefault(section, {})
    return settings


# ---------- saving ----------

def _clean_entry(who: str, entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise AccessError(f"{who}: expected an object")
    clean: dict[str, Any] = {}
    for area, mode in entry.items():
        if area == "rules" or mode in ("", None, "default"):
            continue  # follows the row above
        if area not in AREAS:
            raise AccessError(f"{who}: unknown area {area!r} (one of: {', '.join(AREAS)})")
        if mode not in MODES:
            raise AccessError(f"{who}: {area} must be one of: {', '.join(MODES)}, default")
        clean[area] = mode
    rules = {}
    for kind, values in (entry.get("rules") or {}).items():
        if kind not in RULE_KINDS or not isinstance(values, list):
            raise AccessError(f"{who}: bad rules {kind!r}")
        values = list(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))
        for value in values:
            if not RULE.match(value):
                raise AccessError(f"{who}: bad rule {value!r}; write Tool or Tool(pattern), e.g. Bash(git push *)")
        if values:
            rules[kind] = values
    if rules:
        clean["rules"] = rules
    return clean


def save(paths: Paths, settings: Any) -> None:
    if not isinstance(settings, dict):
        raise AccessError("expected the settings as an object")
    clean: dict[str, Any] = {"default": {area: "allow" for area in AREAS}, "models": {}, "agents": {}}
    clean["default"].update(_clean_entry("everyone", settings.get("default") or {}))
    for section in ("models", "agents"):
        for name, entry in (settings.get(section) or {}).items():
            if not NAME.match(name):
                raise AccessError(f"bad name {name!r}")
            entry = _clean_entry(name, entry)
            if entry:
                clean[section][name] = entry
    # Holds no secrets, and the dev user's hook has to read it.
    write_private(settings_file(paths), json.dumps(clean, indent=2) + "\n", 0o644)


# ---------- who ----------

def agents(paths: Paths) -> list[dict[str, Any]]:
    from ..agent import subagents  # imports this package; import late
    try:
        return [a for a in subagents.list_agents(paths) if not a.get("removed")]
    except (subagents.AgentError, OSError):
        return []


def aliases(paths: Paths) -> list[str]:
    try:
        return list((yaml.safe_load(paths.routes_file.read_text()) or {}).get("aliases") or {})
    except (OSError, yaml.YAMLError):
        return []


def find(paths: Paths, who: str) -> tuple[str, str]:
    """A name from the command line as (section, name)."""
    if who in EVERYONE:
        return "default", ""
    if who == "coordinator":
        return "models", COORDINATOR
    section, _, name = who.partition(":")
    if section in ("model", "agent") and name:
        if not NAME.match(name):
            raise AccessError(f"bad name {name!r}")
        return section + "s", name
    settings = load(paths)
    is_agent = who in {a["name"] for a in agents(paths)} | set(settings["agents"])
    is_model = who in set(aliases(paths)) | set(settings["models"]) | {COORDINATOR}
    if is_agent and is_model:
        raise AccessError(f"{who} is both a model and a sub-agent: write model:{who} or agent:{who}")
    if not is_agent and not is_model:
        raise AccessError(f"no model alias or sub-agent named {who!r} (model:{who} sets it anyway)")
    return ("agents" if is_agent else "models"), who


def _label(section: str, name: str) -> str:
    return name or "everyone"


# ---------- commands ----------

def change(paths: Paths, who: str, areas: dict[str, str], rules: dict[str, list[str] | None],
           clear_rules: bool) -> str:
    section, name = find(paths, who)
    settings = load(paths)
    entry = settings["default"] if section == "default" else settings[section].setdefault(name, {})
    unknown = set(areas) - set(AREAS)
    if unknown:
        raise AccessError(f"unknown area {sorted(unknown)[0]!r} (one of: {', '.join(AREAS)})")
    for area, mode in areas.items():
        if not mode:
            raise AccessError(f"{area}: say which mode, e.g. {area}=allow")
    entry.update(areas)
    kept = {} if clear_rules else entry.get("rules") or {}
    entry["rules"] = {kind: (kept.get(kind) or []) + (rules.get(kind) or []) for kind in RULE_KINDS}
    save(paths, settings)
    return _label(section, name)


def reset(paths: Paths, who: str = "") -> str:
    if not who:
        settings_file(paths).unlink(missing_ok=True)
        return "everything"
    section, name = find(paths, who)
    settings, shipped = load(paths), copy.deepcopy(guard.DEFAULTS)
    if section == "default":
        settings["default"] = shipped["default"]
    else:
        settings[section][name] = shipped[section].get(name, {})
    save(paths, settings)
    return _label(section, name)


def explain(paths: Paths, who: str, tool: str, argument: str) -> tuple[str, str]:
    """What the hook would do with a call: (mode, which area or rule decided)."""
    section, name = find(paths, who)
    model, agent = (name if section == "models" else ""), (name if section == "agents" else "")
    if agent:
        model = next((a["model"] for a in agents(paths) if a["name"] == agent), "")
    key = {"Bash": "command", "Monitor": "command", "WebFetch": "url", "WebSearch": "query",
           "Agent": "subagent_type", "Task": "subagent_type"}.get(tool, "file_path")
    return guard.decide(guard.access_for(load(paths), model, agent), tool, {key: argument})


def describe(paths: Paths) -> dict[str, Any]:
    """For the Hub: the settings and every row it can show."""
    settings = load(paths)
    return {
        "settings": settings,
        "customised": settings_file(paths).exists(),
        "areas": [{"area": area, "description": text} for area, text in AREAS.items()],
        "modes": [{"mode": mode, "description": MODE_HELP[mode]} for mode in MODES],
        "coordinator": COORDINATOR,
        "models": aliases(paths),
        "agents": [{key: a.get(key, "") for key in ("name", "model", "tools", "disallowedTools")}
                   for a in agents(paths)],
    }
