"""Forwards a request along an alias's target chain.

Anthropic-format requests go to Ollama's or CLIProxyAPI's /v1/messages and
OpenAI-format requests to /v1/chat/completions, untranslated: only the model
name is rewritten. A target is skipped on connection errors, 429 (with a
cooldown), 401/403 and 5xx, as long as nothing has been streamed yet."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

from .ledger import Ledger
from .requestlog import RequestLog, Running
from .resources import ResourceSampler
from .routing import (Alias, Cooldowns, RouteTable, Target, candidate_targets, contains_sensitive,
                      retry_after_seconds, should_escalate)

log = logging.getLogger("thoth.router")

PATHS = {"anthropic": "/v1/messages", "openai": "/v1/chat/completions"}

# Request headers worth passing upstream (Anthropic beta flags etc.).
_PASS_HEADERS = ("anthropic-version", "anthropic-beta", "accept")

# Repeated 401/403s on one provider between daily checks trigger an alert.
AUTH_ALERT_THRESHOLD = 3

_USAGE_PATTERNS = {
    "input": re.compile(r'"(?:input_tokens|prompt_tokens)"\s*:\s*(\d+)'),
    "output": re.compile(r'"(?:output_tokens|completion_tokens)"\s*:\s*(\d+)'),
}


# Prompt tokens the provider did not have to read again.
_CACHED_TOKENS = re.compile(r'"(?:cache_read_input_tokens|cached_tokens)"\s*:\s*(\d+)')

_STOP_REASON = re.compile(r'"(?:stop_reason|finish_reason)"\s*:\s*"(\w+)"')
# A reply that ran out of room: Claude Code reports these as "response
# exceeded the N output token maximum", whatever really stopped the model.
CUT_OFF_REASONS = {"max_tokens", "length", "model_context_window_exceeded"}


# A 400 that is about this provider, not the request: its context or prompt
# limit is smaller, or it lacks a feature the request uses. Another provider
# may well take the same request, so these fail over like a 429 does.
PROVIDER_LIMIT = re.compile(r"too long|too large|too many|context|exceed|maximum|limit|not supported|"
                            r"unsupported|model_not|not available|token", re.IGNORECASE)
REQUEST_ERRORS = (400, 413, 422)


def error_detail(content: bytes) -> str:
    """The upstream's error message, short and on one line."""
    text = content[:2000].decode("utf-8", "replace")
    try:
        data = json.loads(text)
        error = data.get("error") if isinstance(data, dict) else None
        message = error.get("message") if isinstance(error, dict) else error
        if isinstance(message, str) and message:
            text = message
    except ValueError:
        pass
    return " ".join(text.split())[:300]


def outcome_from_text(status: int, text: str) -> str:
    """Ledger outcome: ok, client-error, or cut-off (the reply hit an output or context limit)."""
    if status >= 400:
        return "client-error"
    reasons = _STOP_REASON.findall(text)
    return "cut-off" if reasons and reasons[-1] in CUT_OFF_REASONS else "ok"


def _usage_from_text(text: str) -> tuple[int | None, int | None]:
    """Last reported token counts in a JSON body or SSE stream tail."""
    found: dict[str, int | None] = {}
    for kind, pattern in _USAGE_PATTERNS.items():
        matches = pattern.findall(text)
        found[kind] = int(matches[-1]) if matches else None
    return found["input"], found["output"]


def _cached_from_text(text: str) -> int | None:
    matches = _CACHED_TOKENS.findall(text)
    return int(matches[-1]) if matches else None


@dataclass
class RouteContext:
    kind: str
    client: str
    alias: Alias
    escalated: bool
    started: float
    running: Running | None = None
    ahead: int | None = None            # local requests already running when this one reached Ollama
    sampling: bool = False
    sampled_since: float | None = None  # wall clock of the first resource sample
    cached_tokens: int | None = None


STOPPED_MESSAGE = "Stopped from the Thoth Hub"
# Not retried by Anthropic or OpenAI clients (they retry 408, 409, 429 and 5xx).
STOPPED_STATUS = 499


async def until_stopped(awaitable, stop: asyncio.Event | None):
    """Awaits `awaitable` unless `stop` is set first; returns (result, stopped)."""
    if stop is None:
        return await awaitable, False
    work = asyncio.ensure_future(awaitable)
    waiter = asyncio.ensure_future(stop.wait())
    try:
        await asyncio.wait({work, waiter}, return_when=asyncio.FIRST_COMPLETED)
    except asyncio.CancelledError:
        work.cancel()
        raise
    finally:
        waiter.cancel()
    if work.done():
        return work.result(), False
    work.cancel()
    return None, True


