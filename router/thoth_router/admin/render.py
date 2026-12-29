"""Renders every generated file from providers.yaml + aliases.yaml:
CLIProxyAPI config, routes.yaml, the Gemini-FastAPI env file and hub data.
Pure functions build the content; `render_all` writes and reloads."""

from __future__ import annotations

import grp
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import yaml

from .. import hubconfig
from . import openwebui_oidc
from .paths import Paths, read_env_file, write_private
from .store import Provider, load_catalog, load_providers, plan_models, provider_offers

LOCAL_TARGET = {"backend": "ollama", "model": "thoth-coordinator", "provider": "ollama", "tier": 0, "privacy_ok": True}
ALIAS_FIELDS = ("description", "local", "local_fallback", "escalate_to")


def load_alias_changes(paths: Paths) -> dict[str, Any]:
    """Aliases added or changed in the Hub (or `thoth alias`), and removed ones."""
    if not paths.alias_changes_file.exists():
        return {"aliases": {}, "removed": []}
    data = yaml.safe_load(paths.alias_changes_file.read_text()) or {}
    return {"aliases": data.get("aliases") or {}, "removed": list(data.get("removed") or [])}


def load_aliases(paths: Paths) -> dict[str, Any]:
    """The shipped aliases (or /etc/thoth/aliases.yaml) with the changes on top.
    Changes are kept apart so a thoth update still brings new shipped aliases."""
    spec = yaml.safe_load(paths.aliases_file.read_text()) or {}
    changes = load_alias_changes(paths)
    aliases = dict(spec.get("aliases") or {})
    for name in changes["removed"]:
        aliases.pop(name, None)
    for name, fields in changes["aliases"].items():
        aliases[name] = {**aliases.get(name, {}), **(fields or {})}
        # A cleared escalation or flag is stored as null.
        aliases[name] = {k: v for k, v in aliases[name].items() if v is not None}
    return {**spec, "aliases": aliases}

# Kinds whose models get a "<provider>/<model>" alias in CLIProxyAPI so the
# router can aim at one provider even when model names collide.
_PREFIXED_KINDS = {"claude-api", "openai-compat", "gemini-web"}


def cliproxy_priority(provider: Provider) -> int:
    """Higher drains first in CLIProxyAPI: tier 1 before 2 before 3, weight breaks ties."""
    return (4 - provider.tier) * 100 + provider.weight


def upstream_model(provider: Provider, kind: str, model: str) -> str:
    if kind == "gemini-web":
        return f"gemini-web/{model}"
    if kind == "copilot":  # CLIProxyAPI lists every Copilot model as copilot/<model>
        return f"copilot/{model}"
    return f"{provider.name}/{model}" if kind in _PREFIXED_KINDS else model


def _read_key(paths: Paths, provider: Provider) -> str:
    key_file = paths.credentials_dir / f"{provider.name}.key"
    return key_file.read_text().strip() if key_file.exists() else ""


def listen_address(components: dict[str, Any], name: str, default: str) -> str:
    """Mirrors service_bind in lib/common.sh: `thoth expose` stores all/local per service."""
    listen = (components.get(name) or {}).get("listen")
    return {"all": "0.0.0.0", "local": "127.0.0.1"}.get(listen, default)


