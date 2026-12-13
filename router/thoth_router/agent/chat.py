"""Hub chat: talk to one provider's models through the gateway, as a quick check
that a provider really answers. Nothing is stored; the page keeps the history."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx

from ..admin.paths import Paths, read_env_file
from ..admin.render import upstream_model
from ..admin.store import load_catalog, load_providers, plan_models

CLIPROXY_CHAT_URL = "http://127.0.0.1:8317/v1/chat/completions"
MAX_MESSAGES = 100


class ChatError(Exception):
    pass


def models_for(paths: Paths, name: str) -> list[str]:
    for provider in load_providers(paths):
        if provider.name == name:
            if not provider.enabled:
                raise ChatError(f"{name} is disabled; enable it to chat")
            return plan_models(load_catalog(paths)[provider.type], provider)
    raise ChatError(f"no provider named {name}")


def upstream_for(paths: Paths, name: str, model: str) -> str:
    """The gateway's name for this provider's model; refuses models it does not offer."""
    if model not in models_for(paths, name):
        raise ChatError(f"{model} is not one of {name}'s models")
    provider = next(p for p in load_providers(paths) if p.name == name)
    kind = load_catalog(paths)[provider.type]["cliproxy"]["kind"]
    return upstream_model(provider, kind, model)


def clean_messages(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list) or not raw:
        raise ChatError("messages must be a non-empty list")
    messages = []
    for item in raw[-MAX_MESSAGES:]:
        role, content = item.get("role"), item.get("content")
        if role not in ("system", "user", "assistant") or not isinstance(content, str):
            raise ChatError("each message needs a role (system, user, assistant) and text content")
        messages.append({"role": role, "content": content})
    return messages


ROUTER_CHAT_URL = "http://127.0.0.1:4000/v1/chat/completions"


def router_admin_key(paths: Paths) -> str:
    try:
        for line in paths.router_keys_file.read_text().splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0] == "admin":
                return parts[1]
    except OSError:
        pass
    return ""


async def stream(paths: Paths, upstream: str, messages: list[dict[str, str]],
                 transport: httpx.AsyncBaseTransport | None = None,
                 url: str = "", key: str | None = None) -> AsyncIterator[bytes]:
    """Relays an OpenAI-style SSE stream (the gateway by default, or the router
    for sub-agents); errors become one SSE event."""
    if key is None:
        key = read_env_file(paths.secrets_file).get("CLIPROXY_CLIENT_KEY", "")
    url = url or CLIPROXY_CHAT_URL
    body = {"model": upstream, "messages": messages, "stream": True}
    timeout = httpx.Timeout(connect=5, read=300, write=30, pool=5)
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
            async with client.stream("POST", url, json=body,
                                     headers={"authorization": f"Bearer {key}"}) as response:
                if response.status_code >= 300:
                    detail = (await response.aread()).decode("utf-8", "replace")[:500]
                    yield _error_event(f"HTTP {response.status_code}: {detail}")
                    return
                if "text/event-stream" not in response.headers.get("content-type", ""):
                    # Some upstreams answer a stream request with one JSON reply.
                    yield _json_reply_as_events(await response.aread())
                    return
                # aiter_bytes, not aiter_raw: the gateway may gzip its reply, and
                # the browser only gets plain text from us.
                async for chunk in response.aiter_bytes():
                    yield chunk
    except httpx.HTTPError as exc:
        yield _error_event(f"{'router' if url == ROUTER_CHAT_URL else 'gateway'} unreachable: {type(exc).__name__}")


def _json_reply_as_events(raw: bytes) -> bytes:
    try:
        reply = json.loads(raw)
        message = reply["choices"][0]["message"]
    except (ValueError, KeyError, IndexError, TypeError):
        return _error_event(f"unexpected reply from the gateway: {raw[:300].decode('utf-8', 'replace')}")
    delta = {"content": message.get("content") or "", "reasoning_content": message.get("reasoning_content") or ""}
    return (f"data: {json.dumps({'choices': [{'index': 0, 'delta': delta}]})}\n\n"
            "data: [DONE]\n\n").encode()


def _error_event(message: str) -> bytes:
    return f"data: {json.dumps({'error': {'message': message}})}\n\n".encode()
