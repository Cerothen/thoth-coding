"""The "thoth" MCP server: lets Claude Code (or any router client) ask about
thoth itself: services, providers and their usage, routing, sub-agents and
MCP servers, and, where the Hub allows it, change a few of those.

It speaks MCP's Streamable HTTP transport in its simplest form (one JSON-RPC
request per POST, answered with plain JSON). The router authenticates the
caller's router key at /mcp and passes the client's name in a header the Hub
proxy never forwards, so the client name here can be trusted.

Access is set per information area and per router client in
/etc/thoth/mcp-access.yaml (Hub tab "Thoth MCP"): off, read or write.
Everything is read-only for every client until someone allows more. MCP calls
don't say which model is asking, so a client key is the finest grain there is:
give a tool its own key (Hub > Keys) to treat it separately.
"""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

import yaml

from ..admin import performance, usage
from ..admin.paths import Paths, write_private
from ..admin.store import load_providers
from . import mcp, services, subagents

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "thoth", "title": "Thoth (this machine's coding platform)", "version": "1"}

AREAS = {
    "status": "Services, their health, installed versions and the coordinator model",
    "providers": "Configured providers (plans, tiers, models; never keys or tokens)",
    "usage": "Usage limits, request counts and costs per provider",
    "routing": "Router aliases and which provider/model each one tries in order",
    "subagents": "Claude Code sub-agents and the model alias each uses",
    "mcp": "Installed MCP servers and the catalog of presets",
}
MODES = ("off", "read", "write")
DEFAULT_MODE = "read"


class ToolError(Exception):
    """A tool failure the caller sees as a tool result with isError."""


# ---------- access control ----------

def access_file(paths: Paths) -> Path:
    return paths.etc / "mcp-access.yaml"


def load_access(paths: Paths) -> dict[str, Any]:
    """{"defaults": {area: mode}, "clients": {client: {area: mode}}}; missing entries fall back."""
    try:
        raw = yaml.safe_load(access_file(paths).read_text()) or {}
    except (OSError, yaml.YAMLError):
        raw = {}
    defaults = {area: DEFAULT_MODE for area in AREAS}
    defaults.update({a: m for a, m in (raw.get("defaults") or {}).items() if a in AREAS and m in MODES})
    clients = {}
    for client, modes in (raw.get("clients") or {}).items():
        clients[str(client)] = {a: m for a, m in (modes or {}).items() if a in AREAS and m in MODES}
    return {"defaults": defaults, "clients": clients}


def save_access(paths: Paths, body: dict[str, Any]) -> dict[str, Any]:
    clean = {"defaults": {}, "clients": {}}
    for area, mode in (body.get("defaults") or {}).items():
        if area not in AREAS or mode not in MODES:
            raise ValueError(f"bad default {area}={mode}")
        clean["defaults"][area] = mode
    for client, modes in (body.get("clients") or {}).items():
        entry = {}
        for area, mode in (modes or {}).items():
            if mode in ("", "default", None):
                continue  # follow the defaults
            if area not in AREAS or mode not in MODES:
                raise ValueError(f"bad setting {client}: {area}={mode}")
            entry[area] = mode
        if entry:
            clean["clients"][str(client)] = entry
    write_private(access_file(paths), "# Thoth MCP access (Hub tab Thoth MCP). off | read | write\n"
                  + yaml.safe_dump(clean, sort_keys=True), 0o600)
    return load_access(paths)


def mode_for(access: dict[str, Any], client: str, area: str) -> str:
    return (access["clients"].get(client) or {}).get(area) or access["defaults"].get(area, DEFAULT_MODE)


# ---------- data readers ----------

def _state(paths: Paths) -> dict[str, Any]:
    try:
        return json.loads((paths.etc / "state.json").read_text())
    except (OSError, ValueError):
        return {}


def _routes(paths: Paths) -> dict[str, Any]:
    try:
        return yaml.safe_load(paths.routes_file.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}


def read_status(paths: Paths, _args: dict[str, Any]) -> dict[str, Any]:
    from .app import ollama_model_info  # app imports this module; import late
    cards = services.load_cards(paths)
    rows = []
    for name, card in cards.items():
        unit = services.managed_unit(card)
        row = {"name": name, "title": card.get("title"), "purpose": card.get("purpose"),
               "port": card.get("port"), "listens_on": card.get("bind")}
        if unit:
            row["unit"] = unit
            row.update(services.unit_status(unit))
        rows.append(row)
    components = _state(paths).get("components") or {}
    versions = {name: info.get("version") for name, info in components.items() if info.get("version")}
    ollama = ollama_model_info(paths)
    return {"services": rows, "versions": versions,
            "coordinator": {"model": ollama["model"], "context": ollama["context"],
                            "keep_alive": (components.get("ollama") or {}).get("keep_alive", "30m")}}


