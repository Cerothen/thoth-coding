"""FastAPI app: Anthropic and OpenAI endpoints, /health and the Thoth Hub."""

from __future__ import annotations

import asyncio
import json
import logging
import signal
import subprocess
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from . import hubapi
from .config import Settings, load_keys
from .ledger import Ledger
from .proxy import Forwarder, estimate_tokens
from .requestlog import RequestLog
from .resources import ResourceSampler
from .routing import Cooldowns, RouteTable

log = logging.getLogger("thoth.router")


class RouterState:
    """Everything that SIGHUP reloads lives here."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.cooldowns = Cooldowns()
        self.ledger = Ledger(settings.ledger_file)
        self.requestlog = RequestLog(settings.requests_file)
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(connect=5, read=600, write=60, pool=10))
        self.sampler = ResourceSampler(self.http, settings.ollama_url)
        self.table: RouteTable
        self.keys: dict[str, str]
        self.forwarder: Forwarder
        self.reload()

    def reload(self) -> None:
        s = self.settings
        self.table = RouteTable.load(s.routes_file, s.ollama_url, s.cliproxy_url)
        self.keys = load_keys(s.keys_file)
        self.forwarder = Forwarder(self.table, self.cooldowns, self.ledger, s.cliproxy_key, self.http,
                                   on_auth_alert=self.flag_auth_alert, requestlog=self.requestlog, sampler=self.sampler)
        log.info("loaded %d aliases and %d client keys", len(self.table.aliases), len(self.keys))

    def flag_auth_alert(self, provider: str, status: int) -> None:
        # A systemd path unit watches this file and runs a quick credential
        # check, which sends the webhook (the router holds no webhook secret).
        flag = self.settings.ledger_file.parent / "auth-alert"
        flag.write_text(json.dumps({"provider": provider, "status": status, "ts": time.time()}))


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        state = RouterState(settings)
        app.state.router = state
        try:
            asyncio.get_running_loop().add_signal_handler(signal.SIGHUP, state.reload)
        except (NotImplementedError, RuntimeError):
            pass
        yield
        state.sampler.close()
        await state.http.aclose()

    app = FastAPI(title="thoth-router", lifespan=lifespan, docs_url=None, redoc_url=None)

    def state_of(request: Request) -> RouterState:
        return request.app.state.router

    def authenticate(request: Request) -> str:
        state = state_of(request)
        token = request.headers.get("x-api-key", "")
        auth = request.headers.get("authorization", "")
        if not token and auth.lower().startswith("bearer "):
            token = auth[7:].strip()
        client = state.keys.get(token)
        if not client:
            raise HTTPException(status_code=401, detail="invalid or missing router key")
        return client

    async def json_body(request: Request) -> dict[str, Any]:
        try:
            body = await request.json()
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"invalid JSON: {exc}") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="request body must be a JSON object")
        return body

    @app.post("/v1/messages")
    async def anthropic_messages(request: Request):
        client = authenticate(request)
        body = await json_body(request)
        return await state_of(request).forwarder.forward("anthropic", body, dict(request.headers), client)

    @app.post("/v1/messages/count_tokens")
    async def anthropic_count_tokens(request: Request):
        authenticate(request)
        return {"input_tokens": estimate_tokens(await json_body(request))}

    @app.post("/v1/chat/completions")
    async def openai_chat(request: Request):
        client = authenticate(request)
        body = await json_body(request)
        return await state_of(request).forwarder.forward("openai", body, dict(request.headers), client)

    @app.get("/v1/models")
    async def list_models(request: Request):
        authenticate(request)
        table = state_of(request).table
        # One shape that both OpenAI and Anthropic clients accept.
        data = [
            {"id": name, "object": "model", "type": "model", "created": 0, "owned_by": "thoth",
             "display_name": alias.description or name}
            for name, alias in table.aliases.items() if alias.targets
        ]
        return {"object": "list", "data": data, "has_more": False,
                "first_id": data[0]["id"] if data else None, "last_id": data[-1]["id"] if data else None}

    @app.get("/health")
    async def health(request: Request):
        return await collect_health(state_of(request))

    # The Hub page, its sign-in and its privileged API (forwarded to thoth-hub-agent).
    hubapi.install(app, settings, authenticate)
    return app


async def _probe(http: httpx.AsyncClient, url: str) -> dict[str, Any]:
    started = time.monotonic()
    try:
        if url.startswith("https://127.0.0.1"):
            # A local service on its own self-signed certificate (code-server):
            # this checks that it answers, not who it is.
            async with httpx.AsyncClient(verify=False, timeout=3) as local:
                response = await local.get(url)
        else:
            response = await http.get(url, timeout=3)
        return {"ok": response.status_code < 500, "status": response.status_code,
                "latency_ms": int((time.monotonic() - started) * 1000)}
    except httpx.HTTPError as exc:
        return {"ok": False, "error": type(exc).__name__}


def _gpu() -> dict[str, Any] | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    # Odd output (no GPU visible, "[N/A]" fields) means no stats, never a failed page.
    try:
        name, used, total, util = [part.strip() for part in out.splitlines()[0].split(",")]
        return {"name": name, "memory_used_mb": int(used), "memory_total_mb": int(total), "utilization_pct": int(util)}
    except (IndexError, ValueError):
        return None


async def collect_health(state: RouterState) -> dict[str, Any]:
    s = state.settings
    services_file = s.hub_dir / "services.json"
    services = json.loads(services_file.read_text()) if services_file.exists() else []
    probes = await asyncio.gather(*[_probe(state.http, svc["probe"]) for svc in services if svc.get("probe")])
    probed = iter(probes)
    service_health = {svc["name"]: next(probed) for svc in services if svc.get("probe")}

    ollama_ps: list[dict[str, Any]] = []
    try:
        response = await state.http.get(f"{s.ollama_url}/api/ps", timeout=3)
        for model in response.json().get("models", []):
            size, vram = model.get("size", 0), model.get("size_vram", 0)
            ollama_ps.append({"name": model.get("name"), "size_vram_mb": vram // 2**20,
                              "gpu_pct": round(100 * vram / size) if size else 0})
    except Exception:  # health reporting must never fail the hub
        pass

    gpu = await asyncio.to_thread(_gpu)
    healthy = all(p.get("ok") for p in service_health.values()) if service_health else True
    return {"status": "ok" if healthy else "degraded", "services": service_health,
            "ollama_loaded": ollama_ps, "gpu": gpu, "cooldowns": state.cooldowns.snapshot()}


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


app = create_app()