def build_cliproxy_config(paths: Paths, providers: list[Provider], catalog: dict[str, Any],
                          secrets: dict[str, str], host: str = "127.0.0.1",
                          behind_caddy: bool = False) -> dict[str, Any]:
    config: dict[str, Any] = {
        "config-version": 8,
        "server": {"host": host, "port": 8317},
        "access": {"api-keys": [secrets.get("CLIPROXY_CLIENT_KEY", "")]},
        "oauth": {"auth-dir": str(paths.cliproxy_auth_dir)},
        # The management web panel (/management.html) refuses other machines unless
        # allow-remote is on, so it follows the service's own loopback/all-interfaces
        # choice (thoth expose cliproxyapi all), and is on behind Caddy
        # (https://<host>/proxyadmin). The secret key still guards it.
        "management": {"allow-remote": behind_caddy or host not in ("127.0.0.1", "localhost"),
                       "secret-key": secrets.get("CLIPROXY_MANAGEMENT_KEY", "")},
        # Subscriptions drain before prepaid and metered keys.
        "routing": {"strategy": "fill-first"},
        "quota-exceeded": {"switch-project": True, "switch-preview-model": True},
    }
    groups: dict[str, list[dict[str, Any]]] = {"claude": [], "gemini": [], "openai-compatibility": []}
    gemini_web_models: list[str] = []
    gemini_web_priority = 0

    for provider in providers:
        if not provider.enabled:
            continue
        spec = catalog[provider.type]
        kind = spec["cliproxy"]["kind"]
        models = plan_models(spec, provider)
        base_url = provider.base_url or spec["cliproxy"].get("base_url", "")
        if kind == "claude-api":
            groups["claude"].append({
                "name": provider.name, "base-url": base_url, "priority": cliproxy_priority(provider),
                "keys": [{"api-key": _read_key(paths, provider)}],
                "models": [{"name": m, "alias": upstream_model(provider, kind, m)} for m in models],
            })
        elif kind == "gemini-api":
            groups["gemini"].append({
                "name": provider.name, "priority": cliproxy_priority(provider),
                "keys": [{"api-key": _read_key(paths, provider)}],
            })
        elif kind == "openai-compat":
            groups["openai-compatibility"].append({
                "name": provider.name, "base-url": base_url, "priority": cliproxy_priority(provider),
                "keys": [{"api-key": _read_key(paths, provider)}],
                "models": [{"name": m, "alias": upstream_model(provider, kind, m)} for m in models],
            })
        elif kind == "gemini-web":
            gemini_web_models.extend(m for m in models if m not in gemini_web_models)
            gemini_web_priority = max(gemini_web_priority, cliproxy_priority(provider))
        # OAuth providers live in the auth dir; nothing to add here.

    if gemini_web_models:
        groups["openai-compatibility"].append({
            "name": "gemini-web", "base-url": "http://127.0.0.1:8000/v1", "priority": gemini_web_priority,
            "keys": [{"api-key": secrets.get("GEMINI_FASTAPI_KEY", "")}],
            "models": [{"name": m, "alias": f"gemini-web/{m}"} for m in gemini_web_models],
        })
    config["api-keys"] = {k: v for k, v in groups.items() if v}
    return config


def load_routing_order(paths: Paths) -> dict[str, list[str]]:
    """Failover order set per alias (`thoth routing order`): alias -> provider names."""
    try:
        data = yaml.safe_load(paths.routing_file.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}
    order = data.get("order") or {}
    return {str(k): [str(n) for n in v] for k, v in order.items() if isinstance(v, list)}


def build_routes(providers: list[Provider], catalog: dict[str, Any], aliases_spec: dict[str, Any],
                 order: dict[str, list[str]] | None = None) -> dict[str, Any]:
    # Ties on tier and weight go to the provider added first (its place in
    # providers.yaml), so a newly added account never silently takes over.
    position = {p.name: index for index, p in enumerate(providers)}
    ordered = sorted((p for p in providers if p.enabled), key=lambda p: (p.tier, -p.weight, position[p.name]))
    aliases: dict[str, Any] = {}
    for alias_name, alias_spec in (aliases_spec.get("aliases") or {}).items():
        targets: list[dict[str, Any]] = []
        seen: set[str] = set()
        # An order set for this alias wins; providers it doesn't name follow by tier and weight.
        chosen = (order or {}).get(alias_name) or []
        rank = {name: index for index, name in enumerate(chosen)}
        alias_ordered = sorted(ordered, key=lambda p: rank.get(p.name, len(rank)))
        if alias_spec.get("local"):
            targets.append(dict(LOCAL_TARGET))
        else:
            for provider in alias_ordered:
                spec = catalog[provider.type]
                model = provider_offers(spec, provider).get(alias_name)
                # Custom endpoints offer every alias their first model can serve only if listed.
                if not model or model not in plan_models(spec, provider):
                    continue
                kind = spec["cliproxy"]["kind"]
                upstream = upstream_model(provider, kind, model)
                if upstream in seen:  # same OAuth model from two accounts: CLIProxyAPI rotates them
                    continue
                seen.add(upstream)
                targets.append({"backend": "cliproxy", "model": upstream, "provider": provider.name,
                                "tier": provider.tier, "privacy_ok": provider.privacy_ok})
            if alias_spec.get("local_fallback"):
                targets.append(dict(LOCAL_TARGET))
        aliases[alias_name] = {"description": alias_spec.get("description", ""), "targets": targets}
        if chosen:
            aliases[alias_name]["order"] = chosen
        if alias_spec.get("escalate_to"):
            aliases[alias_name]["escalate_to"] = alias_spec["escalate_to"]
    return {
        "version": 1,
        "default_alias": aliases_spec.get("default_alias", "thoth-coordinator"),
        "aliases": aliases,
        "match": aliases_spec.get("match") or {},
    }


