"""thoth-hub-agent: the Hub's privileged half.

Runs as root and listens only on a Unix socket that the router's group can
reach (/run/thoth-hub/agent.sock). The router stays unprivileged and forwards
Hub requests here; every request is checked against a Hub session or a trusted
forward_auth header before anything privileged happens.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shlex
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .. import hubconfig
from ..admin import openwebui_oidc, toolaccess
from ..admin.paths import Paths, read_env_file, set_env_value
from ..admin.store import load_catalog, load_providers
from . import chat, debug, handoff, mcp, oidc, pty, services, sessions as claude_sessions, subagents, thoth_mcp
from .auth import LoginLimiter, Sessions, check_password

log = logging.getLogger("thoth.hub")

SESSION_HEADER = "x-thoth-session"
PEER_HEADER = "x-thoth-peer"
MCP_CLIENT_HEADER = "x-thoth-mcp-client"
MAX_RUNNING_JOBS = 3
OIDC_SECRET = "HUB_OIDC_CLIENT_SECRET"  # its name in secrets.env
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def _thoth_cli() -> str:
    return os.environ.get("THOTH_CLI", "/usr/local/bin/thoth")


def _job_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL", "THOTH_ETC", "THOTH_VAR", "THOTH_HOME")}
    env.setdefault("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    env.update({"TERM": "dumb", "NO_COLOR": "1", "PYTHONUNBUFFERED": "1", "HOME": "/root", "COLUMNS": "120"})
    return env


def subprocess_run(argv: list[str]):
    import subprocess
    return subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False, env=_job_env())


OLLAMA_TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:-]{0,127}$")


def ollama_model_info(paths: Paths) -> dict[str, Any]:
    """Mirrors ollama_base_model in components/ollama.sh: a choice in state wins over versions.lock."""
    state_file = paths.etc / "state.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    ollama = (state.get("components") or {}).get("ollama") or {}
    pinned = read_env_file(paths.home / "versions.lock").get("OLLAMA_COORDINATOR_BASE", "")
    suggestions = []
    tsv = paths.home / "templates" / "ollama" / "suggestions.tsv"
    if tsv.exists():
        for line in tsv.read_text().splitlines():
            if line.strip() and not line.startswith("#"):
                tag, size, note = (line.split("\t") + ["", ""])[:3]
                suggestions.append({"tag": tag, "size": size, "note": note})
    try:
        fits = json.loads((paths.etc / "ollama" / "fits.json").read_text())
    except (OSError, ValueError):
        fits = {}
    return {"model": ollama.get("base_model") or pinned, "default": pinned,
            "context": ollama.get("context", ""), "suggestions": suggestions,
            # Largest context found per model by `thoth ollama fit` (kept when switching models).
            "fits": fits if isinstance(fits, dict) else {}}


def create_app(paths: Paths | None = None, password_check=check_password) -> FastAPI:
    paths = paths or Paths.from_env()
    hub_file = paths.etc / "hub.yaml"
    sessions = Sessions(paths.hub_dir / "sessions.json")
    limiter = LoginLimiter()
    oidc_login = oidc.OidcLogin()
    jobs: dict[str, pty.Job] = {}
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Claude Code transcripts: gzip after 7 days, delete after 31 (hourly).
        async def tidy_hourly():
            while True:
                try:
                    counts = await run_in_threadpool(claude_sessions.housekeeping, paths)
                    if any(counts.values()):
                        log.info("session transcripts: %s", counts)
                except Exception:
                    log.exception("session transcript housekeeping failed")
                await asyncio.sleep(3600)
        task = asyncio.create_task(tidy_hourly())
        yield
        task.cancel()

    app = FastAPI(title="thoth-hub-agent", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    def config() -> dict[str, Any]:
        return hubconfig.load(hub_file)

    def identify(headers, peer: str) -> tuple[str, str]:
        session = sessions.get(headers.get(SESSION_HEADER, ""))
        if session:
            return session.user, session.method
        user = hubconfig.forward_auth_user(config(), peer, headers)
        if user:
            return user, "forward_auth"
        raise HTTPException(status_code=401, detail="sign in to the Hub first")

    def whoami(request: Request) -> str:
        return identify(request.headers, request.headers.get(PEER_HEADER, ""))[0]

    def audit(user: str, request: Request, what: str) -> None:
        log.warning("hub: %s from %s %s", user, request.headers.get(PEER_HEADER, "?"), what)

    # ---------- sessions ----------

    @app.post("/session/login")
    async def login(request: Request):
        body = await request.json()
        peer = request.headers.get(PEER_HEADER, "")
        user, password = str(body.get("username", "")).strip(), str(body.get("password", ""))
        if limiter.locked(peer):
            raise HTTPException(status_code=429, detail="too many failed sign-ins; wait 10 minutes")
        allowed = user in hubconfig.password_users(config())
        ok = allowed and await run_in_threadpool(password_check, user, password)
        if not ok:
            limiter.fail(peer)
            log.warning("hub: failed sign-in for %r from %s", user, peer)
            raise HTTPException(status_code=401, detail="wrong user name or password")
        limiter.clear(peer)
        log.warning("hub: %s signed in from %s", user, peer)
        return new_session(user, "password")

    def new_session(user: str, method: str) -> dict[str, Any]:
        hours = float(config().get("session_hours", 12))
        return {"token": sessions.create(user, method, hours), "user": user, "max_age": int(hours * 3600)}

    def oidc_settings() -> dict[str, Any]:
        settings = config()["oidc"]
        if not settings.get("enabled") or hubconfig.oidc_problem(settings):
            raise HTTPException(status_code=404, detail="OIDC sign-in is off")
        return settings

    @app.get("/session/options")
    async def sign_in_options():
        """What the sign-in page offers. Open to everyone, so nothing private in it."""
        settings = config()
        provider = settings["oidc"]
        usable = hubconfig.oidc_active(settings)
        return {"password": bool(hubconfig.password_users(settings)),
                "scheme": settings["appearance"]["scheme"],
                "oidc": {"name": provider["name"], "url": hubconfig.oidc_login_url(provider)} if usable else None}

    @app.post("/session/oidc/start")
    async def oidc_start(request: Request):
        settings = oidc_settings()
        next_page = str((await request.json()).get("next") or "")
        try:
            return {**await oidc_login.start(settings, next_page), "secure": settings["public_url"].startswith("https://")}
        except oidc.OidcError as exc:
            log.warning("hub: OIDC sign-in could not start: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/session/oidc/finish")
    async def oidc_finish(request: Request):
        settings = oidc_settings()
        answer = {str(k): str(v) for k, v in (await request.json()).items()}
        peer = request.headers.get(PEER_HEADER, "")
        client_secret = read_env_file(paths.secrets_file).get(OIDC_SECRET, "")
        try:
            user, next_page = await oidc_login.finish(settings, client_secret, answer)
        except oidc.OidcError as exc:
            log.warning("hub: failed OIDC sign-in from %s: %s", peer, exc)
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        log.warning("hub: %s signed in from %s through OIDC", user, peer)
        return {**new_session(user, "oidc"), "next": next_page}

    @app.post("/session/logout")
    async def logout(request: Request):
        sessions.drop(request.headers.get(SESSION_HEADER, ""))
        return {"ok": True}

    @app.get("/session")
    async def session_info(request: Request):
        user, method = identify(request.headers, request.headers.get(PEER_HEADER, ""))
        settings = config()
        return {"user": user, "method": method, "terminal": bool(settings["terminal"].get("enabled")),
                "appearance": settings["appearance"]}

    @app.post("/appearance")
    async def appearance_save(request: Request):
        user = whoami(request)
        body = await request.json()
        look = {field: str(body.get(field) or "") for field in ("theme", "language", "scheme")}
        # The names end up in the Hub's page. Which themes exist is known only to the web app.
        if not all(re.fullmatch(r"[A-Za-z0-9-]{0,32}", value) for value in look.values()):
            raise HTTPException(status_code=400, detail="theme and language are short names")
        if look["scheme"] not in ("", "light", "dark"):
            raise HTTPException(status_code=400, detail="scheme must be light or dark")
        settings = config()
        settings["appearance"] = look
        hubconfig.save(hub_file, settings)
        audit(user, request, f"set the Hub's theme to {look['theme'] or 'the default'}")
        return {"ok": True}

    @app.get("/handoff/cloudcli")
    async def cloudcli_handoff(request: Request):
        user = whoami(request)
        try:
            token = await run_in_threadpool(handoff.cloudcli_token, paths)
        except handoff.HandoffError as exc:
            log.warning("hub: no CloudCLI sign-in for %s: %s", user, exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        audit(user, request, "was signed in to CloudCLI")
        return {"token": token}

    # ---------- OIDC settings ----------

    def oidc_view() -> dict[str, Any]:
        settings = config()["oidc"]
        installed = openwebui_oidc.installed(paths)
        return {**settings, "has_secret": bool(read_env_file(paths.secrets_file).get(OIDC_SECRET)),
                "openwebui_installed": installed,
                "openwebui_accounts": openwebui_oidc.account_emails(paths) if installed else []}

    @app.get("/oidc")
    async def oidc_show(request: Request):
        _, method = identify(request.headers, request.headers.get(PEER_HEADER, ""))
        return {**oidc_view(), "signed_in_with": method}

    @app.post("/oidc")
    async def oidc_save(request: Request):
        user, method = identify(request.headers, request.headers.get(PEER_HEADER, ""))
        body = await request.json()
        settings = config()
        provider = settings["oidc"]
        for field in ("name", "issuer", "client_id", "public_url", "scopes", "user_claim", "groups_claim", "ca_file",
                      "openwebui_url"):
            if field in body:
                # An emptied field goes back to its default.
                provider[field] = str(body[field] or "").strip() or hubconfig.DEFAULTS["oidc"][field]
        for field in ("allowed_users", "allowed_groups"):
            if field in body:
                provider[field] = [str(v).strip() for v in body[field] or [] if str(v).strip()]
        had_password = provider["password_login"]
        for field in ("enabled", "password_login", "openwebui"):
            if field in body:
                provider[field] = bool(body[field])
        if had_password and not provider["password_login"] and method != "oidc":
            # Proof that the provider works, from someone who just came in through it.
            raise HTTPException(status_code=400, detail="to turn the password off, first sign in to the Hub with OIDC")
        client_secret = str(body.get("client_secret") or "").strip()
        if any(c in client_secret for c in "\r\n"):
            raise HTTPException(status_code=400, detail="the client secret must be one line")
        if provider["enabled"]:
            problem = hubconfig.oidc_problem(provider)
            if problem:
                raise HTTPException(status_code=400, detail=problem)
            try:
                await oidc.fetch_metadata(provider)  # a typo shows here, not at the next sign-in
            except oidc.OidcError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        if client_secret or body.get("clear_secret"):
            set_env_value(paths.secrets_file, OIDC_SECRET, client_secret)
        hubconfig.save(hub_file, settings)
        audit(user, request, f"saved the OIDC settings ({'on' if provider['enabled'] else 'off'})")
        restarted = await run_in_threadpool(openwebui_oidc.apply, paths)
        return {**oidc_view(), "openwebui_restarted": restarted}

    # ---------- services ----------

    def service_call(fn, *args):
        try:
            return fn(paths, *args)
        except services.ServiceError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc

    @app.get("/services/{name}")
    async def service_details(name: str, request: Request, reveal: bool = False):
        user = whoami(request)
        if reveal:
            audit(user, request, f"revealed the secrets of {name}")
        return await run_in_threadpool(service_call, services.details, name, reveal)

    @app.post("/services/{name}/{action}")
    async def service_action(name: str, action: str, request: Request):
        user = whoami(request)
        unit = await run_in_threadpool(service_call, services.run_action, name, action)
        audit(user, request, f"ran {action} on {unit}")
        return {"ok": True, "unit": unit, "action": action}

    @app.get("/services/{name}/logs")
    async def service_logs(name: str, request: Request):
        whoami(request)
        unit = services.managed_unit(service_call(services.card_for, name))
        if not unit:
            raise HTTPException(status_code=400, detail=f"{name} has no service log")
        process = await asyncio.create_subprocess_exec(
            *services.log_command(unit), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)

        async def stream():
            # Server-sent events, one journal line each, until the browser goes away.
            try:
                while True:
                    line = await process.stdout.readline()
                    if not line:
                        break
                    yield f"data: {line.decode('utf-8', 'replace').rstrip()}\n\n"
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"cache-control": "no-store", "x-accel-buffering": "no"})

    # ---------- providers, through the thoth CLI on a PTY ----------

    @app.get("/catalog")
    async def catalog(request: Request):
        whoami(request)
        types = []
        for type_name, spec in load_catalog(paths).items():
            types.append({
                "type": type_name, "label": spec.get("label", type_name), "auth": spec.get("auth"),
                "plans": list((spec.get("plans") or {}).keys()), "default_plan": spec.get("default_plan"),
                "default_tier": spec.get("default_tier", 3), "privacy_ok": bool(spec.get("privacy_ok")),
                "needs_base_url": not (spec.get("cliproxy") or {}).get("base_url") and
                                  (spec.get("cliproxy") or {}).get("kind") == "openai-compat",
            })
        return {"types": types, "providers": [p.name for p in load_providers(paths)]}

    # What the Hub may run on several rows at once: commands that ask nothing.
    bulk_actions = ("enable", "disable", "test", "remove", "provider-set", "alias-set", "alias-remove", "routing-order")

    def bulk_argv(body: dict[str, Any]) -> tuple[str, list[str]]:
        """One job that runs the commands of several rows in turn, going on past a failure."""
        items = body.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= 100:
            raise HTTPException(status_code=400, detail="bulk needs 1 to 100 items")
        script = ["failed=0"]
        for item in items:
            if not isinstance(item, dict) or item.get("action") not in bulk_actions:
                raise HTTPException(status_code=400, detail="that action can't run on several rows")
            title, argv = provider_argv(item)  # every item is checked before anything runs
            script += [f"echo {shlex.quote('== ' + title)}", f"{shlex.join(argv)} || failed=$((failed + 1))", "echo"]
        script += [f'echo "{len(items)} changes, $failed failed"', '[ "$failed" -eq 0 ]']
        if len(items) == 1:
            return provider_argv(items[0])
        return f"{len(items)} changes", ["/bin/sh", "-c", "\n".join(script)]

    def provider_settings_argv(name: str, body: dict[str, Any]) -> list[str]:
        """`thoth provider set` with only the settings that were given."""
        argv = [_thoth_cli(), "provider", "set", name]
        limits = {"tier": (int, 1, 3), "weight": (int, -1000, 1000), "price_in": (float, 0, 10_000),
                  "price_out": (float, 0, 10_000), "prepaid": (float, 0, 1_000_000)}
        for field, (kind, low, high) in limits.items():
            if body.get(field) in (None, ""):
                continue
            try:
                value = kind(body[field])
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"{field} must be a number") from None
            if not low <= value <= high:
                raise HTTPException(status_code=400, detail=f"{field} must be between {low} and {high}")
            argv.append(f"--{field.replace('_', '-')}={value}")
        if body.get("plan"):
            provider = next(p for p in load_providers(paths) if p.name == name)
            if body["plan"] not in (load_catalog(paths)[provider.type].get("plans") or {}):
                raise HTTPException(status_code=400, detail="unknown plan")
            argv += ["--plan", body["plan"]]
        if body.get("privacy_ok") is not None:
            argv.append("--privacy-ok" if body["privacy_ok"] else "--no-privacy-ok")
        if len(argv) == 4:
            raise HTTPException(status_code=400, detail="nothing to change")
        return argv

    def provider_argv(body: dict[str, Any]) -> tuple[str, list[str]]:
        action = body.get("action")
        if action == "bulk":
            return bulk_argv(body)
        if action == "add":
            spec = load_catalog(paths).get(str(body.get("type", "")))
            if not spec:
                raise HTTPException(status_code=400, detail="unknown provider type")
            name = str(body.get("name") or spec["type"]).strip()
            if not NAME_RE.match(name):
                raise HTTPException(status_code=400, detail="name: lowercase letters, digits and dashes")
            argv = [_thoth_cli(), "provider", "add", spec["type"], "--name", name]
            plan = str(body.get("plan") or "")
            if plan:
                if plan not in (spec.get("plans") or {}):
                    raise HTTPException(status_code=400, detail="unknown plan")
                argv += ["--plan", plan]
            if body.get("tier"):
                tier = int(body["tier"])
                if tier not in (1, 2, 3):
                    raise HTTPException(status_code=400, detail="tier must be 1, 2 or 3")
                argv += ["--tier", str(tier)]
            base_url = str(body.get("base_url") or "").strip()
            if base_url:
                if urlsplit(base_url).scheme not in ("http", "https"):
                    raise HTTPException(status_code=400, detail="base URL must start with http:// or https://")
                argv += ["--base-url", base_url]
            if body.get("privacy_ok") is not None:
                argv.append("--privacy-ok" if body["privacy_ok"] else "--no-privacy-ok")
            return f"Add {name} ({spec['type']})", argv

        if action == "mcp-preset":
            name = str(body.get("name", "")).strip()
            values = body.get("values") or {}
            argv = mcp_call(mcp.preset_job, str(body.get("preset", "")), name,
                            {str(k): str(v) for k, v in values.items()})
            return f"Add MCP server {name}", argv

        if action == "mcp-add":
            name = str(body.get("name", "")).strip()
            return f"Add MCP server {name}", mcp_call(mcp.custom_job, body)

        if action == "mcp-login":
            name = str(body.get("name", "")).strip()
            return f"Sign in to MCP server {name}", mcp_call(mcp.login_job, name)

        if action == "expose":
            service, mode = str(body.get("service", "")), str(body.get("mode", ""))
            card = services.load_cards(paths).get(service)
            if not card or not card.get("port") or mode not in ("all", "local", "default"):
                raise HTTPException(status_code=400, detail="expose needs a service with a port and all|local|default")
            return f"Listen: {service} -> {mode}", [_thoth_cli(), "expose", service, mode]

        if action in ("routing-order", "routing-reset"):
            from ..admin.cli import routing_view
            alias = str(body.get("alias", ""))
            if alias not in {row["alias"] for row in routing_view(paths)}:
                raise HTTPException(status_code=404, detail=f"no alias named {alias}")
            if action == "routing-reset":
                return f"Failover order for {alias}: back to tier and weight", [_thoth_cli(), "routing", "reset", alias]
            names = [str(n) for n in body.get("providers") or []]
            known = {p.name for p in load_providers(paths)}
            if not names or any(n not in known for n in names):
                raise HTTPException(status_code=400, detail="providers must be existing provider names")
            return f"Failover order for {alias}", [_thoth_cli(), "routing", "order", alias, ",".join(names)]

        if action in ("alias-set", "alias-remove"):
            from ..admin.cli import NAME_PATTERN
            alias = str(body.get("alias", ""))
            if not NAME_PATTERN.match(alias):
                raise HTTPException(status_code=400, detail="alias names use lowercase letters, digits, dots and dashes")
            if action == "alias-remove":
                return f"Remove alias {alias}", [_thoth_cli(), "alias", "remove", alias]
            # Only what was given changes, so a bulk edit leaves the rest alone.
            argv = [_thoth_cli(), "alias", "set", alias]
            if "description" in body:
                # --opt=value: a value that starts with "-" stays a value.
                argv.append("--description=" + str(body["description"]).replace("\n", " ")[:200])
            for field in ("local", "local_fallback"):
                if field in body:
                    argv.append(("--" if body[field] else "--no-") + field.replace("_", "-"))
            if "escalate_to" in body:
                argv.append("--escalate-to=" + str(body["escalate_to"] or ""))
            if "targets" in body:
                pairs = []
                for target in body["targets"] or []:
                    provider, model = str(target.get("provider", "")), str(target.get("model", ""))
                    if not NAME_RE.match(provider) or not model or "," in model or "=" in model:
                        raise HTTPException(status_code=400, detail="each target needs a provider and one of its models")
                    pairs.append(f"{provider}={model}")
                argv.append("--targets=" + ",".join(pairs))
            return f"Alias {alias}", argv

        if action == "models-refresh":
            names = [str(n) for n in body.get("names") or []]
            if any(n not in {p.name for p in load_providers(paths)} for n in names):
                raise HTTPException(status_code=404, detail="unknown provider")
            return f"Refresh models from {', '.join(names) or 'every provider'}", [_thoth_cli(), "provider", "refresh", *names]

        if action == "update-check":
            return "Check for thoth updates", [_thoth_cli(), "update", "--check"]

        if action == "ollama-fit":
            return "Find the largest coordinator context", [_thoth_cli(), "ollama", "fit"]

        if action == "ollama-model":
            tag = str(body.get("model", "")).strip()
            if not OLLAMA_TAG_RE.match(tag):
                raise HTTPException(status_code=400, detail="not an Ollama model tag")
            return f"Coordinator model -> {tag}", [_thoth_cli(), "ollama", "model", tag]

        name = str(body.get("name", ""))
        if name not in {p.name for p in load_providers(paths)}:
            raise HTTPException(status_code=404, detail=f"no provider named {name}")
        if action == "provider-set":
            return f"Settings of {name}", provider_settings_argv(name, body)
        commands = {
            "reauth": ["provider", "reauth", name],
            "test": ["provider", "test", name],
            "models": ["provider", "models", name, "--choose", *_picked_models(body)],
            "remove": ["provider", "remove", name, "--force"],
            "enable": ["provider", "enable", name],
            "disable": ["provider", "disable", name],
            # gemini-web: Google sign-in in the saved browser profile (shown in the Hub's browser view)
            "browser-login": ["provider", "browser-login", name],
            "cookie-refresh": ["provider", "cookie-refresh", name, "--force"],
        }
        if action not in commands:
            raise HTTPException(status_code=400, detail="unknown provider action")
        return f"{action.capitalize()} {name}", [_thoth_cli(), *commands[action]]

    def _picked_models(body: dict[str, Any]) -> list[str]:
        picked = [str(m) for m in body.get("models") or []]
        if not picked:
            return []
        if any(not re.match(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}$", m) for m in picked):
            raise HTTPException(status_code=400, detail="bad model name")
        return ["--pick", ",".join(picked)]

    # ---------- the thoth MCP server ----------

    @app.post("/thoth-mcp")
    async def thoth_mcp_endpoint(request: Request):
        # Only the router's /mcp route sets this header (after checking the
        # router key); the Hub proxy drops it from browser requests.
        client = request.headers.get(MCP_CLIENT_HEADER, "")
        if not client:
            raise HTTPException(status_code=401, detail="call the thoth MCP server through the router's /mcp")
        try:
            message = await request.json()
        except ValueError:
            return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
        log_write = lambda text: log.warning("%s", text)  # noqa: E731
        if isinstance(message, list):
            replies = [r for m in message
                       if (r := await run_in_threadpool(thoth_mcp.handle, paths, client, m, log_write))]
            return JSONResponse(replies) if replies else Response(status_code=202)
        reply = await run_in_threadpool(thoth_mcp.handle, paths, client, message, log_write)
        return JSONResponse(reply) if reply else Response(status_code=202)

    @app.get("/thoth-mcp/access")
    async def thoth_mcp_access(request: Request):
        whoami(request)
        return {**thoth_mcp.describe(paths), "clients": thoth_mcp.client_names(paths),
                "registration": await run_in_threadpool(thoth_mcp.registration, paths)}

    @app.post("/thoth-mcp/register")
    async def thoth_mcp_register(request: Request):
        user = whoami(request)
        try:
            result = await run_in_threadpool(thoth_mcp.register, paths)
        except (thoth_mcp.ToolError, mcp.McpError) as exc:
            raise HTTPException(status_code=400, detail=str(getattr(exc, "message", exc))) from exc
        audit(user, request, "registered the thoth MCP server for Claude Code")
        return result

    @app.post("/thoth-mcp/access")
    async def thoth_mcp_save_access(request: Request):
        user = whoami(request)
        try:
            saved = thoth_mcp.save_access(paths, await request.json())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        audit(user, request, "changed Thoth MCP access")
        return {"access": saved}

    @app.get("/{service}/cert")
    async def service_cert(service: str, request: Request):
        """A self-signed certificate (public), to import as trusted on a device:
        caddy (the HTTPS front door) or code-server (its own HTTPS, if on)."""
        whoami(request)
        if service not in ("caddy", "code-server"):
            raise HTTPException(status_code=404, detail="no such certificate")
        cert = paths.etc / service / "tls.crt"
        if not cert.exists():
            raise HTTPException(status_code=404, detail=f"{service} has no certificate (HTTPS off or not installed)")
        return Response(cert.read_bytes(), media_type="application/x-x509-ca-cert",
                        headers={"content-disposition": f'attachment; filename="thoth-{service}.crt"'})

    @app.get("/usage/history")
    async def usage_history(request: Request):
        whoami(request)
        from ..admin import usage
        group = request.query_params.get("group", "provider")
        range_name = request.query_params.get("range", "7d")
        if group not in usage.HISTORY_GROUPS or range_name not in usage.HISTORY_RANGES:
            raise HTTPException(status_code=400, detail="group: provider|model|alias|subagent; range: 24h|7d|30d")
        by_alias: dict[str, list[str]] = {}
        if group == "subagent":
            try:
                for agent in subagents.list_agents(paths):
                    if not agent.get("removed") and agent.get("model"):
                        by_alias.setdefault(agent["model"], []).append(agent["name"])
            except (OSError, KeyError):
                pass
        return await run_in_threadpool(usage.history, paths.ledger_file, group, range_name, by_alias)

    @app.get("/routing")
    async def routing(request: Request):
        whoami(request)
        from ..admin.cli import alias_view, routing_view
        catalog = load_catalog(paths)
        providers = [{"name": p.name, "type": p.type, "tier": p.tier, "weight": p.weight, "enabled": p.enabled,
                      "plan": p.plan, "plans": list((catalog.get(p.type, {}).get("plans") or {}).keys()),
                      "privacy_ok": p.privacy_ok, "price_in": p.price_in, "price_out": p.price_out,
                      "prepaid": p.prepaid}
                     for p in load_providers(paths)]
        return {"aliases": await run_in_threadpool(routing_view, paths), "providers": providers,
                "editor": await run_in_threadpool(alias_view, paths)}

    @app.get("/ollama/model")
    async def ollama_model(request: Request):
        """The coordinator's base model, its proven context fit and the suggestions."""
        whoami(request)
        return ollama_model_info(paths)

    @app.get("/providers/{name}/models")
    async def detect_models(name: str, request: Request):
        """What the provider serves now, with the current and suggested picks, for the Hub's checkboxes."""
        whoami(request)
        from ..admin import discover as discovery
        from ..admin.store import plan_models
        providers = {p.name: p for p in load_providers(paths)}
        if name not in providers:
            raise HTTPException(status_code=404, detail=f"no provider named {name}")
        provider = providers[name]
        spec = load_catalog(paths)[provider.type]
        try:
            found = await run_in_threadpool(discovery.detect, paths, provider, spec, read_env_file(paths.secrets_file))
        except discovery.DiscoveryError as exc:
            raise HTTPException(status_code=502, detail=f"could not detect models: {exc}") from exc
        current = [m for m in plan_models(spec, provider) if m not in found.access.blocked]
        return {"available": found.available, "current": current, "suggested": found.suggested,
                "blocked": found.access.blocked, "extra": found.access.extra,
                "plan": found.access.plan or provider.plan, "plan_detected": bool(found.access.plan)}

    @app.post("/jobs")
    async def start_job(request: Request):
        user = whoami(request)
        title, argv = provider_argv(await request.json())
        if sum(1 for j in jobs.values() if j.running) >= MAX_RUNNING_JOBS:
            raise HTTPException(status_code=429, detail="too many commands running; finish or cancel one first")
        job = await run_in_threadpool(pty.Job, title, argv, user, _job_env())
        jobs[job.id] = job
        audit(user, request, f"started: {' '.join(argv[1:])}")
        return job.snapshot()

    def job_for(job_id: str) -> pty.Job:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="no such command")
        return job

    @app.get("/jobs/{job_id}")
    async def job_output(job_id: str, request: Request, since: int = 0):
        whoami(request)
        return job_for(job_id).snapshot(since)

    @app.post("/jobs/{job_id}/input")
    async def job_input(job_id: str, request: Request):
        whoami(request)
        try:
            job_for(job_id).send(str((await request.json()).get("text", "")))
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"ok": True}

    @app.post("/jobs/{job_id}/cancel")
    async def job_cancel(job_id: str, request: Request):
        whoami(request)
        await run_in_threadpool(job_for(job_id).cancel)
        return {"ok": True}

    # ---------- router keys ("Connect a client") ----------

    builtin_clients = ("claude-code", "open-webui", "cloudcli", "admin")

    def read_keys() -> list[tuple[str, str]]:
        if not paths.router_keys_file.exists():
            return []
        return [tuple(line.split(None, 1)) for line in paths.router_keys_file.read_text().splitlines()
                if len(line.split()) == 2]

    @app.get("/keys")
    async def list_keys(request: Request, reveal: bool = False):
        user = whoami(request)
        if reveal:
            audit(user, request, "revealed the router keys")
        return {"keys": [{"client": c, "key": k if reveal else services.MASK, "builtin": c in builtin_clients}
                         for c, k in read_keys()]}

    @app.post("/keys")
    async def add_key(request: Request):
        user = whoami(request)
        client = str((await request.json()).get("client", "")).strip()
        if not NAME_RE.match(client):
            raise HTTPException(status_code=400, detail="client name: lowercase letters, digits and dashes")
        result = await run_in_threadpool(subprocess_run, [_thoth_cli(), "key", "add", client])
        if result.returncode != 0:
            raise HTTPException(status_code=400, detail=(result.stderr or result.stdout).strip())
        audit(user, request, f"added router key {client}")
        key = dict(read_keys()).get(client, "")
        return {"client": client, "key": key}

    @app.post("/keys/{client}/remove")
    async def remove_key(client: str, request: Request):
        user = whoami(request)
        if client in builtin_clients:
            raise HTTPException(status_code=400, detail=f"{client} is a built-in client; thoth install would recreate it")
        if client not in dict(read_keys()):
            raise HTTPException(status_code=404, detail=f"no key for {client}")
        result = await run_in_threadpool(subprocess_run, [_thoth_cli(), "key", "remove", client])
        if result.returncode != 0:
            raise HTTPException(status_code=500, detail=(result.stderr or result.stdout).strip())
        audit(user, request, f"removed router key {client}")
        return {"ok": True}

    # ---------- MCP servers ----------

    def mcp_call(fn, *args):
        try:
            return fn(paths, *args)
        except mcp.McpError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc

    @app.get("/performance")
    async def request_performance(request: Request):
        """Speed per model, where local calls spend their time, and likely causes of slowness."""
        whoami(request)
        from ..admin import performance
        range_name = request.query_params.get("range", "24h")
        if range_name not in performance.RANGES:
            raise HTTPException(status_code=400, detail="range: 1h|24h|7d")
        return await run_in_threadpool(performance.report, paths, range_name)

    @app.get("/performance/speeds")
    async def request_speeds(request: Request):
        """Tokens per second by request id, for the Hub's list of requests."""
        whoami(request)
        from ..admin import performance
        try:
            since = float(request.query_params.get("since", ""))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="since is a Unix time") from exc
        return {"speeds": await run_in_threadpool(performance.request_speeds, paths, since)}

    @app.get("/performance/requests/{request_id}")
    async def request_timing(request_id: int, request: Request):
        """Ollama's own timing of one router request ({"call": null} when there is none)."""
        whoami(request)
        from ..admin import performance
        return {"call": await run_in_threadpool(performance.request_detail, paths, request_id)}

    @app.get("/usage")
    async def provider_usage(request: Request):
        whoami(request)
        from ..admin import usage
        return {"providers": await run_in_threadpool(usage.collect, paths)}

    @app.get("/mcp")
    async def mcp_list(request: Request, check: bool = False):
        whoami(request)
        return await run_in_threadpool(mcp_call, mcp.servers, check)

    @app.post("/mcp/{name}/{action}")
    async def mcp_action(name: str, action: str, request: Request):
        user = whoami(request)
        if action == "config":
            await run_in_threadpool(mcp_call, mcp.update_config, name, await request.json())
        elif action == "disable":
            await run_in_threadpool(mcp_call, mcp.disable, name)
        elif action == "enable":
            await run_in_threadpool(mcp_call, mcp.enable, name)
        elif action == "remove":
            if not await run_in_threadpool(mcp.remove_disabled, paths, name):
                result = await run_in_threadpool(
                    mcp.run_claude, mcp.dev_user(paths), ["mcp", "remove", name, "--scope", "user"], 60)
                if result.returncode != 0:
                    raise HTTPException(status_code=400, detail=(result.stderr or result.stdout).strip())
        else:
            raise HTTPException(status_code=400, detail="action must be config, enable, disable or remove")
        audit(user, request, f"MCP {action} {name}")
        return {"ok": True}

    @app.get("/mcp/catalog")
    async def mcp_catalog(request: Request):
        whoami(request)
        presets = await run_in_threadpool(mcp.load_presets, paths)
        shown = ("preset", "label", "category", "vendor", "popularity", "description", "purpose", "risk_level",
                 "risks", "access", "safe_defaults", "setup", "docs", "confirm", "auth", "fields", "install", "requires")
        return {"presets": [{k: spec.get(k) for k in shown} for spec in presets.values()]}

    @app.get("/mcp/{name}/config")
    async def mcp_get_config(name: str, request: Request):
        whoami(request)
        config, enabled = await run_in_threadpool(mcp_call, mcp.current_config, name)
        return {"name": name, "enabled": enabled, "config": mcp._masked(config)}

    @app.get("/mcp/{name}/logs")
    async def mcp_logs(name: str, request: Request):
        whoami(request)
        recent = await run_in_threadpool(mcp_call, mcp.recent_lines, name, 100)
        sizes = await run_in_threadpool(mcp_call, mcp.log_sizes, name)

        async def stream():
            for line in recent or ["(no log yet: logs appear once a Claude Code session starts this server)"]:
                yield f"data: {line}\n\n"
            while not await request.is_disconnected():
                await asyncio.sleep(1)
                for line in await run_in_threadpool(mcp.new_lines, paths, name, sizes):
                    yield f"data: {line}\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"cache-control": "no-store", "x-accel-buffering": "no"})

    # ---------- chat with a provider ----------

    @app.get("/chat/models")
    async def chat_models(request: Request):
        whoami(request)
        try:
            return {"models": chat.models_for(paths, request.query_params.get("provider", ""))}
        except chat.ChatError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/chat/stream")
    async def chat_stream(request: Request):
        user = whoami(request)
        body = await request.json()
        provider = str(body.get("provider", ""))
        try:
            upstream = chat.upstream_for(paths, provider, str(body.get("model", "")))
            messages = chat.clean_messages(body.get("messages"))
        except chat.ChatError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        audit(user, request, f"chatted with {provider} ({upstream})")
        return StreamingResponse(chat.stream(paths, upstream, messages), media_type="text/event-stream",
                                 headers={"cache-control": "no-store", "x-accel-buffering": "no"})

    # ---------- Claude Code sub-agents ----------

    def agent_call(fn, *args):
        try:
            return fn(*args)
        except subagents.AgentError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc

    @app.get("/agents")
    async def agents_list(request: Request):
        whoami(request)
        return {"agents": await run_in_threadpool(agent_call, subagents.list_agents, paths),
                "models": await run_in_threadpool(subagents.model_choices, paths)}

    @app.post("/agents/create")
    async def agents_create(request: Request):
        user = whoami(request)
        body = await request.json()
        name = str(body.get("name", ""))
        audit(user, request, f"created sub-agent {name}")
        return await run_in_threadpool(agent_call, subagents.save, paths, name, body, True)

    @app.get("/tool-access")
    async def tool_access(request: Request):
        whoami(request)
        return await run_in_threadpool(toolaccess.describe, paths)

    @app.post("/tool-access")
    async def tool_access_save(request: Request):
        user = whoami(request)
        body = await request.json()
        try:
            if body.get("reset"):
                await run_in_threadpool(toolaccess.reset, paths)
            else:
                await run_in_threadpool(toolaccess.save, paths, body.get("settings"))
        except toolaccess.AccessError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        audit(user, request, "reset the tool access" if body.get("reset") else "changed the tool access")
        return await run_in_threadpool(toolaccess.describe, paths)

    @app.post("/agents/{name}/{action}")
    async def agents_action(name: str, action: str, request: Request):
        user = whoami(request)
        if action == "save":
            body = await request.json()
            audit(user, request, f"edited sub-agent {name}")
            return await run_in_threadpool(agent_call, subagents.save, paths, name, body, False)
        if action == "remove":
            audit(user, request, f"removed sub-agent {name}")
            await run_in_threadpool(agent_call, subagents.remove, paths, name)
            return {"ok": True}
        if action == "reset":
            audit(user, request, f"reset sub-agent {name} to thoth's version")
            return await run_in_threadpool(agent_call, subagents.reset, paths, name)
        raise HTTPException(status_code=400, detail="action must be save, remove or reset")

    @app.post("/agents/{name}/chat/stream")
    async def agents_chat(name: str, request: Request):
        # Through the router, like Claude Code: the agent's prompt as the system
        # message and its model alias, so the reply comes from where it would.
        user = whoami(request)
        agent = await run_in_threadpool(agent_call, subagents.get, paths, name)
        body = await request.json()
        try:
            messages = chat.clean_messages(body.get("messages"))
        except chat.ChatError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        model = agent["model"] if agent["model"] not in ("", "inherit") else "thoth-coordinator"
        audit(user, request, f"chatted with sub-agent {name} ({model})")
        system = [{"role": "system", "content": agent["prompt"]}] if agent["prompt"] else []
        return StreamingResponse(
            chat.stream(paths, model, system + [m for m in messages if m["role"] != "system"],
                        url=chat.ROUTER_CHAT_URL, key=chat.router_admin_key(paths)),
            media_type="text/event-stream", headers={"cache-control": "no-store", "x-accel-buffering": "no"})

    # ---------- updating thoth from the Hub ----------
    # The update restarts the router and this agent, which would kill a job
    # running under them. So it runs as its own transient systemd unit and
    # writes to a log file the Hub reads (also after the restart).

    update_unit = "thoth-hub-update"
    update_log = paths.hub_dir / "update.log"

    def update_running() -> bool:
        result = subprocess_run(["systemctl", "is-active", "--quiet", update_unit])
        return result.returncode == 0

    @app.get("/update/status")
    async def update_status(request: Request):
        whoami(request)
        running = await run_in_threadpool(update_running)
        try:
            text = update_log.read_text(errors="replace")[-20000:]
            started = update_log.stat().st_mtime
        except OSError:
            text, started = "", None
        return {"running": running, "log": text, "updated": started}

    @app.post("/update/start")
    async def update_start(request: Request):
        user = whoami(request)
        if await run_in_threadpool(update_running):
            raise HTTPException(status_code=409, detail="an update is already running")
        update_log.parent.mkdir(parents=True, exist_ok=True)
        update_log.write_text("")
        os.chmod(update_log, 0o600)
        script = (f"echo \"Started from the Hub by {shlex.quote(user)} at $(date -u '+%F %T UTC')\"; "
                  f"{shlex.quote(_thoth_cli())} update --yes; code=$?; "
                  "echo; echo \"thoth update finished with exit code $code\"; exit $code")
        await run_in_threadpool(subprocess_run, ["systemctl", "reset-failed", update_unit])
        result = await run_in_threadpool(subprocess_run, [
            "systemd-run", f"--unit={update_unit}", "--collect", "--quiet",
            "--description=thoth update started from the Hub",
            f"--property=StandardOutput=append:{update_log}", f"--property=StandardError=append:{update_log}",
            "--setenv=NO_COLOR=1", "--setenv=TERM=dumb", "--property=UMask=0022",
            "/bin/bash", "-c", script])
        if result.returncode != 0:
            raise HTTPException(status_code=500, detail=f"could not start the update: {result.stderr.strip()[:300]}")
        audit(user, request, "started thoth update")
        return {"ok": True}

    # ---------- Claude Code sessions (request history tree) ----------

    def session_call(fn, *args):
        try:
            return fn(paths, *args)
        except claude_sessions.SessionError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc
        except mcp.McpError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc

    @app.get("/sessions")
    async def sessions_list(request: Request):
        whoami(request)
        return {"sessions": await run_in_threadpool(session_call, claude_sessions.list_sessions)}

    @app.get("/sessions/{session}")
    async def session_tree(session: str, request: Request):
        whoami(request)
        return await run_in_threadpool(session_call, claude_sessions.tree, session)

    @app.post("/sessions/{session}/{action}")
    async def session_stop(session: str, action: str, request: Request):
        user = whoami(request)
        body = await request.json() if await request.body() else {}
        agent = body.get("agent") or None
        if action == "stop":
            await run_in_threadpool(session_call, claude_sessions.request_stop, session, agent)
        elif action == "resume":
            await run_in_threadpool(session_call, claude_sessions.clear_stop, session, agent)
        else:
            raise HTTPException(status_code=404, detail="action must be stop or resume")
        audit(user, request, f"{action} Claude Code session {session}" + (f" sub-agent {agent}" if agent else ""))
        return {"ok": True}

    # ---------- Debug button ----------

    @app.get("/debug")
    async def debug_report(request: Request):
        user = whoami(request)
        window = request.query_params.get("window", debug.DEFAULT_WINDOW)
        if window not in debug.WINDOWS:
            raise HTTPException(status_code=400, detail=f"window must be one of {', '.join(debug.WINDOWS)}")
        since, described = debug.window_start(paths, window)
        failed = [job.snapshot() for job in jobs.values()
                  if not job.running and job.exit_code not in (0, None) and (job.finished or 0) >= since]
        attached = request.query_params.get("attach", "")
        if attached and not re.fullmatch(r"thoth-logs-[0-9-]+\.txt", attached):
            raise HTTPException(status_code=400, detail="attach must be a thoth-logs-*.txt file name")
        audit(user, request, f"built a debug report ({window})")
        return {"report": await run_in_threadpool(debug.build_report, paths, failed, attached, window),
                "since": since, "described": described, "cleared": debug.errors_since(paths)}

    @app.get("/debug/logfile")
    async def debug_log_file(request: Request):
        user = whoami(request)
        window = request.query_params.get("window", debug.DEFAULT_WINDOW)
        if window not in debug.WINDOWS:
            raise HTTPException(status_code=400, detail=f"window must be one of {', '.join(debug.WINDOWS)}")
        audit(user, request, f"downloaded service logs ({window})")
        name, text = await run_in_threadpool(debug.build_log_file, paths, window)
        return {"filename": name, "content": text}

    @app.post("/debug/reset")
    async def debug_reset(request: Request):
        user = whoami(request)
        audit(user, request, "reset the debug error recording")
        return {"since": await run_in_threadpool(debug.reset, paths)}

    # ---------- optional root terminal ----------

    @app.websocket("/terminal")
    async def terminal(ws: WebSocket):
        try:
            user, _ = identify(ws.headers, ws.headers.get(PEER_HEADER, ""))
        except HTTPException:
            await ws.close(code=4401)
            return
        if not config()["terminal"].get("enabled"):
            await ws.close(code=4403)
            return
        await ws.accept()
        log.warning("hub: %s opened a root terminal from %s", user, ws.headers.get(PEER_HEADER, "?"))
        env = _job_env() | {"TERM": "xterm-256color"}
        env.pop("NO_COLOR", None)
        home = "/root" if os.access("/root", os.X_OK) else "/"
        process, master, slave = pty.spawn(["/bin/bash", "-l"], env, cwd=home)
        os.close(slave)
        loop = asyncio.get_running_loop()
        output: asyncio.Queue[bytes] = asyncio.Queue()

        def readable() -> None:
            try:
                output.put_nowait(os.read(master, 65536))
            except OSError:
                output.put_nowait(b"")

        loop.add_reader(master, readable)

        async def to_browser() -> None:
            while True:
                data = await output.get()
                if not data:
                    break
                await ws.send_bytes(data)

        sender = asyncio.create_task(to_browser())
        try:
            while not sender.done():
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if message.get("bytes"):
                    os.write(master, message["bytes"])
                elif message.get("text"):
                    # Text frames carry control messages: {"resize": [rows, cols]}.
                    try:
                        rows, cols = json.loads(message["text"]).get("resize", [0, 0])
                    except (ValueError, TypeError):
                        continue
                    if rows and cols:
                        pty.set_size(master, int(rows), int(cols))
        except WebSocketDisconnect:
            pass
        finally:
            loop.remove_reader(master)
            sender.cancel()
            await run_in_threadpool(pty.terminate, process)
            os.close(master)
            log.warning("hub: %s closed the root terminal", user)
            try:
                await ws.close()
            except RuntimeError:
                pass

    return app