def stopped_event(kind: str) -> bytes:
    """The stream's last event after a stop, in the client's own format."""
    if kind == "anthropic":
        error = {"type": "error", "error": {"type": "invalid_request_error", "message": STOPPED_MESSAGE}}
        return b"event: error\ndata: " + json.dumps(error).encode() + b"\n\n"
    error = {"error": {"message": STOPPED_MESSAGE, "type": "thoth_router_stopped", "code": STOPPED_STATUS}}
    return b"data: " + json.dumps(error).encode() + b"\n\ndata: [DONE]\n\n"


# A local model that falls into a repetition loop would otherwise run until
# the client's own limit (Claude Code allows 128K output tokens), which on a
# 3060 is many minutes of wasted GPU before an error. The coordinator plans
# and delegates; it never needs long outputs.
OLLAMA_MAX_OUTPUT_TOKENS = int(os.environ.get("THOTH_OLLAMA_MAX_OUTPUT_TOKENS", "16384"))
# The coordinator's context window as the fit check found it (`thoth ollama fit`).
OLLAMA_CONTEXT = int(os.environ.get("THOTH_OLLAMA_CONTEXT", "65536"))
# A reply needs at least this much room; with less, the turn overflows to a subscription model.
MIN_REPLY_TOKENS = 4096


def local_reply_room(body: dict[str, Any], context: int = OLLAMA_CONTEXT,
                     cap: int = OLLAMA_MAX_OUTPUT_TOKENS) -> int:
    """Output tokens the coordinator can still produce after this prompt, at
    most `cap`. Ollama stops a reply (or drops the start of the prompt) where
    its context fills up, so a turn with too little room must go elsewhere."""
    return max(0, min(cap, context - estimate_tokens(body, chars_per_token=3.5)))


# Old tool output (file reads, command output) fills the local context fastest.
# Past half the context, all but the newest few tool results are cut down to a
# stub. The rule is positional, so a result once trimmed stays trimmed and the
# prompt prefix Ollama has cached stays the same up to the newest results.
KEEP_RECENT_TOOL_RESULTS = 3
TRIM_TOOL_RESULT_CHARS = 2000
TRIM_STUB = "[thoth-router: older tool output trimmed to save the local context ({chars} characters). Run the tool again if you need it.]"


def _block_chars(content: Any) -> int:
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        return sum(len(b.get("text", "")) for b in content if isinstance(b, dict))
    return 0


def trim_old_tool_results(body: dict[str, Any], context: int = OLLAMA_CONTEXT,
                          keep: int = KEEP_RECENT_TOOL_RESULTS) -> dict[str, Any]:
    """Anthropic Messages body with old, long tool results replaced by a stub,
    once the prompt passes half the context. Returns the body unchanged otherwise."""
    if estimate_tokens(body, chars_per_token=3.5) < context // 2:
        return body
    positions = [(m, b) for m, message in enumerate(body.get("messages") or [])
                 if isinstance(message.get("content"), list)
                 for b, block in enumerate(message["content"])
                 if isinstance(block, dict) and block.get("type") == "tool_result"]
    old = positions[:-keep] if keep else positions
    if not old:
        return body
    messages = [dict(m) for m in body["messages"]]
    for m, b in old:
        block = messages[m]["content"][b]
        chars = _block_chars(block.get("content"))
        if chars <= TRIM_TOOL_RESULT_CHARS:
            continue
        if messages[m]["content"] is body["messages"][m]["content"]:
            messages[m]["content"] = list(messages[m]["content"])
        messages[m]["content"][b] = dict(block, content=TRIM_STUB.format(chars=chars))
    return dict(body, messages=messages)