def gemini_cookie_header(stored: dict[str, Any]) -> str:
    """The Cookie header Gemini-FastAPI wants. Files saved before it took a
    whole header hold only the two __Secure-1PSID cookies, which Google
    refuses and which would make the service exit at every start; they are
    left out, and the credential check asks for a fresh import."""
    return str(stored.get("cookies") or "")


def _systemd_quote(value: str) -> str:
    # EnvironmentFile= keeps a double-quoted value whole, spaces and ';' included.
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def build_gemini_env(paths: Paths, providers: list[Provider], secrets: dict[str, str],
                     host: str = "127.0.0.1") -> tuple[str, bool]:
    """Gemini-FastAPI reads CONFIG_* env overrides; one client per gemini-web provider."""
    lines = [
        f"CONFIG_SERVER__HOST={host}",
        "CONFIG_SERVER__PORT=8000",
        f"CONFIG_SERVER__API_KEY={secrets.get('GEMINI_FASTAPI_KEY', '')}",
        f"GEMINI_COOKIE_PATH={paths.var / 'gemini-fastapi' / 'cache'}",
        # Its defaults are relative to the working directory, the read-only install dir.
        f"CONFIG_STORAGE__PATH={paths.var / 'gemini-fastapi' / 'lmdb'}",
        f"CONFIG_STORAGE__MEDIA_PATH={paths.var / 'gemini-fastapi' / 'media'}",
    ]
    index = 0
    for provider in providers:
        if provider.type != "gemini-web" or not provider.enabled:
            continue
        cookie_file = paths.credentials_dir / f"{provider.name}.cookies.json"
        if not cookie_file.exists():
            continue
        header = gemini_cookie_header(json.loads(cookie_file.read_text()))
        if not header:
            continue
        lines += [
            f"CONFIG_GEMINI__CLIENTS__{index}__ID={provider.name}",
            f"CONFIG_GEMINI__CLIENTS__{index}__COOKIES={_systemd_quote(header)}",
        ]
        index += 1
    return "\n".join(lines) + "\n", index > 0


