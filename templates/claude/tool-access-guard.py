#!/usr/bin/env python3
"""Claude Code hook: what each model and sub-agent may do, as set in the Hub
(Sub-agents tab, Tool access) or with `thoth access`.

PreToolUse: allows, asks about or refuses the call. SessionStart, SubagentStart
and UserPromptSubmit: tell the model its current access, so it doesn't rely on
an older CLAUDE.md. The settings are read on every call, so a change applies
to running sessions too.

This guides models; it is not a sandbox. A program started from Bash can still
write files.

Standard library only: it runs as the dev user with the system's python3.
thoth-admin loads this same file, so the Hub and the CLI follow the same rules.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

SETTINGS_FILE = Path(os.environ.get("THOTH_ETC", "/etc/thoth")) / "tool-access.json"
COORDINATOR = "thoth-coordinator"

AREAS = {
    "files": "Edit and write files, also from Bash (sed -i, tee, > file) or an MCP server such as Serena",
    "bash": "Run shell commands",
    "web": "Web search and fetching pages",
    "mcp": "Every MCP server's tools",
    "agents": "Hand work to sub-agents",
}
# From least to most strict: when a call touches several areas, the strictest wins.
MODES = ("auto", "allow", "ask", "deny")
RULE_KINDS = ("deny", "ask", "allow")

# Used until something is saved. The small local model tends to edit files
# itself instead of delegating, and makes a mess of them.
DEFAULTS: dict[str, Any] = {
    "default": {area: "allow" for area in AREAS},
    "models": {COORDINATOR: {"files": "deny"}},
    "agents": {},
}

FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SHELL_TOOLS = {"Bash", "Monitor"}
WEB_TOOLS = {"WebSearch", "WebFetch"}
AGENT_TOOLS = {"Agent", "Task"}
WEB_MCP_SERVERS = {"searxng", "fetch"}
# MCP tools that change files or run commands, by tool name, whatever the server is called.
MCP_FILE_TOOL = re.compile(
    r"^(create_text_file|write_file|write_pdf|edit_file|edit_block|move_file|delete_file|create_directory"
    r"|replace_\w+|insert_(after|before)_symbol|insert_at_line|delete_lines|rename_symbol|safe_delete_symbol)$")
MCP_SHELL_TOOL = re.compile(r"^(execute_shell_command|execute_command|start_process|interact_with_process)$")
# In-place edits and redirections into files (not /dev/null or 2>&1).
WRITES_FILE = re.compile(r"\b(sed|perl)\s+(-\w*\s+)*-\w*i|\btee\b|(^|[^0-9&<>])>>?\s*(?!/dev/|&)[^\s|;&]")

DELEGATE = ("You are the coordinator: do not change files yourself. Call the Agent tool with subagent_type "
            "single-file-coder (one file) or multi-file-architect (several files), and give it the file paths, "
            "what to change and how to check it.")


# ---------- settings ----------

def load_settings(path: Path = SETTINGS_FILE) -> dict[str, Any]:
    try:
        settings = json.loads(path.read_text())
        if isinstance(settings, dict):
            return settings
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        print(f"thoth: {path} is unreadable, using the default tool access: {exc}", file=sys.stderr)
    return DEFAULTS


def _model_entry(models: dict[str, Any], model: str) -> dict[str, Any]:
    """The model's own entry, else the first pattern (claude-sonnet-*) that matches."""
    if model in models:
        return models[model]
    return next((entry for name, entry in models.items() if fnmatch.fnmatchcase(model, name)), {})


def access_for(settings: dict[str, Any], model: str, agent: str = "") -> dict[str, Any]:
    """Merged access: everyone, then the model, then the sub-agent (last one set wins). Rules add up.

    The coordinator's entry is for the main session only: a sub-agent that
    inherits its model exists to do the work the coordinator hands over.
    """
    model = re.sub(r"\[.*\]$", "", model)  # opus[1m] is opus
    layers = [settings.get("default") or {}]
    if not (agent and model == COORDINATOR):
        layers.append(_model_entry(settings.get("models") or {}, model))
    if agent:
        layers.append((settings.get("agents") or {}).get(agent) or {})
    access: dict[str, Any] = {area: "allow" for area in AREAS}
    rules: dict[str, list[str]] = {kind: [] for kind in RULE_KINDS}
    for layer in layers:
        access.update({area: layer[area] for area in AREAS if layer.get(area) in MODES})
        for kind in RULE_KINDS:
            rules[kind] += (layer.get("rules") or {}).get(kind) or []
    return {**access, "rules": rules}