def read_providers(paths: Paths, _args: dict[str, Any]) -> dict[str, Any]:
    keep = ("name", "type", "plan", "tier", "weight", "enabled", "models", "offers", "privacy_ok",
            "price_in", "price_out", "prepaid", "base_url")
    rows = []
    for provider in load_providers(paths):
        data = dataclasses.asdict(provider)
        rows.append({k: data.get(k) for k in keep if data.get(k) not in (None, "", [], {})})
    return {"providers": rows}


def read_usage(paths: Paths, _args: dict[str, Any]) -> dict[str, Any]:
    day = usage.ledger_totals(paths.ledger_file, time.time() - 86400)
    return {"providers": usage.collect(paths), "requests_24h_by_provider": day,
            "note": "Limits come from the headers of recent requests; nothing here contacts a provider."}


def read_performance(paths: Paths, args: dict[str, Any]) -> dict[str, Any]:
    range_name = args.get("range", "24h")
    if range_name not in performance.RANGES:
        raise ToolError("range must be 1h, 24h or 7d")
    data = performance.report(paths, range_name)
    data["local"]["recent"] = data["local"]["recent"][:20]  # enough for a model to reason about
    return data


def read_routing(paths: Paths, _args: dict[str, Any]) -> dict[str, Any]:
    routes = _routes(paths)
    aliases = []
    for name, spec in (routes.get("aliases") or {}).items():
        aliases.append({"alias": name, "description": spec.get("description", ""),
                        "targets": [f"{t.get('provider') or t.get('backend')}/{t.get('model')}"
                                    for t in spec.get("targets") or []],
                        "escalate_to": spec.get("escalate_to")})
    return {"default_alias": routes.get("default_alias"), "aliases": aliases, "match": routes.get("match") or {}}


def read_subagents(paths: Paths, _args: dict[str, Any]) -> dict[str, Any]:
    agents = [{k: a.get(k) for k in ("name", "description", "model", "tools", "shipped", "modified", "removed")
               if a.get(k) not in (None, "")} for a in subagents.list_agents(paths)]
    return {"agents": agents, "model_choices": subagents.model_choices(paths)}


def read_mcp(paths: Paths, _args: dict[str, Any]) -> dict[str, Any]:
    installed = mcp.servers(paths, False)
    presets = mcp.load_presets(paths)
    return {"installed": [{k: s[k] for k in ("name", "enabled", "kind", "state")} for s in installed["servers"]],
            "catalog": [{k: spec.get(k) for k in ("preset", "label", "category", "risk_level", "description")}
                        for spec in presets.values()]}


# ---------- writers (only with "write" access) ----------

def _thoth(argv: list[str]) -> str:
    cli = os.environ.get("THOTH_CLI", "/usr/local/bin/thoth")
    result = subprocess.run([cli, *argv], capture_output=True, text=True, timeout=120, check=False,
                            stdin=subprocess.DEVNULL)
    output = (result.stdout + result.stderr).strip()
    if result.returncode != 0:
        raise ToolError(output[-800:] or f"thoth {' '.join(argv)} failed")
    return output[-800:] or "done"


def _provider_name(paths: Paths, args: dict[str, Any]) -> str:
    name = str(args.get("name", ""))
    if name not in {p.name for p in load_providers(paths)}:
        raise ToolError(f"no provider named {name!r}")
    return name


def write_provider(paths: Paths, args: dict[str, Any]) -> dict[str, Any]:
    name = _provider_name(paths, args)
    done = []
    if "enabled" in args:
        done.append(_thoth(["provider", "enable" if args["enabled"] else "disable", name]))
    if "tier" in args:
        tier = int(args["tier"])
        if tier not in (1, 2, 3):
            raise ToolError("tier must be 1, 2 or 3")
        done.append(_thoth(["provider", "set", name, "--tier", str(tier)]))
    if not done:
        raise ToolError("give enabled and/or tier")
    return {"result": done}


def write_offer(paths: Paths, args: dict[str, Any]) -> dict[str, Any]:
    name = _provider_name(paths, args)
    alias, model = str(args.get("alias", "")), str(args.get("model", ""))
    if not alias or not model or any(c in alias + model for c in " =,\n"):
        raise ToolError("alias and model are required, without spaces, '=' or ','")
    return {"result": _thoth(["provider", "set", name, "--offer", f"{alias}={model}"])}


def write_subagent(paths: Paths, args: dict[str, Any]) -> dict[str, Any]:
    name = str(args.get("name", ""))
    try:
        agent = subagents.get(paths, name)
        if args.get("model"):
            allowed = {c["name"] for c in subagents.model_choices(paths)}
            if args["model"] not in allowed:
                raise ToolError(f"model must be one of: {', '.join(sorted(allowed))}")
            agent["model"] = args["model"]
        if args.get("description"):
            agent["description"] = str(args["description"])
        saved = subagents.save(paths, name, agent, False)
    except subagents.AgentError as exc:
        raise ToolError(exc.message) from exc
    return {"saved": {k: saved.get(k) for k in ("name", "description", "model")}}