# Hub cards. `component` keys match the installer's component names.
SERVICES = [
    {"name": "router", "component": "router", "title": "thoth-router + Hub", "port": 4000, "public": True,
     "purpose": "Front door for every client; routes aliases to Ollama or CLIProxyAPI.",
     "unit": "thoth-router", "login": "Router key per client (x-api-key or Bearer)",
     "credential_path": "/etc/thoth/router-keys", "config": "/etc/thoth/routes.yaml",
     "probe": "http://127.0.0.1:4000/v1/models", "docs": ""},
    {"name": "hub-agent", "component": "router", "title": "Hub agent", "public": False,
     "purpose": "Privileged half of this page: sign-in, service control, provider setup, root terminal.",
     "unit": "thoth-hub-agent", "login": "System password, OIDC or forward_auth header (thoth hub show)",
     "config": "/etc/thoth/hub.yaml", "docs": ""},
    {"name": "ollama", "component": "ollama", "title": "Ollama", "port": 11434, "public": False, "bind": "127.0.0.1",
     "purpose": "Local coordinator model, pinned in VRAM.", "unit": "thoth-ollama", "login": "none (local only)",
     "config": "/etc/systemd/system/thoth-ollama.service", "probe": "http://127.0.0.1:11434/api/version",
     "docs": "https://docs.ollama.com"},
    {"name": "cliproxyapi", "component": "cliproxyapi", "title": "CLIProxyAPI", "port": 8317, "public": False,
     "bind": "127.0.0.1", "purpose": "Single gateway to every cloud provider and subscription.",
     "unit": "thoth-cliproxyapi", "login": "Client key (router only); OAuth per provider",
     "credential_path": "/var/lib/thoth/cliproxyapi/auth", "config": "/etc/thoth/cliproxyapi/config.yaml",
     "probe": "http://127.0.0.1:8317/", "docs": "https://help.router-for.me",
     # Its management web panel; it signs in with CLIPROXY_MANAGEMENT_KEY (Keys / service details).
     "links": [{"label": "Management panel", "path": "/management.html",
                "note": "Asks for the management key (CLIPROXY_MANAGEMENT_KEY in this card's details). "
                        "Over HTTPS your Hub sign-in is enough."}]},
    {"name": "gemini-fastapi", "component": "gemini-fastapi", "title": "Gemini-FastAPI", "port": 8000,
     "public": False, "bind": "127.0.0.1", "purpose": "Gemini Web (Plus) on browser cookies, behind CLIProxyAPI.",
     "unit": "thoth-gemini-fastapi", "login": "Browser cookies: thoth provider add gemini-web",
     "credential_path": "/etc/thoth/credentials/<name>.cookies.json", "config": "/etc/thoth/env/gemini-fastapi.env",
     "probe": "http://127.0.0.1:8000/", "docs": "https://github.com/Nativu5/Gemini-FastAPI"},
    {"name": "searxng", "component": "searxng", "title": "SearXNG web search", "port": 8888, "public": False,
     "bind": "127.0.0.1", "purpose": "Private metasearch for Claude Code (searxng MCP server) and Open WebUI web search.",
     "unit": "thoth-searxng", "login": "none (no accounts; keep it on loopback or behind Caddy)",
     "config": "/etc/thoth/searxng/settings.yml", "probe": "http://127.0.0.1:8888/healthz",
     "docs": "https://docs.searxng.org"},
    {"name": "code-server", "component": "code-server", "title": "code-server", "port": 8080, "public": True,
     "purpose": "VS Code in the browser with the Claude Code extension.", "unit": "thoth-code-server",
     "login": "Hub sign-in over HTTPS; its own password on port 8080", "credential_path": "~dev/.config/code-server/config.yaml",
     "config": "~dev/.local/share/code-server/User/settings.json", "probe": "http://127.0.0.1:8080/healthz",
     "docs": "https://coder.com/docs/code-server"},
    {"name": "claude-code", "component": "claude-code", "title": "Claude Code CLI", "public": False,
     "purpose": "Coordinator-led sessions: claude (router) or claude-direct (native login).",
     "unit": "(none: run claude in a terminal)", "login": "Router key in settings.json; claude-direct uses /login",
     "config": "~dev/.claude/settings.json", "docs": "https://code.claude.com/docs"},
    {"name": "open-webui", "component": "open-webui", "title": "Open WebUI", "port": 3000, "public": True,
     "purpose": "Chat with sub-agents, timers and automations.", "unit": "thoth-open-webui",
     "login": "First visitor creates the admin account", "credential_path": "/var/lib/thoth/open-webui",
     "config": "/etc/thoth/env/open-webui.env", "probe": "http://127.0.0.1:3000/health",
     "docs": "https://docs.openwebui.com"},
    {"name": "cloudcli", "component": "cloudcli", "title": "CloudCLI", "port": 3001, "public": True,
     "purpose": "Resume Claude Code sessions from a phone.", "unit": "thoth-cloudcli",
     "login": "Hub sign-in over HTTPS; its own account on port 3001", "config": "/etc/thoth/env/cloudcli.env",
     "probe": "http://127.0.0.1:3001/", "docs": "https://github.com/siteboon/claudecodeui"},
    {"name": "mcpo", "component": "mcpo", "title": "MCP bridge (mcp-proxy)", "port": 8811, "public": False,
     "bind": "127.0.0.1", "purpose": "Gives Open WebUI the stdio MCP servers Claude Code has (thoth mcp sync).",
     "unit": "thoth-mcpo", "login": "API key (MCPO_API_KEY), used by Open WebUI",
     "config": "/etc/thoth/mcpo/config.json", "probe": "http://127.0.0.1:8811/status",
     "docs": "https://github.com/sparfenyuk/mcp-proxy"},
    {"name": "caddy", "component": "caddy", "title": "HTTPS front door (Caddy)", "port": 443, "public": True,
     "scheme": "https", "purpose": "One HTTPS address for every web UI; port 80 redirects here.",
     "unit": "thoth-caddy", "login": "Hub sign-in; Open WebUI has its own (OIDC if the Hub has it)",
     "credential_path": "/etc/thoth/caddy/tls.key", "config": "/etc/thoth/caddy/Caddyfile",
     "probe": "https://127.0.0.1/.thoth/health", "docs": "https://caddyserver.com/docs/",
     "links": [{"label": "Certificate", "hub": "caddy/cert", "file": "thoth-caddy.crt",
                "note": "Self-signed. Import it as a trusted certificate on each device "
                        "(or accept the browser warning once per site)."}]},
]

