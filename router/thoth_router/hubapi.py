"""Hub sign-in and the Hub's privileged API, served by the router.

The router is unprivileged: it only forwards to thoth-hub-agent over a Unix
socket, adding the caller's session cookie and address. The agent decides who
is signed in and does the privileged work.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse

from . import handoff, hub
from .config import Settings

log = logging.getLogger("thoth.router")

COOKIE = "thoth_hub"
OIDC_COOKIE = "thoth_hub_oidc"  # ties a sign-in at the provider to this browser
CSRF_HEADER = "x-thoth-hub"
STATIC_FILES = {"xterm.js": "text/javascript", "xterm.css": "text/css", "addon-fit.js": "text/javascript"}
# Logo and font shipped inside this package. The sign-in page needs them, so they are public.
BRAND_DIR = Path(__file__).parent / "static"
BRAND_FILES = {"favicon.svg": "image/svg+xml", "apple-touch-icon.png": "image/png", "outfit.woff2": "font/woff2"}
# Never pass these through to the agent: it must not trust a caller-supplied value.
_DROP_HEADERS = {"host", "content-length", "cookie", "connection", "upgrade", "x-thoth-session", "x-thoth-peer",
                 "x-thoth-mcp-client"}


class AgentUnavailable(Exception):
    pass


class HubAgent:
    def __init__(self, socket_path: Path):
        self.socket_path = socket_path
        self.http = httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=str(socket_path)),
                                      base_url="http://hub-agent",
                                      timeout=httpx.Timeout(connect=3, read=240, write=30, pool=5))

    @staticmethod
    def forward_headers(headers, cookies, peer: str) -> dict[str, str]:
        out = {k: v for k, v in headers.items() if k.lower() not in _DROP_HEADERS}
        out["x-thoth-session"] = cookies.get(COOKIE, "")
        out["x-thoth-peer"] = peer
        return out

    async def request(self, method: str, path: str, request: Request, body: bytes | None = None) -> httpx.Response:
        headers = self.forward_headers(request.headers, request.cookies, _peer(request))
        try:
            return await self.http.request(method, path, headers=headers, content=body,
                                           params=dict(request.query_params))
        except httpx.TransportError as exc:
            raise AgentUnavailable(str(exc)) from exc


def _peer(request: Request | WebSocket) -> str:
    return request.client.host if request.client else ""


def _same_origin(headers) -> bool:
    origin = headers.get("origin")
    if not origin:
        return True
    return urlsplit(origin).netloc == headers.get("host", "")


def install(app: FastAPI, settings: Settings, authenticate=None) -> None:
    agent = HubAgent(settings.hub_agent_socket)

    if authenticate is not None:
        # The thoth MCP server (Streamable HTTP, JSON responses only). The router
        # key names the client; the agent applies that client's access.
        @app.post("/mcp")
        async def thoth_mcp(request: Request):
            client = authenticate(request)
            headers = {"content-type": "application/json", "x-thoth-mcp-client": client,
                       "x-thoth-peer": _peer(request)}
            try:
                response = await agent.http.post("/thoth-mcp", content=await request.body(), headers=headers)
            except httpx.TransportError as exc:
                raise HTTPException(status_code=503, detail="thoth-hub-agent is not running") from exc
            return Response(response.content, status_code=response.status_code,
                            media_type=response.headers.get("content-type", "application/json"))

        @app.api_route("/mcp", methods=["GET", "DELETE"])
        async def thoth_mcp_no_stream():
            # No server-initiated messages and no sessions: nothing to stream or close.
            return Response(status_code=405, headers={"allow": "POST"})

    async def identity(request: Request) -> dict[str, Any] | None:
        try:
            response = await agent.request("GET", "/session", request)
        except AgentUnavailable:
            return None
        return response.json() if response.status_code == 200 else None

    async def require_identity(request: Request) -> dict[str, Any]:
        who = await identity(request)
        if not who:
            raise HTTPException(status_code=401, detail="sign in to the Hub first")
        return who

    async def sign_in_options(request: Request) -> dict[str, Any] | None:
        try:
            response = await agent.request("GET", "/session/options", request)
        except AgentUnavailable:
            return None
        return response.json() if response.status_code == 200 else None

    async def sign_in_failed(request: Request, message: str, status: int) -> HTMLResponse:
        page = hub.login_page(message, await sign_in_options(request), base="../")
        return HTMLResponse(page, status_code=status, headers={"cache-control": "no-store"})

    # Caddy asks this before it opens a tool that sits behind the Hub's sign-in
    # (components/caddy.sh). It serves the Hub at /hub/, so that is where to sign in.
    @app.get("/gate")
    async def gate(request: Request):
        try:
            response = await agent.request("GET", "/session", request)
        except AgentUnavailable:
            return Response("The Hub's sign-in service (thoth-hub-agent) is not running.", status_code=503)
        if response.status_code == 200:
            return Response(status_code=204)
        headers = request.headers
        opens_a_page = (headers.get("x-forwarded-method", "GET") == "GET"
                        and headers.get("sec-fetch-mode", "navigate") == "navigate"
                        and "text/html" in headers.get("accept", ""))
        if not opens_a_page:
            return Response("Sign in to the Thoth Hub first.", status_code=401)
        wanted = hub.safe_next(headers.get("x-forwarded-uri", ""))
        hub_url = "/hub/"
        if request.query_params.get("app") == "cloudcli":
            # CloudCLI has a port of its own; the Hub is on the standard one.
            # /cloudcli there leads back here.
            host = urlsplit("//" + headers.get("x-forwarded-host", "")).hostname or ""
            hub_url = f"https://{f'[{host}]' if ':' in host else host}/hub/"
            wanted = "/cloudcli" + hub.safe_next(parse_qs(urlsplit(wanted).query).get("to", ["/"])[0])
        return RedirectResponse(f"{hub_url}?next={quote(wanted, safe='')}", status_code=303,
                                headers={"cache-control": "no-store"})

    @app.get("/handoff/cliproxyapi", response_class=HTMLResponse)
    async def panel_handoff(request: Request):
        await require_identity(request)
        return HTMLResponse(handoff.panel_page(), headers={"cache-control": "no-store"})

    @app.get("/handoff/cloudcli", response_class=HTMLResponse)
    async def cloudcli_handoff(request: Request):
        await require_identity(request)
        try:
            response = await agent.http.get("/handoff/cloudcli", headers=agent.forward_headers(
                request.headers, request.cookies, _peer(request)))
            token = response.json()["token"] if response.status_code == 200 else ""
        except httpx.TransportError:
            token = ""
        # Without a token CloudCLI shows its own sign-in, which still works.
        page = handoff.cloudcli_page(token, hub.safe_next(request.query_params.get("to", "")))
        result = HTMLResponse(page, headers={"cache-control": "no-store", "referrer-policy": "no-referrer"})
        # Tells Caddy that this browser was signed in, so it opens CloudCLI
        # directly until shortly before the token (7 days) runs out.
        result.set_cookie("thoth_cloudcli", "1", max_age=6 * 24 * 3600, httponly=True, samesite="lax", secure=True, path="/")
        return result

    # OIDC: /oidc/login sends the browser to the provider, which sends it back to
    # /oidc/callback. Behind Caddy these are /hub/oidc/... (the prefix is stripped).
    @app.get("/oidc/login")
    async def oidc_login(request: Request):
        try:
            next_page = hub.safe_next(request.query_params.get("next", ""))
            response = await agent.http.post("/session/oidc/start", json={"next": next_page})
        except httpx.TransportError:
            return await sign_in_failed(request, "thoth-hub-agent is not running", 503)
        data = response.json()
        if response.status_code != 200:
            return await sign_in_failed(request, data.get("detail", "OIDC sign-in failed"), response.status_code)
        result = RedirectResponse(data["url"], status_code=303, headers={"cache-control": "no-store"})
        # Lax, not strict: it has to come along when the provider sends the browser back.
        result.set_cookie(OIDC_COOKIE, data["browser"], max_age=600, httponly=True, samesite="lax",
                          secure=data["secure"], path="/")
        return result

    @app.get("/oidc/callback")
    async def oidc_callback(request: Request):
        fields = ("code", "state", "iss", "error", "error_description")
        answer = {name: request.query_params[name] for name in fields if name in request.query_params}
        answer["browser"] = request.cookies.get(OIDC_COOKIE, "")
        try:
            response = await agent.http.post("/session/oidc/finish", json=answer,
                                             headers={"x-thoth-peer": _peer(request)})
        except httpx.TransportError:
            return await sign_in_failed(request, "thoth-hub-agent is not running", 503)
        data = response.json()
        if response.status_code != 200:
            return await sign_in_failed(request, data.get("detail", "OIDC sign-in failed"), response.status_code)
        result = HTMLResponse(hub.signed_in_page(hub.safe_next(data.get("next", ""))), headers={"cache-control": "no-store",
                                                             "referrer-policy": "no-referrer"})
        set_session_cookie(result, data)
        result.delete_cookie(OIDC_COOKIE, path="/")
        return result

    def set_session_cookie(response: Response, data: dict[str, Any]) -> None:
        response.set_cookie(COOKIE, data["token"], max_age=data["max_age"], httponly=True, samesite="strict", path="/")

    @app.get("/", response_class=HTMLResponse)
    async def hub_page(request: Request):
        next_page = hub.safe_next(request.query_params.get("next", ""))
        try:
            response = await agent.request("GET", "/session", request)
        except AgentUnavailable:
            return HTMLResponse(hub.login_page("The Hub's sign-in service (thoth-hub-agent) is not running. "
                                               "Start it with: systemctl start thoth-hub-agent"), status_code=503)
        if response.status_code != 200:
            page = hub.login_page(options=await sign_in_options(request), next_page=next_page)
            return HTMLResponse(page, headers={"cache-control": "no-store"})
        if next_page:
            return RedirectResponse(quote(next_page, safe="/%?&=+:@,~!*();$'"), status_code=303)
        return HTMLResponse(hub.app_page(response.json().get("appearance")), headers={"cache-control": "no-store"})

    @app.post("/hub/login")
    async def hub_login(request: Request):
        if not _same_origin(request.headers):
            raise HTTPException(status_code=403, detail="cross-site sign-in refused")
        try:
            response = await agent.request("POST", "/session/login", request, await request.body())
        except AgentUnavailable as exc:
            raise HTTPException(status_code=503, detail="thoth-hub-agent is not running") from exc
        if response.status_code != 200:
            return JSONResponse(response.json(), status_code=response.status_code)
        data = response.json()
        result = JSONResponse({"user": data["user"]})
        set_session_cookie(result, data)
        return result

    @app.post("/hub/logout")
    async def hub_logout(request: Request):
        try:
            await agent.request("POST", "/session/logout", request)
        except AgentUnavailable:
            pass
        result = JSONResponse({"ok": True})
        result.delete_cookie(COOKIE, path="/")
        return result

    @app.get("/hub.json")
    async def hub_json(request: Request):
        who = await require_identity(request)
        state = request.app.state.router
        from .app import collect_health  # avoids a circular import at load time
        data = hub.hub_data(settings, await collect_health(state), state)
        data["me"] = who
        return data

    @app.get("/hub/static/{name}")
    async def hub_static(name: str):
        if name in BRAND_FILES:
            return FileResponse(BRAND_DIR / name, media_type=BRAND_FILES[name], headers={"cache-control": "max-age=86400"})
        if name not in STATIC_FILES:
            raise HTTPException(status_code=404)
        path = settings.hub_static_dir / name
        if not path.exists():
            raise HTTPException(status_code=404, detail="terminal files not installed; re-run thoth install")
        return FileResponse(path, media_type=STATIC_FILES[name], headers={"cache-control": "max-age=86400"})

    @app.get("/hub/static/app/{path:path}")
    async def hub_app_file(path: str):
        target = hub.app_file(path)
        if not target:
            raise HTTPException(status_code=404)
        # The names change with the content, so a browser may keep them for good.
        return FileResponse(target, headers={"cache-control": "public, max-age=31536000, immutable"})

    @app.get("/hub/static/novnc/{path:path}")
    async def hub_novnc(path: str):
        root = (settings.hub_static_dir / "novnc").resolve()
        target = (root / path).resolve()
        if not str(target).startswith(str(root) + "/") or target.suffix != ".js" or not target.is_file():
            raise HTTPException(status_code=404)
        return FileResponse(target, media_type="text/javascript", headers={"cache-control": "max-age=86400"})

    @app.websocket("/hub/api/vnc")
    async def hub_vnc(ws: WebSocket):
        # The router itself plays websockify: noVNC speaks VNC over this
        # WebSocket, relayed to x11vnc on 127.0.0.1:5900.
        if not _same_origin(ws.headers):
            await ws.close(code=4403)
            return
        try:
            who = await agent.http.get("/session", headers=agent.forward_headers(ws.headers, ws.cookies, _peer(ws)))
        except httpx.TransportError:
            await ws.close(code=4503)
            return
        if who.status_code != 200:
            await ws.close(code=4401)
            return
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", settings.vnc_port)
        except OSError:
            await ws.close(code=4404)
            return
        subprotocol = "binary" if "binary" in ws.headers.get("sec-websocket-protocol", "") else None
        await ws.accept(subprotocol=subprotocol)

        async def browser_to_vnc():
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    return
                if message.get("bytes"):
                    writer.write(message["bytes"])
                    await writer.drain()

        async def vnc_to_browser():
            while data := await reader.read(65536):
                await ws.send_bytes(data)

        async def quietly(relay):
            # Either side going away (tab closed, x11vnc restarted) ends the relay.
            try:
                await relay()
            except (WebSocketDisconnect, ConnectionError, OSError, RuntimeError):
                pass

        tasks = [asyncio.create_task(quietly(browser_to_vnc)), asyncio.create_task(quietly(vnc_to_browser))]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            writer.close()
            # The browser may already be gone; closing a closed socket raises.
            try:
                await ws.close()
            except (RuntimeError, WebSocketDisconnect):
                pass

    # Request history lives in the router itself (it sees every request and
    # holds the running ones), so these are answered here, not by the agent.
    def requestlog(request: Request):
        return request.app.state.router.requestlog

    def require_csrf(request: Request) -> None:
        if request.headers.get(CSRF_HEADER) != "1":
            raise HTTPException(status_code=403, detail=f"missing {CSRF_HEADER} header")

    @app.get("/hub/api/requests")
    async def hub_requests(request: Request):
        await require_identity(request)
        q = request.query_params
        try:
            limit = int(q.get("limit", "100"))
            before = int(q["before"]) if q.get("before") else None
            since = float(q["since"]) if q.get("since") else None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="limit, before and since are numbers") from exc
        log_ = requestlog(request)
        rows = await asyncio.to_thread(log_.list, limit=limit, before=before, client=q.get("client") or None,
                                       session=q.get("session") or None, since=since)
        return {"live": log_.live(), "rows": rows}

    @app.get("/hub/api/requests/tools")
    async def hub_tool_usage(request: Request):
        await require_identity(request)
        from .requestlog import TOOL_RANGES
        group, range_name = request.query_params.get("group", "tool"), request.query_params.get("range", "7d")
        if group not in ("tool", "server") or range_name not in TOOL_RANGES:
            raise HTTPException(status_code=400, detail="group: tool|server; range: 24h|7d|30d")
        return await asyncio.to_thread(requestlog(request).tool_usage, group, range_name)

    @app.get("/hub/api/requests/{row_id}")
    async def hub_request(row_id: int, request: Request):
        await require_identity(request)
        item = await asyncio.to_thread(requestlog(request).get, row_id)
        if not item:
            raise HTTPException(status_code=404, detail="no such request (older than 31 days?)")
        return item

    @app.post("/hub/api/requests/stop")
    async def hub_request_stop(request: Request):
        require_csrf(request)
        who = await require_identity(request)
        body = await request.json() if await request.body() else {}
        row_id = body.get("id")
        session, agent = body.get("session") or None, body.get("agent") or None
        if row_id is None and not session:
            raise HTTPException(status_code=400, detail="give id, or session (and optionally agent)")
        stopped = requestlog(request).cancel(int(row_id) if row_id is not None else None, session, agent,
                                             by=str(who.get("user", "")))
        log.warning("hub: %s stopped requests %s", who.get("user", "?"), stopped)
        return {"stopped": stopped}

    @app.api_route("/hub/api/{path:path}", methods=["GET", "POST"])
    async def hub_api(path: str, request: Request):
        # A custom header can't be sent cross-site without CORS, which the
        # router never grants: this stops other pages from driving the Hub.
        if request.method == "POST" and request.headers.get(CSRF_HEADER) != "1":
            raise HTTPException(status_code=403, detail=f"missing {CSRF_HEADER} header")
        if path.endswith("/logs") or path.endswith("/stream"):
            return await _stream(path, request)
        try:
            response = await agent.request(request.method, "/" + path, request, await request.body())
        except AgentUnavailable as exc:
            raise HTTPException(status_code=503, detail="thoth-hub-agent is not running") from exc
        passed = {k: v for k, v in response.headers.items() if k.lower() == "content-disposition"}
        return Response(response.content, status_code=response.status_code, headers=passed,
                        media_type=response.headers.get("content-type", "application/json"))

    async def _stream(path: str, request: Request):
        headers = agent.forward_headers(request.headers, request.cookies, _peer(request))
        upstream_request = agent.http.build_request(request.method, "/" + path, headers=headers,
                                                    content=await request.body(),
                                                    timeout=httpx.Timeout(connect=3, read=None, write=10, pool=5))
        try:
            upstream = await agent.http.send(upstream_request, stream=True)
        except httpx.TransportError as exc:
            raise HTTPException(status_code=503, detail="thoth-hub-agent is not running") from exc
        if upstream.status_code != 200:
            body = await upstream.aread()
            await upstream.aclose()
            return Response(body, status_code=upstream.status_code, media_type="application/json")

        async def relay():
            try:
                async for chunk in upstream.aiter_bytes():
                    yield chunk
            finally:
                await upstream.aclose()

        return StreamingResponse(relay(), media_type="text/event-stream",
                                 headers={"cache-control": "no-store", "x-accel-buffering": "no"})

    @app.websocket("/hub/api/terminal")
    async def hub_terminal(ws: WebSocket):
        from websockets.asyncio.client import unix_connect
        from websockets.exceptions import ConnectionClosed, InvalidStatus

        if not _same_origin(ws.headers):
            await ws.close(code=4403)
            return
        headers = agent.forward_headers(ws.headers, ws.cookies, _peer(ws))
        headers = {k: v for k, v in headers.items() if not k.lower().startswith("sec-websocket")}
        try:
            upstream = await unix_connect(str(settings.hub_agent_socket), "ws://hub-agent/terminal",
                                          additional_headers=headers, max_size=None)
        except (OSError, InvalidStatus, ConnectionClosed) as exc:
            log.info("hub terminal refused: %s", exc)
            await ws.close(code=4401)
            return
        await ws.accept()

        async def browser_to_agent():
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    return
                if message.get("bytes") is not None:
                    await upstream.send(message["bytes"])
                elif message.get("text") is not None:
                    await upstream.send(message["text"])

        async def agent_to_browser():
            async for message in upstream:
                if isinstance(message, bytes):
                    await ws.send_bytes(message)
                else:
                    await ws.send_text(message)

        tasks = [asyncio.create_task(browser_to_agent()), asyncio.create_task(agent_to_browser())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except ConnectionClosed:
            pass
        finally:
            for task in tasks:
                task.cancel()
            await upstream.close()
            try:
                await ws.close()
            except RuntimeError:
                pass
