"""Request history: a light record of every routed request, for the Hub.

One row per request: who sent it (client key, and for Claude Code its session,
sub-agent and prompt from the x-claude-code-* headers), where it went, the
newest message of the conversation and the reply, each cut to a few KB. The
full conversation is not kept: Claude Code's own transcripts hold that.

Requests still running are also kept in memory (InFlight) with the reply so
far, so the Hub can show them live and stop them.

Housekeeping: texts older than COMPRESS_AFTER_DAYS are zlib-packed into one
column, rows older than DELETE_AFTER_DAYS are deleted.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import sqlite3
import threading
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROMPT_LIMIT = 4096
REPLY_LIMIT = 8192
LIVE_TAIL = 2048
COMPRESS_AFTER_DAYS = 7
DELETE_AFTER_DAYS = 31
HOUSEKEEPING_EVERY_SECONDS = 3600
STALE_SECONDS = 2 * 3600

# Header -> column. Documented in Claude Code's gateway protocol guide.
CLAUDE_HEADERS = {
    "x-claude-code-session-id": "session",
    "x-claude-code-agent-id": "agent",
    "x-claude-code-parent-agent-id": "parent_agent",
    "x-claude-code-agent-type": "agent_type",
    "x-claude-code-request-class": "request_class",
    "x-claude-code-prompt-id": "prompt_id",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
  id INTEGER PRIMARY KEY,
  ts REAL NOT NULL, end_ts REAL,
  client TEXT, kind TEXT, alias TEXT, provider TEXT, model TEXT,
  status INTEGER, outcome TEXT, input_tokens INTEGER, output_tokens INTEGER, escalated INTEGER DEFAULT 0,
  session TEXT, agent TEXT, parent_agent TEXT, agent_type TEXT, request_class TEXT, prompt_id TEXT,
  prompt TEXT, reply TEXT, packed BLOB, tools TEXT,
  first_ms INTEGER, visible_ms INTEGER, cached_tokens INTEGER, ahead INTEGER, perf TEXT
);
CREATE INDEX IF NOT EXISTS requests_ts ON requests(ts);
CREATE INDEX IF NOT EXISTS requests_session ON requests(session, ts);
CREATE TABLE IF NOT EXISTS tool_calls (
  call_id TEXT, ts REAL NOT NULL, request_id INTEGER, client TEXT, session TEXT, agent_type TEXT,
  tool TEXT NOT NULL, server TEXT, error INTEGER, result_bytes INTEGER
);
CREATE INDEX IF NOT EXISTS tool_calls_ts ON tool_calls(ts);
CREATE INDEX IF NOT EXISTS tool_calls_id ON tool_calls(call_id);
"""

# Speed columns, missing in a requests.db from before they existed.
# first_ms: until the first token, thinking included; visible_ms: until the
# first text or tool call; ahead: local requests already running at the start;
# perf: JSON of machine load during a local request (see resources.py).
_SPEED_COLUMNS = {"first_ms": "INTEGER", "visible_ms": "INTEGER", "cached_tokens": "INTEGER",
                  "ahead": "INTEGER", "perf": "TEXT"}

TOOL_RANGES = {"24h": 86400, "7d": 7 * 86400, "30d": 30 * 86400}


def tool_server(name: str) -> str:
    """Where a tool comes from: the MCP server for mcp__<server>__<tool>,
    else 'built-in' (Claude Code's own tools, or an app's functions)."""
    if name.startswith("mcp__"):
        parts = name.split("__")
        if len(parts) >= 3 and parts[1]:
            return parts[1]
    return "built-in / app"


def tool_results(kind: str, body: dict[str, Any]) -> list[tuple[str, bool | None, int]]:
    """(call id, failed?, result size) for each tool result in the newest message(s)."""
    results = []
    messages = body.get("messages") or []
    if kind == "openai":
        # Results come as trailing role=tool messages; OpenAI has no error flag.
        for message in reversed(messages):
            if message.get("role") != "tool":
                break
            results.append((str(message.get("tool_call_id") or ""), None, len(str(message.get("content") or ""))))
        return results
    last = messages[-1] if messages else {}
    content = last.get("content") if isinstance(last, dict) else None
    for block in content if isinstance(content, list) else []:
        if isinstance(block, dict) and block.get("type") == "tool_result":
            size = len(json.dumps(block.get("content"), ensure_ascii=False)) if block.get("content") else 0
            results.append((str(block.get("tool_use_id") or ""), bool(block.get("is_error")), size))
    return results

_COLUMNS = ("id", "ts", "end_ts", "client", "kind", "alias", "provider", "model", "status", "outcome",
            "input_tokens", "output_tokens", "escalated", "session", "agent", "parent_agent", "agent_type",
            "request_class", "prompt_id", "tools", *_SPEED_COLUMNS)


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... ({len(text) - limit} more characters)"