# Paths each card gets on the Caddy front door (https://<host><path>); a value
# that starts with ":" is a port of its own (CloudCLI has no base-path option).
CADDY_LINKS: dict[str, list[tuple[str, str]]] = {
    "router": [("Hub over HTTPS", "/hub/"), ("API over HTTPS", "/v1")],
    "code-server": [("Over HTTPS", "/code/")],
    "cliproxyapi": [("API over HTTPS", "/proxy/"), ("Management panel over HTTPS", "/proxyadmin")],
    "open-webui": [("Over HTTPS", "/")],
    "searxng": [("Over HTTPS", "/searxng/")],
    "cloudcli": [("Over HTTPS", ":3443/.thoth/login")],
}


def build_services(components: dict[str, Any], bind: str, dev_user: str, gemini_active: bool,
                   bridge_servers: int = 0) -> list[dict[str, Any]]:
    cards = []
    caddy_public = "caddy" in components and listen_address(components, "caddy", bind) != "127.0.0.1"
    for svc in SERVICES:
        if svc["component"] not in components:
            continue
        card = {k: (v.replace("~dev", f"~{dev_user}") if isinstance(v, str) else v) for k, v in svc.items()}
        if svc.get("port"):
            # Cards whose component has a port can be switched between loopback and all interfaces.
            default = svc.get("bind", bind)
            card["bind"] = listen_address(components, svc["name"], default)
            card["listen"] = (components.get(svc["name"]) or {}).get("listen", "default")
            card["listen_default"] = default
            card["public"] = card["bind"] != "127.0.0.1"
        else:
            card.setdefault("bind", bind)
        if svc["name"] == "code-server" and (components.get("code-server") or {}).get("tls") == "on":
            # code-server's own self-signed HTTPS (thoth code-server tls on); Caddy is the usual way.
            card["scheme"] = "https"
            card["probe"] = card["probe"].replace("http://", "https://")
            card["links"] = [{"label": "Certificate", "hub": "code-server/cert", "file": "thoth-code-server.crt",
                              "note": "Self-signed. Import it as a trusted certificate on each device "
                                      "(or accept the browser warning) so the Claude Code panel can load."}]
        if caddy_public and svc["name"] in CADDY_LINKS:
            # Added next to the direct port links. The Hub opens the first one that is not an API.
            card["links"] = list(card.get("links") or []) + [
                {"label": label, "https": path} for label, path in CADDY_LINKS[svc["name"]]]
        if svc["name"] == "mcpo" and not bridge_servers:
            card["probe"] = ""
            card["purpose"] += " Idle: no stdio MCP servers to bridge yet."
        if svc["name"] == "gemini-fastapi" and not gemini_active:
            card["probe"] = ""
            card["purpose"] += " Idle until a gemini-web provider is added."
        cards.append(card)
    return cards