def write_mcp(paths: Paths, args: dict[str, Any]) -> dict[str, Any]:
    name = str(args.get("name", ""))
    if name == "thoth":
        raise ToolError("the thoth server can't switch itself off; use the Hub")
    try:
        (mcp.enable if args.get("enabled") else mcp.disable)(paths, name)
    except mcp.McpError as exc:
        raise ToolError(exc.message) from exc
    return {"name": name, "enabled": bool(args.get("enabled"))}


# ---------- tool table ----------

def _schema(properties: dict[str, Any] | None = None, required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": properties or {}, "required": required or [], "additionalProperties": False}


TOOLS: list[dict[str, Any]] = [
    {"name": "thoth_status", "area": "status", "mode": "read", "run": read_status,
     "description": "Thoth services (health, ports), installed versions and the local coordinator model.",
     "inputSchema": _schema()},
    {"name": "thoth_providers", "area": "providers", "mode": "read", "run": read_providers,
     "description": "Configured model providers: type, plan, tier, enabled, models and the router aliases each offers.",
     "inputSchema": _schema()},
    {"name": "thoth_usage", "area": "usage", "mode": "read", "run": read_usage,
     "description": "Remaining usage per provider (5-hour and weekly windows, credits, prepaid balance, metered cost) "
                    "and requests in the last 24 hours. Read from this machine; no provider is contacted.",
     "inputSchema": _schema()},
    {"name": "thoth_performance", "area": "usage", "mode": "read", "run": read_performance,
     "description": "Request speed: tokens per second and time to first word per model, where the local model spends its "
                    "time (waiting, loading, reading prompts, writing), its settings, and likely causes of slowness.",
     "inputSchema": _schema({"range": {"type": "string", "enum": list(performance.RANGES)}})},
    {"name": "thoth_routing", "area": "routing", "mode": "read", "run": read_routing,
     "description": "Router aliases (thoth-coordinator, sonnet, thoth-review, ...) and the provider/model chain each tries.",
     "inputSchema": _schema()},
    {"name": "thoth_subagents", "area": "subagents", "mode": "read", "run": read_subagents,
     "description": "Claude Code sub-agents (name, description, model alias, tools) and the aliases they can use.",
     "inputSchema": _schema()},
    {"name": "thoth_mcp_servers", "area": "mcp", "mode": "read", "run": read_mcp,
     "description": "Installed MCP servers (enabled or not) and the catalog of MCP presets thoth can install.",
     "inputSchema": _schema()},
    {"name": "thoth_provider_update", "area": "providers", "mode": "write", "run": write_provider,
     "description": "Enable or disable a provider, or change its tier (1 drains first).",
     "inputSchema": _schema({"name": {"type": "string"}, "enabled": {"type": "boolean"},
                             "tier": {"type": "integer", "enum": [1, 2, 3]}}, ["name"])},
    {"name": "thoth_routing_set_offer", "area": "routing", "mode": "write", "run": write_offer,
     "description": "Point a router alias at another of a provider's models (thoth provider set NAME --offer alias=model).",
     "inputSchema": _schema({"name": {"type": "string", "description": "provider"},
                             "alias": {"type": "string"}, "model": {"type": "string"}}, ["name", "alias", "model"])},
    {"name": "thoth_subagent_update", "area": "subagents", "mode": "write", "run": write_subagent,
     "description": "Change a sub-agent's model alias or description.",
     "inputSchema": _schema({"name": {"type": "string"}, "model": {"type": "string"},
                             "description": {"type": "string"}}, ["name"])},
    {"name": "thoth_mcp_server_toggle", "area": "mcp", "mode": "write", "run": write_mcp,
     "description": "Enable or disable an installed MCP server (takes effect in new Claude Code sessions).",
     "inputSchema": _schema({"name": {"type": "string"}, "enabled": {"type": "boolean"}}, ["name", "enabled"])},
]


def allowed_tools(access: dict[str, Any], client: str) -> list[dict[str, Any]]:
    tools = []
    for tool in TOOLS:
        mode = mode_for(access, client, tool["area"])
        if mode == "write" or (mode == "read" and tool["mode"] == "read"):
            tools.append(tool)
    return tools


def describe(paths: Paths) -> dict[str, Any]:
    """For the Hub tab: areas, tools and the saved access."""
    return {"areas": [{"area": a, "description": d} for a, d in AREAS.items()],
            "tools": [{k: t[k] for k in ("name", "area", "mode", "description")} for t in TOOLS],
            "modes": list(MODES), "access": load_access(paths)}


# ---------- JSON-RPC ----------

def _result(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def handle(paths: Paths, client: str, message: Any, log: Callable[[str], None] = lambda _: None) -> dict[str, Any] | None:
    """One JSON-RPC message in, one response out (None for notifications)."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(None, -32600, "invalid JSON-RPC request")
    method, request_id, params = message.get("method"), message.get("id"), message.get("params") or {}
    if request_id is None:  # notification, e.g. notifications/initialized
        return None
    if method == "initialize":
        wanted = params.get("protocolVersion")
        return _result(request_id, {
            "protocolVersion": wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
            "instructions": "Facts about this thoth install: call thoth_status, thoth_providers, thoth_usage, "
                            "thoth_routing, thoth_subagents or thoth_mcp_servers. Which tools appear is set in "
                            "the Hub (tab Thoth MCP)."})
    if method == "ping":
        return _result(request_id, {})
    access = load_access(paths)
    tools = {t["name"]: t for t in allowed_tools(access, client)}
    if method == "tools/list":
        return _result(request_id, {"tools": [{k: t[k] for k in ("name", "description", "inputSchema")}
                                              | {"annotations": {"readOnlyHint": t["mode"] == "read"}}
                                              for t in tools.values()]})
    if method == "tools/call":
        name = str(params.get("name", ""))
        tool = tools.get(name)
        if not tool:
            known = any(t["name"] == name for t in TOOLS)
            text = (f"{name} is not allowed for client {client}; change it in the Hub (tab Thoth MCP)"
                    if known else f"unknown tool {name}")
            return _result(request_id, {"isError": True, "content": [{"type": "text", "text": text}]})
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return _error(request_id, -32602, "arguments must be an object")
        if tool["mode"] == "write":
            log(f"thoth MCP: {client} called {name} {json.dumps(args)[:300]}")
        try:
            data = tool["run"](paths, args)
        except ToolError as exc:
            return _result(request_id, {"isError": True, "content": [{"type": "text", "text": str(exc)}]})
        except Exception as exc:  # a broken reader must not take the whole server down
            log(f"thoth MCP: {name} failed: {exc!r}")
            return _result(request_id, {"isError": True,
                                        "content": [{"type": "text", "text": f"{name} failed: {type(exc).__name__}: {exc}"}]})
        text = json.dumps(data, indent=1, default=str)
        return _result(request_id, {"content": [{"type": "text", "text": text}], "structuredContent": data})
    if method in ("resources/list", "prompts/list"):
        return _result(request_id, {method.split("/")[0]: []})
    return _error(request_id, -32601, f"method not found: {method}")


def client_names(paths: Paths) -> list[str]:
    """Router clients that could call the server (one per router key)."""
    if not paths.router_keys_file.exists():
        return []
    return [line.split()[0] for line in paths.router_keys_file.read_text().splitlines() if len(line.split()) == 2]


# ---------- registration with Claude Code ----------

MCP_URL = "http://127.0.0.1:4000/mcp"


def _router_key(paths: Paths, client: str) -> str:
    if not paths.router_keys_file.exists():
        return ""
    for line in paths.router_keys_file.read_text().splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == client:
            return parts[1]
    return ""


def registration(paths: Paths) -> dict[str, Any]:
    """Whether the dev user's Claude Code knows the thoth server, with the right key."""
    try:
        user = mcp.dev_user(paths)
        config = (mcp._user_config(user).get("mcpServers") or {}).get("thoth")
    except mcp.McpError as exc:
        return {"registered": False, "problem": exc.message}
    disabled = "thoth" in mcp._stash(paths)
    if not config:
        return {"registered": False, "disabled": disabled, "user": user,
                "problem": "disabled in the Hub's MCP tab" if disabled else "not in Claude Code's user config"}
    key_ok = (config.get("headers") or {}).get("Authorization") == f"Bearer {_router_key(paths, 'claude-code')}"
    return {"registered": True, "user": user, "url": config.get("url"), "key_ok": key_ok,
            "problem": "" if key_ok else "registered with an old router key: register again"}


def register(paths: Paths) -> dict[str, Any]:
    """claude mcp add --scope user --transport http thoth ... as the dev user."""
    key = _router_key(paths, "claude-code")
    if not key:
        raise ToolError("no router key for claude-code (thoth key add claude-code)")
    user = mcp.dev_user(paths)
    mcp.run_claude(user, ["mcp", "remove", "thoth", "--scope", "user"], 60)
    result = mcp.run_claude(user, ["mcp", "add", "--scope", "user", "--transport", "http", "thoth", MCP_URL,
                                   "--header", f"Authorization: Bearer {key}"], 60)
    if result.returncode != 0:
        raise ToolError((result.stderr or result.stdout).replace(key, "<key>").strip()[-500:])
    return registration(paths)