def _block_text(block: Any) -> str:
    """One readable line for a content block of either API."""
    if isinstance(block, str):
        return block
    if not isinstance(block, dict):
        return ""
    kind = block.get("type")
    if kind == "text":
        return block.get("text", "")
    if kind == "tool_result":
        inner = block.get("content")
        if isinstance(inner, list):
            inner = "\n".join(_block_text(b) for b in inner)
        prefix = "[tool result, error] " if block.get("is_error") else "[tool result] "
        return prefix + str(inner or "")
    if kind == "tool_use":
        return f"[tool call {block.get('name')}] {json.dumps(block.get('input'), ensure_ascii=False)}"
    if kind in ("image", "image_url"):
        return "[image]"
    return f"[{kind}]"


def newest_message(kind: str, body: dict[str, Any]) -> str:
    """The message that is new in this request: the last one of the conversation."""
    messages = body.get("messages") or []
    if not messages:
        return ""
    last = messages[-1]
    content = last.get("content")
    if isinstance(content, list):
        text = "\n".join(_block_text(b) for b in content)
    else:
        text = str(content or "")
    if kind == "openai" and last.get("role") == "tool":
        text = "[tool result] " + text
    return _cut(text, PROMPT_LIMIT)


class ReplyCollector:
    """Pulls the reply text out of a response as it streams by (SSE of
    either API) or from a whole JSON body. Tool calls show as one line each."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.size = 0
        self._pending = b""
        self.tool_calls: list[tuple[str, str]] = []  # (call id, tool name)
        self.first_at: float | None = None    # monotonic time of the first token, thinking included
        self.visible_at: float | None = None  # and of the first text or tool call

    @property
    def text(self) -> str:
        return "".join(self.parts)

    def _mark(self, visible: bool) -> None:
        now = time.monotonic()
        self.first_at = self.first_at or now
        if visible:
            self.visible_at = self.visible_at or now

    def _add(self, text: str) -> None:
        if not text or self.size >= REPLY_LIMIT:
            return
        room = REPLY_LIMIT - self.size
        self.parts.append(text[:room])
        self.size += min(len(text), room)

    def feed(self, chunk: bytes) -> None:
        self._pending += chunk
        *lines, self._pending = self._pending.split(b"\n")
        for line in lines:
            if line.startswith(b"data:"):
                self._event(line[5:].strip())

    def _event(self, raw: bytes) -> None:
        if not raw or raw == b"[DONE]":
            return
        try:
            event = json.loads(raw)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        kind = event.get("type")
        if kind == "content_block_start":
            block = event.get("content_block") or {}
            self._mark(visible=block.get("type") == "tool_use")
            if block.get("type") == "tool_use":
                self.tool_calls.append((str(block.get("id") or ""), str(block.get("name") or "?")))
                self._add(f"\n[tool call {block.get('name')}] ")
        elif kind == "content_block_delta":
            delta = event.get("delta") or {}
            self._mark(visible=bool(delta.get("text") or delta.get("partial_json")))
            self._add(delta.get("text") or delta.get("partial_json") or "")
        elif kind == "error":
            self._add(f"\n[error] {(event.get('error') or {}).get('message', '')}")
        for choice in event.get("choices") or []:
            delta = choice.get("delta") or {}
            visible = bool(delta.get("content") or delta.get("tool_calls"))
            if visible or delta.get("reasoning") or delta.get("reasoning_content"):
                self._mark(visible)
            self._add(delta.get("content") or "")
            for call in delta.get("tool_calls") or []:
                function = call.get("function") or {}
                if function.get("name"):
                    self.tool_calls.append((str(call.get("id") or ""), str(function["name"])))
                    self._add(f"\n[tool call {function['name']}] ")
                self._add(function.get("arguments") or "")

    def feed_json(self, content: bytes) -> None:
        try:
            body = json.loads(content)
        except ValueError:
            self._add(content[:REPLY_LIMIT].decode("utf-8", "replace"))
            return
        if not isinstance(body, dict):
            return
        for block in body.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                self.tool_calls.append((str(block.get("id") or ""), str(block.get("name") or "?")))
            self._add(_block_text(block) + "\n")
        for choice in body.get("choices") or []:
            message = choice.get("message") or {}
            self._add(message.get("content") or "")
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                self.tool_calls.append((str(call.get("id") or ""), str(function.get("name") or "?")))
                self._add(f"\n[tool call {function.get('name')}] {function.get('arguments', '')}")
        if "error" in body:
            error = body["error"]
            self._add("[error] " + (error.get("message", "") if isinstance(error, dict) else str(error)))


@dataclass
class Running:
    id: int
    started: float
    info: dict[str, Any]
    prompt: str
    reply: ReplyCollector = field(default_factory=ReplyCollector)
    target: str = ""
    cancelled: asyncio.Event = field(default_factory=asyncio.Event)
    cancelled_by: str = ""

    def view(self) -> dict[str, Any]:
        return dict(self.info, id=self.id, ts=self.started, running=True, target=self.target,
                    seconds=round(time.time() - self.started, 1), prompt=self.prompt,
                    reply=self.reply.text[-LIVE_TAIL:], stopping=self.cancelled.is_set())


class RequestLog:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("PRAGMA auto_vacuum=INCREMENTAL")
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_SCHEMA)
        existing = {row[1] for row in self._db.execute("PRAGMA table_info(requests)")}
        for column, kind in _SPEED_COLUMNS.items():
            if column not in existing:
                self._db.execute(f"ALTER TABLE requests ADD COLUMN {column} {kind}")
        # Rows a stopped router left open were not finished and never will be.
        self._db.execute("UPDATE requests SET end_ts = ts, outcome = 'interrupted' WHERE end_ts IS NULL")
        self._db.commit()
        self.running: dict[int, Running] = {}
        self._ids = itertools.count(1)
        self._last_housekeeping = 0.0

    # ---------- in flight ----------

    def start(self, kind: str, client: str, body: dict[str, Any], headers: dict[str, str]) -> Running:
        info: dict[str, Any] = {"client": client, "kind": kind, "alias": body.get("model")}
        lowered = {k.lower(): v for k, v in headers.items()}
        for header, column in CLAUDE_HEADERS.items():
            info[column] = (lowered.get(header) or "")[:80] or None
        with self._lock:
            cursor = self._db.execute(
                "INSERT INTO requests (ts, client, kind, alias, session, agent, parent_agent, agent_type,"
                " request_class, prompt_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (time.time(), client, kind, info["alias"], info["session"], info["agent"], info["parent_agent"],
                 info["agent_type"], info["request_class"], info["prompt_id"]))
            self._db.commit()
            row_id = int(cursor.lastrowid or next(self._ids))
        self._record_results(tool_results(kind, body))
        running = Running(row_id, time.time(), info, newest_message(kind, body))
        self.running[row_id] = running
        return running

    def _record_results(self, results: list[tuple[str, bool | None, int]]) -> None:
        if not results:
            return
        with self._lock:
            for call_id, failed, size in results:
                if call_id:
                    self._db.execute("UPDATE tool_calls SET error = ?, result_bytes = ? WHERE call_id = ?",
                                     (None if failed is None else int(failed), size, call_id))
            self._db.commit()

    def finish(self, running: Running, *, alias: str, provider: str, model: str, status: int, outcome: str,
               input_tokens: int | None, output_tokens: int | None, escalated: bool,
               speed: dict[str, Any] | None = None) -> None:
        self.running.pop(running.id, None)
        if running.cancelled.is_set():
            outcome = "stopped"
        calls = running.reply.tool_calls
        now = time.time()
        speed = speed or {}
        with self._lock:
            self._db.execute(
                "UPDATE requests SET end_ts=?, alias=?, provider=?, model=?, status=?, outcome=?, input_tokens=?,"
                " output_tokens=?, escalated=?, prompt=?, reply=?, tools=?, first_ms=?, visible_ms=?, cached_tokens=?,"
                " ahead=?, perf=? WHERE id=?",
                (now, alias, provider, model, status, outcome, input_tokens, output_tokens,
                 int(escalated), running.prompt, running.reply.text, ",".join(n for _, n in calls) or None,
                 speed.get("first_ms"), speed.get("visible_ms"), speed.get("cached_tokens"), speed.get("ahead"),
                 json.dumps(speed["perf"]) if speed.get("perf") else None, running.id))
            self._db.executemany(
                "INSERT INTO tool_calls (call_id, ts, request_id, client, session, agent_type, tool, server)"
                " VALUES (?,?,?,?,?,?,?,?)",
                [(call_id or None, now, running.id, running.info.get("client"), running.info.get("session"),
                  running.info.get("agent_type"), name, tool_server(name)) for call_id, name in calls])
            self._db.commit()
        self.housekeeping()

    def cancel(self, row_id: int | None = None, session: str | None = None, agent: str | None = None,
               by: str = "") -> list[int]:
        """Stops one request, or every running one of a session (or of one sub-agent)."""
        stopped = []
        for running in list(self.running.values()):
            if row_id is not None and running.id != row_id:
                continue
            if session and running.info.get("session") != session:
                continue
            if agent and running.info.get("agent") != agent:
                continue
            if row_id is None and not session:
                continue
            running.cancelled_by = by
            running.cancelled.set()
            stopped.append(running.id)
        return stopped

    # ---------- reading ----------

    def list(self, *, limit: int = 100, before: int | None = None, client: str | None = None,
             session: str | None = None, since: float | None = None) -> list[dict[str, Any]]:
        where, args = ["end_ts IS NOT NULL"], []
        if before:
            where.append("id < ?"); args.append(before)
        if client:
            where.append("client = ?"); args.append(client)
        if session:
            where.append("session = ?"); args.append(session)
        if since:
            where.append("ts >= ?"); args.append(since)
        sql = (f"SELECT {', '.join(_COLUMNS)}, substr(COALESCE(prompt, ''), 1, 200) FROM requests"
               f" WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?")
        with self._lock:
            rows = self._db.execute(sql, (*args, max(1, min(limit, 500)))).fetchall()
        return [dict(zip(_COLUMNS, row[:-1]), preview=row[-1]) for row in rows]

    def get(self, row_id: int) -> dict[str, Any] | None:
        if row_id in self.running:
            return self.running[row_id].view()
        with self._lock:
            row = self._db.execute(
                f"SELECT {', '.join(_COLUMNS)}, prompt, reply, packed FROM requests WHERE id = ?",
                (row_id,)).fetchone()
        if not row:
            return None
        item = dict(zip(_COLUMNS, row[:len(_COLUMNS)]))
        prompt, reply, packed = row[len(_COLUMNS):]
        if packed:
            texts = json.loads(zlib.decompress(packed))
            prompt, reply = texts.get("prompt"), texts.get("reply")
        item.update(prompt=prompt or "", reply=reply or "", running=False)
        return item

    def tool_usage(self, group: str = "tool", range_name: str = "7d", now: float | None = None) -> dict[str, Any]:
        """Calls per tool or per MCP server: how often, from which clients,
        how many failed (Claude Code marks failed results) and result size."""
        column = "server" if group == "server" else "tool"
        since = (now or time.time()) - TOOL_RANGES[range_name]
        with self._lock:
            rows = self._db.execute(
                f"SELECT {column}, MIN(server), COUNT(*), SUM(error = 1), SUM(error IS NOT NULL),"
                " CAST(AVG(result_bytes) AS INTEGER), MAX(ts), GROUP_CONCAT(DISTINCT client)"
                f" FROM tool_calls WHERE ts >= ? GROUP BY {column} ORDER BY COUNT(*) DESC", (since,)).fetchall()
        return {"group": column, "range": range_name, "rows": [
            {"name": r[0], "server": r[1], "calls": r[2], "failed": r[3] or 0, "with_result": r[4] or 0,
             "avg_result_bytes": r[5], "last_used": r[6], "clients": sorted((r[7] or "").split(","))}
            for r in rows]}

    def live(self) -> list[dict[str, Any]]:
        # A client that hung up mid-stream can leave an entry behind.
        for stale in [r for r in self.running.values() if time.time() - r.started > STALE_SECONDS]:
            self.running.pop(stale.id, None)
        return [r.view() for r in sorted(self.running.values(), key=lambda r: r.id)]

    # ---------- housekeeping ----------

    def housekeeping(self, now: float | None = None, force: bool = False) -> dict[str, int]:
        now = now or time.time()
        if not force and now - self._last_housekeeping < HOUSEKEEPING_EVERY_SECONDS:
            return {}
        self._last_housekeeping = now
        compress_before = now - COMPRESS_AFTER_DAYS * 86400
        delete_before = now - DELETE_AFTER_DAYS * 86400
        with self._lock:
            deleted = self._db.execute("DELETE FROM requests WHERE ts < ?", (delete_before,)).rowcount
            self._db.execute("DELETE FROM tool_calls WHERE ts < ?", (delete_before,))
            rows = self._db.execute(
                "SELECT id, prompt, reply FROM requests WHERE ts < ? AND packed IS NULL AND end_ts IS NOT NULL",
                (compress_before,)).fetchall()
            for row_id, prompt, reply in rows:
                packed = zlib.compress(json.dumps({"prompt": prompt, "reply": reply}).encode(), 9)
                self._db.execute("UPDATE requests SET packed = ?, prompt = NULL, reply = NULL WHERE id = ?",
                                 (packed, row_id))
            self._db.commit()
            if deleted or rows:
                self._db.execute("PRAGMA incremental_vacuum")
        return {"deleted": deleted, "compressed": len(rows)}


def read_rows(path: Path, session: str) -> list[dict[str, Any]]:
    """For the hub agent (another process): a session's rows, read-only."""
    if not path.exists():
        return []
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = db.execute(f"SELECT {', '.join(_COLUMNS)} FROM requests WHERE session = ? ORDER BY id",
                          (session,)).fetchall()
    finally:
        db.close()
    return [dict(zip(_COLUMNS, row)) for row in rows]