# ---------- deciding one call ----------

def _mcp_parts(tool: str) -> tuple[str, str]:
    """mcp__serena__replace_content -> (serena, replace_content)."""
    if not tool.startswith("mcp__"):
        return "", ""
    server, _, name = tool[len("mcp__"):].partition("__")
    return server, name


def areas_of(tool: str, tool_input: dict[str, Any]) -> list[str]:
    server, mcp_tool = _mcp_parts(tool)
    areas = []
    if tool in FILE_TOOLS or MCP_FILE_TOOL.match(mcp_tool):
        areas.append("files")
    if tool in SHELL_TOOLS or MCP_SHELL_TOOL.match(mcp_tool):
        areas.append("bash")
        if WRITES_FILE.search(str(tool_input.get("command") or "")):
            areas.append("files")
    if tool in WEB_TOOLS or server in WEB_MCP_SERVERS:
        areas.append("web")
    if server:
        areas.append("mcp")
    if tool in AGENT_TOOLS:
        areas.append("agents")
    return areas


def _command_parts(command: str) -> list[str]:
    """Each command of a line: `a && b $(c)` -> a, b, c. Quotes are not parsed,
    so a quoted separator only makes an exception harder to match."""
    command = re.sub(r"\d*>&\d", " ", command)
    return [part.strip() for part in re.split(r"[;&|\n`()]+|\$\(", command) if part.strip(" $")]


def _argument(tool_input: dict[str, Any]) -> str:
    for key in ("file_path", "notebook_path", "url", "query", "subagent_type"):
        if tool_input.get(key):
            return str(tool_input[key])
    return ""


def _matches(text: str, pattern: str) -> bool:
    # "git push *" also means plain "git push".
    return fnmatch.fnmatchcase(text, pattern) or (pattern.endswith(" *") and text == pattern[:-2])


def rule_matches(rule: str, tool: str, tool_input: dict[str, Any], every_part: bool) -> bool:
    """`Tool` or `Tool(pattern)`, * matches anything. A Bash pattern is checked
    against each command of the line; an exception must cover every one."""
    name, has_pattern, pattern = rule.partition("(")
    if not fnmatch.fnmatchcase(tool, name.strip()):
        return False
    if not has_pattern:
        return True
    pattern = pattern.rstrip()[:-1]
    if tool in SHELL_TOOLS:
        parts = _command_parts(str(tool_input.get("command") or ""))
        return bool(parts) and (all if every_part else any)(_matches(part, pattern) for part in parts)
    return _matches(_argument(tool_input), pattern)


def _exception_applies(rules: list[str], tool: str, tool_input: dict[str, Any]) -> bool:
    if tool not in SHELL_TOOLS:
        return any(rule_matches(rule, tool, tool_input, True) for rule in rules)
    # Different commands of one line may be covered by different exceptions.
    parts = _command_parts(str(tool_input.get("command") or ""))
    return bool(parts) and all(
        any(rule_matches(rule, tool, {"command": part}, True) for rule in rules) for part in parts)


def decide(access: dict[str, Any], tool: str, tool_input: dict[str, Any]) -> tuple[str, str]:
    """(mode, why). Order: never rules, always-ask rules, exceptions, then the areas."""
    for mode in ("deny", "ask"):
        for rule in access["rules"][mode]:
            if rule_matches(rule, tool, tool_input, False):
                return mode, f"rule {rule}"
    areas = areas_of(tool, tool_input)
    if _exception_applies(access["rules"]["allow"], tool, tool_input):
        # An exception for a command doesn't let it write files.
        areas = ["files"] if tool in SHELL_TOOLS and "files" in areas else []
    if not areas:
        return "allow", ""
    strictest = max(areas, key=lambda area: MODES.index(access[area]))
    return access[strictest], strictest