def cap_output(kind: str, body: dict[str, Any], limit: int = OLLAMA_MAX_OUTPUT_TOKENS) -> dict[str, Any]:
    """Returns the body with its output-token limit at most `limit`."""
    capped = dict(body)
    if kind == "anthropic":
        capped["max_tokens"] = min(int(body.get("max_tokens") or limit), limit)
        thinking = body.get("thinking")
        if isinstance(thinking, dict) and int(thinking.get("budget_tokens") or 0) >= capped["max_tokens"]:
            # The budget must stay below max_tokens.
            capped["thinking"] = dict(thinking, budget_tokens=max(1024, capped["max_tokens"] // 2))
        return capped
    key = "max_completion_tokens" if "max_completion_tokens" in body else "max_tokens"
    capped[key] = min(int(body.get(key) or limit), limit)
    return capped


def client_limited(outcome: str, body: dict[str, Any], sent: dict[str, Any]) -> str:
    """A reply that stopped at the client's own max_tokens (Open WebUI asks for
    1000 for titles and tags) is "client-limit", not a fault: only a stop at
    the cap thoth set, or a full context, is "cut-off"."""
    if outcome != "cut-off":
        return outcome
    for key in ("max_tokens", "max_completion_tokens"):
        if body.get(key) and sent.get(key) == body.get(key):
            return "client-limit"
    return outcome


class Forwarder:
    def __init__(self, table: RouteTable, cooldowns: Cooldowns, ledger: Ledger,
                 cliproxy_key: str, http: httpx.AsyncClient, on_auth_alert=None,
                 requestlog: RequestLog | None = None, sampler: ResourceSampler | None = None):
        self.table = table
        self.cooldowns = cooldowns
        self.ledger = ledger
        self.cliproxy_key = cliproxy_key
        self.http = http
        self.on_auth_alert = on_auth_alert
        self.requestlog = requestlog
        self.sampler = sampler

    def _upstream_headers(self, target: Target, incoming: dict[str, str]) -> dict[str, str]:
        headers = {k: v for k, v in incoming.items() if k.lower() in _PASS_HEADERS}
        headers["content-type"] = "application/json"
        token = self.cliproxy_key if target.backend == "cliproxy" else "ollama"
        headers["authorization"] = f"Bearer {token}"
        headers["x-api-key"] = token
        return headers

    def pick_alias(self, kind: str, body: dict[str, Any]) -> tuple[Alias, bool]:
        alias = self.table.resolve(body.get("model"))
        if not alias.escalate_to:
            return alias, False
        target_alias = self.table.aliases.get(alias.escalate_to)
        if not (target_alias and target_alias.targets):
            return alias, False
        if kind == "anthropic" and should_escalate(body):
            log.warning("escalating %s turn to %s after repeated identical tool failures",
                        alias.name, target_alias.name)
            return target_alias, True
        # Overflow: only when the local model cannot hold this turn at all.
        local_first = bool(alias.targets) and alias.targets[0].backend == "ollama"
        fitted = trim_old_tool_results(body) if kind == "anthropic" else body
        if local_first and local_reply_room(fitted) < MIN_REPLY_TOKENS:
            log.warning("%s turn does not fit the %d-token local context; sending it to %s",
                         alias.name, OLLAMA_CONTEXT, target_alias.name)
            return target_alias, True
        return alias, False

    async def forward(self, kind: str, body: dict[str, Any], headers: dict[str, str], client: str) -> Response:
        alias, escalated = self.pick_alias(kind, body)
        ctx = RouteContext(kind, client, alias, escalated, time.monotonic())
        if self.requestlog is not None:
            try:
                ctx.running = self.requestlog.start(kind, client, body, headers)
            except Exception:  # the history must never break a request
                log.exception("request history write failed")
        sensitive = contains_sensitive(body)
        targets = candidate_targets(alias, self.cooldowns, sensitive)
        if not targets:
            reason = "all targets cooling down or excluded by the privacy filter" if alias.targets else "alias has no targets"
            return self._fail(ctx, None, 503, f"thoth-router: no target for '{alias.name}': {reason}")

        last_status, last_detail = 503, "no target answered"
        for index, target in enumerate(targets):
            more = index < len(targets) - 1
            try:
                response = await self._try_target(ctx, target, body, headers, more)
            except BaseException:  # above all a client that hung up while waiting
                self._stop_sampling(ctx)
                raise
            if isinstance(response, Response):
                return response
            last_status, last_detail = response
            if last_status == STOPPED_STATUS:
                return self._fail(ctx, target, STOPPED_STATUS, STOPPED_MESSAGE)
        return self._fail(ctx, None, last_status if last_status >= 400 else 502,
                          f"thoth-router: every target for '{alias.name}' failed (last: {last_detail})")

    def _fail(self, ctx: RouteContext, target: Target | None, status: int, message: str) -> JSONResponse:
        if ctx.running is not None:
            ctx.running.reply.feed_json(json.dumps({"error": {"message": message}}).encode())
        self._history(ctx, target, status, "stopped" if status == STOPPED_STATUS else "error", None, None)
        return self._error(ctx.kind, status, message)

    def _start_sampling(self, ctx: RouteContext) -> None:
        if self.requestlog is not None:
            ctx.ahead = sum(1 for other in self.requestlog.running.values()
                            if other is not ctx.running and other.target.startswith("ollama/"))
        if self.sampler is not None and not ctx.sampling:
            ctx.sampling = True
            ctx.sampled_since = time.time()
            self.sampler.start()

    def _stop_sampling(self, ctx: RouteContext) -> None:
        if ctx.sampling and self.sampler is not None:
            ctx.sampling = False
            self.sampler.stop()

    def _speed(self, ctx: RouteContext, target: Target | None) -> dict[str, Any]:
        """The request's speed columns, see requestlog._SPEED_COLUMNS."""
        speed: dict[str, Any] = {"cached_tokens": ctx.cached_tokens}
        reply = ctx.running.reply if ctx.running else None
        if reply and reply.first_at:
            speed["first_ms"] = int((reply.first_at - ctx.started) * 1000)
        if reply and reply.visible_at:
            speed["visible_ms"] = int((reply.visible_at - ctx.started) * 1000)
        # After a failover the machine load says nothing about the provider that answered.
        if target is not None and target.backend == "ollama" and self.sampler is not None and ctx.sampled_since:
            speed["ahead"] = ctx.ahead
            speed["perf"] = self.sampler.summary(ctx.sampled_since)
        return speed

    def _history(self, ctx: RouteContext, target: Target | None, status: int, outcome: str,
                 input_tokens: int | None, output_tokens: int | None) -> None:
        self._stop_sampling(ctx)
        speed = self._speed(ctx, target)
        if ctx.running is None or self.requestlog is None:
            return
        try:
            self.requestlog.finish(ctx.running, alias=ctx.alias.name, provider=target.provider if target else "",
                                   model=target.model if target else "", status=status, outcome=outcome,
                                   input_tokens=input_tokens, output_tokens=output_tokens, escalated=ctx.escalated,
                                   speed=speed)
        except Exception:
            log.exception("request history write failed")

    async def _try_target(self, ctx: RouteContext, target: Target, body: dict[str, Any],
                          headers: dict[str, str], more: bool = False) -> Response | tuple[int, str]:
        base = self.table.backends.get(target.backend)
        if not base:
            return 502, f"unknown backend {target.backend}"
        payload = dict(body, model=target.model)
        if target.backend == "ollama":
            if ctx.kind == "anthropic":
                payload = trim_old_tool_results(payload)
            # Never ask for more output than the context still has room for.
            payload = cap_output(ctx.kind, payload, max(MIN_REPLY_TOKENS, local_reply_room(payload)))
            self._start_sampling(ctx)
        request = self.http.build_request("POST", base.rstrip("/") + PATHS[ctx.kind],
                                          json=payload, headers=self._upstream_headers(target, headers))
        stop = ctx.running.cancelled if ctx.running else None
        if ctx.running is not None:
            ctx.running.target = f"{target.provider}/{target.model}"
        try:
            upstream, stopped = await until_stopped(self.http.send(request, stream=True), stop)
            if stopped:
                self._record(ctx, target, STOPPED_STATUS, "stopped", None, None)
                return STOPPED_STATUS, STOPPED_MESSAGE
        except httpx.HTTPError as exc:
            self._record(ctx, target, 0, f"connect: {type(exc).__name__}", None, None)
            return 502, f"{target.provider}: {type(exc).__name__}"

        status = upstream.status_code
        if status == 429:
            self.cooldowns.hit(target, retry_after_seconds(upstream.headers.get("retry-after")))
        if status in (401, 403):
            count = self.ledger.auth_failure(target.provider, status)
            if count == AUTH_ALERT_THRESHOLD and self.on_auth_alert:
                self.on_auth_alert(target.provider, status)
        if status == 429 or status in (401, 403, 404) or status >= 500:
            detail = error_detail(await upstream.aread())
            await upstream.aclose()
            self._record(ctx, target, status, "failover", None, None, detail)
            return status, f"{target.provider} {status}: {detail}"
        if status in REQUEST_ERRORS:
            # Read whole (error bodies are small) to see whose problem it is.
            content = await upstream.aread()
            await upstream.aclose()
            detail = error_detail(content)
            if more and PROVIDER_LIMIT.search(detail):
                self._record(ctx, target, status, "failover", None, None, detail)
                return status, f"{target.provider} {status}: {detail}"
            self._record(ctx, target, status, "client-error", None, None, detail)
            if ctx.running is not None:
                ctx.running.reply.feed_json(content)
            self._history(ctx, target, status, "client-error", None, None)
            return Response(content, status_code=status,
                            media_type=upstream.headers.get("content-type", "application/json"),
                            headers=self._route_headers(target, ctx))

        if status < 400:
            self.ledger.auth_ok(target.provider)
        streaming = bool(body.get("stream"))
        if not streaming:
            content, stopped = await until_stopped(upstream.aread(), stop)
            await upstream.aclose()
            if stopped:
                self._record(ctx, target, STOPPED_STATUS, "stopped", None, None)
                return STOPPED_STATUS, STOPPED_MESSAGE
            text = content[-4096:].decode("utf-8", "replace")
            input_tokens, output_tokens = _usage_from_text(text)
            ctx.cached_tokens = _cached_from_text(text)
            outcome = client_limited(outcome_from_text(status, text), body, payload)
            self._record(ctx, target, status, outcome, input_tokens, output_tokens)
            if ctx.running is not None:
                ctx.running.reply.feed_json(content)
            self._history(ctx, target, status, outcome, input_tokens, output_tokens)
            return Response(content, status_code=status,
                            media_type=upstream.headers.get("content-type", "application/json"),
                            headers=self._route_headers(target, ctx))

        tail = bytearray()
        collector = ctx.running.reply if ctx.running else None
        stopped_midway = False

        async def relay() -> AsyncIterator[bytes]:
            nonlocal stopped_midway
            # Decoded bytes: CLIProxyAPI gzips streams, and the content-encoding
            # header is not passed on, so raw bytes would reach clients as garbage.
            chunks = upstream.aiter_bytes().__aiter__()
            try:
                while True:
                    try:
                        chunk, stopped = await until_stopped(chunks.__anext__(), stop)
                    except StopAsyncIteration:
                        return
                    if stopped:
                        stopped_midway = True
                        yield stopped_event(ctx.kind)
                        return
                    tail.extend(chunk)
                    del tail[:-4096]
                    if collector is not None:
                        collector.feed(chunk)
                    yield chunk
            finally:  # also when the client hung up, which skips finish()
                self._stop_sampling(ctx)

        def finish() -> None:
            text = tail.decode("utf-8", "replace")
            input_tokens, output_tokens = _usage_from_text(text)
            ctx.cached_tokens = _cached_from_text(text)
            outcome = "stopped" if stopped_midway else client_limited(outcome_from_text(status, text), body, payload)
            self._record(ctx, target, status, outcome, input_tokens, output_tokens)
            self._history(ctx, target, status, outcome, input_tokens, output_tokens)

        async def close_and_finish() -> None:
            await upstream.aclose()
            finish()

        return StreamingResponse(relay(), status_code=status,
                                 media_type=upstream.headers.get("content-type", "text/event-stream"),
                                 headers=self._route_headers(target, ctx),
                                 background=BackgroundTask(close_and_finish))

    @staticmethod
    def _route_headers(target: Target, ctx: RouteContext) -> dict[str, str]:
        headers = {"x-thoth-alias": ctx.alias.name, "x-thoth-target": f"{target.provider}/{target.model}"}
        if ctx.running is not None:
            # Clients that record the request id (Claude Code's transcripts do)
            # can then be matched to the Hub's request history.
            headers["request-id"] = f"thoth-{ctx.running.id}"
            headers["x-thoth-request"] = str(ctx.running.id)
        if ctx.escalated:
            headers["x-thoth-escalated"] = "1"
        return headers

    def _record(self, ctx: RouteContext, target: Target, status: int, outcome: str,
                input_tokens: int | None, output_tokens: int | None, detail: str | None = None) -> None:
        try:
            self.ledger.record(
                client=ctx.client, alias=ctx.alias.name, backend=target.backend, provider=target.provider,
                model=target.model, status=status, outcome=outcome, input_tokens=input_tokens,
                output_tokens=output_tokens, latency_ms=int((time.monotonic() - ctx.started) * 1000),
                escalated=ctx.escalated, detail=detail)
        except Exception:  # the ledger must never break a request
            log.exception("ledger write failed")

    @staticmethod
    def _error(kind: str, status: int, message: str) -> JSONResponse:
        if kind == "anthropic":
            payload = {"type": "error", "error": {"type": "api_error", "message": message}}
        else:
            payload = {"error": {"message": message, "type": "thoth_router_error", "code": status}}
        return JSONResponse(payload, status_code=status)


def estimate_tokens(body: dict[str, Any], chars_per_token: float = 4.0) -> int:
    """Rough count for /v1/messages/count_tokens, which Ollama lacks.
    About 4 characters per token is close enough for Claude Code's budgeting;
    the overflow check uses 3.5 to err on the side of a reply that fits."""
    text = json.dumps({k: body.get(k) for k in ("system", "messages", "tools")}, ensure_ascii=False)
    return max(1, int(len(text) / chars_per_token))