def _give_group(path: Path, group: str) -> bool:
    """Lets a service user read a root-written file; True if the group had to be fixed."""
    try:
        gid = grp.getgrnam(group).gr_gid
        if path.stat().st_gid == gid:
            return False
        os.chown(path, -1, gid)
        return True
    except (KeyError, PermissionError, FileNotFoundError):
        return False


def _systemctl(*args: str) -> int:
    return subprocess.run(["systemctl", *args], check=False, capture_output=True).returncode


def render_all(paths: Paths, reload: bool = True) -> dict[str, bool]:
    """Writes every generated file. Returns which ones changed."""
    catalog = load_catalog(paths)
    providers = load_providers(paths)
    secrets = read_env_file(paths.secrets_file)
    thoth_env = read_env_file(paths.thoth_env)
    aliases_spec = load_aliases(paths)

    state_file = paths.etc / "state.json"
    components = (json.loads(state_file.read_text()).get("components") or {}) if state_file.exists() else {}

    cliproxy = build_cliproxy_config(paths, providers, catalog, secrets,
                                     host=listen_address(components, "cliproxyapi", "127.0.0.1"),
                                     behind_caddy="caddy" in components)
    routes = build_routes(providers, catalog, aliases_spec, load_routing_order(paths))
    gemini_env, gemini_active = build_gemini_env(paths, providers, secrets,
                                                 host=listen_address(components, "gemini-fastapi", "127.0.0.1"))

    changed = {
        "cliproxy": write_private(paths.cliproxy_config, "# Generated by thoth-admin render. Edit providers.yaml instead.\n"
                                  + yaml.safe_dump(cliproxy, sort_keys=False), 0o640, group="thoth-cliproxyapi"),
        "routes": write_private(paths.routes_file, "# Generated by thoth-admin render.\n"
                                + yaml.safe_dump(routes, sort_keys=False), 0o644),
        "gemini": write_private(paths.gemini_env, gemini_env, 0o600),
    }

    # A config an older thoth left root-only was never loaded by the gateway: fix it and restart.
    cliproxy_missed_config = _give_group(paths.cliproxy_config, "thoth-cliproxyapi")

    # Hub access settings start from their defaults, written out so they can be read and edited.
    hub_file = paths.etc / "hub.yaml"
    if not hub_file.exists():
        hubconfig.save(hub_file, hubconfig.load(hub_file))
    changed["open-webui-oidc"] = openwebui_oidc.write(paths)

    bind = thoth_env.get("THOTH_BIND", "0.0.0.0")
    try:
        bridge_servers = len(json.loads((paths.etc / "mcpo" / "config.json").read_text()).get("mcpServers") or {})
    except (OSError, ValueError):
        bridge_servers = 0
    services = build_services(components, bind, thoth_env.get("THOTH_DEV_USER", "coder"), gemini_active,
                              bridge_servers)
    write_private(paths.hub_dir / "services.json", json.dumps(services, indent=2), 0o644)
    ports = [{"name": s["title"], "port": s["port"]} for s in services if s.get("public") and s.get("port")]
    write_private(paths.hub_dir / "setup.json",
                  json.dumps({"keys_file": str(paths.router_keys_file), "ports": ports}, indent=2), 0o644)

    if reload:
        # The router reloads on SIGHUP.
        _systemctl("reload", "thoth-router")
        # CLIProxyAPI's watcher misses an atomic rename (it follows the old inode),
        # and an in-place write could be read half-done, so restart it instead.
        if changed["cliproxy"] or cliproxy_missed_config:
            # Several provider changes in a row would trip systemd's start limit
            # and leave the gateway down; clear the counter, then (re)start it.
            _systemctl("reset-failed", "thoth-cliproxyapi")
            if _systemctl("is-enabled", "--quiet", "thoth-cliproxyapi") == 0:
                _systemctl("restart", "thoth-cliproxyapi")
        if gemini_active:
            _systemctl("enable", "thoth-gemini-fastapi")
            if changed["gemini"]:
                # New cookies after a crash loop: clear the start limit first.
                _systemctl("reset-failed", "thoth-gemini-fastapi")
                _systemctl("restart", "thoth-gemini-fastapi")
        else:
            _systemctl("disable", "--now", "thoth-gemini-fastapi")
    return changed