# ---------- the hook ----------

def _agent_model(agent: str) -> str:
    """A sub-agent's model alias from its file (SubagentStart doesn't name the model)."""
    try:
        text = (Path.home() / ".claude" / "agents" / f"{agent}.md").read_text()
    except (OSError, ValueError):
        return ""
    found = re.search(r"^model:\s*['\"]?([^\s'\"]+)", text.partition("\n---")[0], re.M)
    return found.group(1) if found and found.group(1) != "inherit" else ""


def _session_settings() -> dict[str, Any]:
    settings = load_settings()
    # The switch from before this was configurable; it only lifts the default.
    if settings is DEFAULTS and os.environ.get("THOTH_COORDINATOR_MAY_EDIT") == "1":
        return {**DEFAULTS, "models": {}}
    return settings


def _payload_access(payload: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    # Only sub-agents have an agent_id; `claude --agent x` sets agent_type alone.
    agent = str(payload.get("agent_type") or "") if payload.get("agent_id") else ""
    model = str(payload.get("model") or (agent and _agent_model(agent))
                or os.environ.get("ANTHROPIC_MODEL") or COORDINATOR)
    return model, agent, access_for(_session_settings(), model, agent)


def _output(event: str, **fields: str) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, **fields}}))


def check_tool(payload: dict[str, Any]) -> None:
    model, agent, access = _payload_access(payload)
    mode, why = decide(access, str(payload.get("tool_name") or ""), payload.get("tool_input") or {})
    who = f"sub-agent {agent}" if agent else model
    if mode == "allow":
        return  # Claude Code's own permission rules decide
    if mode == "deny" and why == "files" and not agent and model == COORDINATOR and access["agents"] != "deny":
        reason = DELEGATE
    elif mode == "deny":
        reason = (f"Not allowed for {who} (thoth tool access: {why}). Don't try another way around it; "
                  "say what you need, or leave it to a sub-agent that may do it.")
    else:
        reason = f"thoth tool access for {who}: {why}"
    _output("PreToolUse", permissionDecision="allow" if mode == "auto" else mode, permissionDecisionReason=reason)


def describe(access: dict[str, Any], who: str) -> str:
    refused = [area for area in AREAS if access[area] == "deny"]
    lines = [f"Tool access of {who}, set by the user in thoth. It overrides what CLAUDE.md says about it.",
             "You may use yourself: " + (", ".join(a for a in AREAS if a not in refused) or "none") + "."]
    if refused:
        lines.append("Refused: " + ", ".join(refused) + ".")
    for kind, label in (("deny", "Never"), ("allow", "Allowed anyway")):
        if access["rules"][kind]:
            lines.append(f"{label}: " + ", ".join(access["rules"][kind]) + ".")
    return " ".join(lines)


def tell_access(payload: dict[str, Any], event: str) -> None:
    model, agent, access = _payload_access(payload)
    who = f"sub-agent {agent}" if agent else model
    if not agent and not payload.get("model"):
        # These events don't name the main session's model, and /model may have changed it.
        who += " (ignore this if you run on another model)"
    text = describe(access, who)
    shipped = access == access_for(DEFAULTS, model, agent)
    if event == "SubagentStart":
        if not shipped:
            _output(event, additionalContext=text)
        return
    # In the main session: at the start, and again only after a change.
    session = str(payload.get("session_id") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", session):
        return
    marker = Path.home() / ".cache" / "thoth" / "access" / session
    current = "shipped" if shipped else hashlib.sha256(text.encode()).hexdigest()
    told = marker.read_text() if marker.exists() else "shipped"
    if current == told and (shipped or event == "UserPromptSubmit"):
        return
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(current)
    _output(event, additionalContext=text)


def main() -> None:
    payload = json.load(sys.stdin)
    event = payload.get("hook_event_name") or "PreToolUse"
    if event == "PreToolUse":
        check_tool(payload)
    else:
        tell_access(payload, event)


if __name__ == "__main__":
    main()
