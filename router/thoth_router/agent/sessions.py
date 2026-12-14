"""Claude Code sessions of the dev user, as trees, for the Hub's request history.

Claude Code writes one JSONL transcript per session under
~/.claude/projects/<project>/<session>.jsonl, and one per sub-agent under
<session>/subagents/agent-<id>.jsonl. This module reads them into a tree:
the main thread's prompts, replies and tool calls, with each sub-agent call
as a child that holds its own thread, from when it was invoked to when its
result merged back. Providers and tokens come from the router's request
history (requests.db), matched by the x-claude-code-* headers.

Stopping: the Hub writes a flag file that the hub-stop-guard hook reads. A
flag for a sub-agent refuses its next tool call and tells it to report back;
a flag for the session ends the turn. A flag counts only if it is newer than
the session's latest prompt, so the next prompt starts clean.

Housekeeping: transcripts untouched for 7 days are gzipped (the Hub still
reads them; `claude --resume` no longer lists them), and removed after 31.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import shutil
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from ..admin.paths import Paths
from ..requestlog import read_rows
from .mcp import _home, dev_user

TEXT_LIMIT = 4000
INPUT_LIMIT = 1500
LIVE_SECONDS = 120
COMPRESS_AFTER_DAYS = 7
DELETE_AFTER_DAYS = 31
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
AGENT_TOOLS = ("Agent", "Task")


class SessionError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def projects_dir(paths: Paths) -> Path:
    return _home(dev_user(paths)) / ".claude" / "projects"


def stop_dir(paths: Paths) -> Path:
    return paths.var / "claude-stop"


def _cut(text: str, limit: int = TEXT_LIMIT) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n... ({len(text) - limit} more characters)"


def _open(path: Path):
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return path.open(encoding="utf-8", errors="replace")


def _lines(path: Path, limit: int | None = None) -> Iterator[dict[str, Any]]:
    try:
        with _open(path) as handle:
            for number, line in enumerate(handle):
                if limit is not None and number >= limit:
                    return
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue  # the line being written right now
                if isinstance(entry, dict):
                    yield entry
    except (OSError, EOFError):
        return


def _ts(value: Any) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _session_id(path: Path) -> str:
    return path.name.split(".")[0]


def _transcripts(paths: Paths) -> list[Path]:
    root = projects_dir(paths)
    if not root.is_dir():
        return []
    return [p for p in root.glob("*/*.jsonl*") if p.suffix in (".jsonl", ".gz")]


def _find(paths: Paths, session: str) -> Path:
    if not ID_RE.match(session):
        raise SessionError(400, "bad session id")
    for path in _transcripts(paths):
        if _session_id(path) == session:
            return path
    raise SessionError(404, "no such session (older than 31 days?)")


def _prompt_text(message: dict[str, Any]) -> str | None:
    """A person's prompt, or None for tool results and Claude Code's own notes."""
    content = message.get("content")
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return None
        text = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    else:
        return None
    text = text.strip()
    if not text or text.startswith(("<local-command", "<command-", "<system-reminder>", "Caveat:")):
        return None
    return text


# ---------- list ----------

def list_sessions(paths: Paths, limit: int = 50) -> list[dict[str, Any]]:
    now = time.time()
    items = []
    for path in sorted(_transcripts(paths), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        stat = path.stat()
        title, started, cwd = "", None, ""
        for entry in _lines(path, limit=80):
            started = started or _ts(entry.get("timestamp"))
            cwd = cwd or entry.get("cwd", "")
            if entry.get("type") == "summary" and entry.get("summary"):
                title = entry["summary"]
                break
            if not title and entry.get("type") == "user" and not entry.get("isMeta"):
                title = _prompt_text(entry.get("message") or {}) or ""
        agents_dir = path.parent / _session_id(path) / "subagents"
        items.append({
            "id": _session_id(path), "title": _cut(title, 140), "cwd": cwd, "started": started,
            "updated": stat.st_mtime, "size": stat.st_size, "compressed": path.suffix == ".gz",
            "live": now - stat.st_mtime < LIVE_SECONDS,
            "subagents": len(list(agents_dir.glob("agent-*.jsonl*"))) if agents_dir.is_dir() else 0,
        })
    return items


# ---------- tree ----------

class Thread:
    """One conversation thread: the main session or one sub-agent."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.tools: dict[str, dict[str, Any]] = {}
        self.usage: dict[str, dict[str, int]] = {}
        self.models: set[str] = set()
        self.request_ids: list[str] = []
        self.first: float | None = None
        self.last: float | None = None

    def read(self, entries: Iterator[dict[str, Any]]) -> None:
        for entry in entries:
            ts = _ts(entry.get("timestamp"))
            if ts:
                self.first = self.first or ts
                self.last = ts
            kind = entry.get("type")
            message = entry.get("message") or {}
            if kind == "user" and not entry.get("isMeta"):
                self._user(entry, message, ts)
            elif kind == "assistant":
                self._assistant(entry, message, ts)

    def _user(self, entry: dict[str, Any], message: dict[str, Any], ts: float | None) -> None:
        text = _prompt_text(message)
        if text is not None:
            self.events.append({"kind": "prompt", "ts": ts, "text": _cut(text)})
            return
        content = message.get("content")
        for block in content if isinstance(content, list) else []:
            if not (isinstance(block, dict) and block.get("type") == "tool_result"):
                continue
            tool = self.tools.get(block.get("tool_use_id", ""))
            if tool is None:
                continue
            output = block.get("content")
            if isinstance(output, list):
                output = "\n".join(b.get("text", "[image]" if b.get("type") == "image" else "")
                                   for b in output if isinstance(b, dict))
            tool.update(done=ts, error=bool(block.get("is_error")), output=_cut(str(output or "")))
            result = entry.get("toolUseResult")
            if tool["kind"] == "agent" and isinstance(result, dict):
                tool["agent_id"] = tool.get("agent_id") or result.get("agentId")
                for key in ("totalDurationMs", "totalTokens", "totalToolUseCount"):
                    if key in result:
                        tool[key] = result[key]

    def _assistant(self, entry: dict[str, Any], message: dict[str, Any], ts: float | None) -> None:
        if message.get("model") and message["model"] != "<synthetic>":
            self.models.add(message["model"])
        if entry.get("requestId") and entry["requestId"] not in self.request_ids:
            self.request_ids.append(entry["requestId"])
        usage = message.get("usage")
        if isinstance(usage, dict) and message.get("id"):
            # One reply is split over several lines that repeat its usage.
            self.usage[message["id"]] = {
                "input": int(usage.get("input_tokens") or 0) + int(usage.get("cache_read_input_tokens") or 0)
                + int(usage.get("cache_creation_input_tokens") or 0),
                "output": int(usage.get("output_tokens") or 0)}
        for block in message.get("content") or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and block.get("text", "").strip():
                self.events.append({"kind": "text", "ts": ts, "text": _cut(block["text"]),
                                    "model": message.get("model")})
            elif block.get("type") == "tool_use":
                tool_input = block.get("input") or {}
                event = {"kind": "tool", "ts": ts, "id": block.get("id"), "name": block.get("name"),
                         "input": _cut(json.dumps(tool_input, ensure_ascii=False, indent=1), INPUT_LIMIT),
                         "done": None}
                if block.get("name") in AGENT_TOOLS:
                    event.update(kind="agent", subagent_type=tool_input.get("subagent_type", "general-purpose"),
                                 description=tool_input.get("description", ""),
                                 prompt=_cut(str(tool_input.get("prompt", ""))), input=None)
                self.events.append(event)
                self.tools[event["id"]] = event

    def tool_counts(self) -> dict[str, dict[str, int]]:
        counts: dict[str, dict[str, int]] = {}
        for event in self.tools.values():
            item = counts.setdefault(event["name"], {"calls": 0, "failed": 0})
            item["calls"] += 1
            item["failed"] += int(bool(event.get("error")))
        return counts

    def totals(self) -> dict[str, int]:
        return {"input": sum(u["input"] for u in self.usage.values()),
                "output": sum(u["output"] for u in self.usage.values())}


def _subagent_files(main: Path) -> dict[str, Path]:
    base = main.name.split(".")[0]
    folder = main.parent / base / "subagents"
    if not folder.is_dir():
        return {}
    return {p.name.split(".")[0].removeprefix("agent-"): p for p in folder.glob("agent-*.jsonl*")
            if p.suffix in (".jsonl", ".gz")}


def _first_prompt(path: Path) -> str:
    for entry in _lines(path, limit=5):
        if entry.get("type") == "user":
            return _prompt_text(entry.get("message") or {}) or ""
    return ""


def _router_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    providers: dict[str, dict[str, int]] = {}
    for row in rows:
        key = f"{row.get('provider') or '?'}/{row.get('model') or '?'}"
        item = providers.setdefault(key, {"requests": 0, "input": 0, "output": 0, "failed": 0})
        item["requests"] += 1
        item["input"] += int(row.get("input_tokens") or 0)
        item["output"] += int(row.get("output_tokens") or 0)
        item["failed"] += int((row.get("outcome") or "ok") not in ("ok", "client-limit"))
    return {"providers": providers, "requests": [
        {k: row.get(k) for k in ("id", "ts", "end_ts", "alias", "provider", "model", "status", "outcome",
                                 "input_tokens", "output_tokens", "request_class")} for row in rows]}


def tree(paths: Paths, session: str) -> dict[str, Any]:
    path = _find(paths, session)
    main = Thread()
    main.read(_lines(path))
    try:
        rows = read_rows(paths.requests_file, session)
    except Exception:  # an unreadable history must not hide the transcript
        rows = []
    by_agent: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_agent.setdefault(row.get("agent") or "", []).append(row)

    files = _subagent_files(path)
    unlinked = dict(files)
    agents = [e for e in main.events if e["kind"] == "agent"]
    # Calls whose result is in name their sub-agent; running ones match by prompt.
    for event in agents:
        if event.get("agent_id") in unlinked:
            unlinked.pop(event["agent_id"])
    prompts = {agent_id: _first_prompt(p) for agent_id, p in unlinked.items()}
    for event in agents:
        if event.get("agent_id"):
            continue
        for agent_id, prompt in list(prompts.items()):
            if prompt and event["prompt"].startswith(prompt[:200]):
                event["agent_id"] = agent_id
                prompts.pop(agent_id)
                break

    flags = stop_flags(paths, session)
    now = time.time()
    for event in agents:
        agent_id = event.get("agent_id")
        child = Thread()
        if agent_id and agent_id in files:
            child.read(_lines(files[agent_id]))
            event["live"] = event.get("done") is None and now - files[agent_id].stat().st_mtime < LIVE_SECONDS
        else:
            event["live"] = False
        event.update(events=child.events, tokens=child.totals(), tools=child.tool_counts(), models=sorted(child.models),
                     router=_router_summary(by_agent.get(agent_id or "\0", [])),
                     stop_requested=bool(agent_id and agent_id in flags))
    known = {e.get("agent_id") for e in agents}
    # Requests from sub-agents with no transcript line yet (or nested ones).
    others = {k: _router_summary(v) for k, v in by_agent.items() if k and k not in known}

    stat = path.stat()
    return {"id": session, "updated": stat.st_mtime, "live": now - stat.st_mtime < LIVE_SECONDS,
            "compressed": path.suffix == ".gz", "started": main.first, "events": main.events,
            "tokens": main.totals(), "tools": main.tool_counts(), "models": sorted(main.models), "router": _router_summary(by_agent.get("", [])),
            "other_agents": others, "stop_requested": "" in flags}


# ---------- stopping ----------

def stop_flags(paths: Paths, session: str) -> set[str]:
    """'' for the session itself, else sub-agent ids with a stop flag."""
    folder = stop_dir(paths)
    if not folder.is_dir():
        return set()
    flags = set()
    for flag in folder.glob(f"{session}*"):
        name = flag.name
        if name == session:
            flags.add("")
        elif name.startswith(session + "."):
            flags.add(name[len(session) + 1:])
    return flags


def request_stop(paths: Paths, session: str, agent: str | None = None) -> Path:
    if not ID_RE.match(session) or (agent and not ID_RE.match(agent)):
        raise SessionError(400, "bad session or agent id")
    folder = stop_dir(paths)
    folder.mkdir(mode=0o755, parents=True, exist_ok=True)
    os.chmod(folder, 0o755)  # the hook runs as the dev user and only reads
    flag = folder / (f"{session}.{agent}" if agent else session)
    flag.write_text(f"{time.time()}\n")
    os.chmod(flag, 0o644)
    return flag


def clear_stop(paths: Paths, session: str, agent: str | None = None) -> None:
    if not ID_RE.match(session) or (agent and not ID_RE.match(agent)):
        raise SessionError(400, "bad session or agent id")
    (stop_dir(paths) / (f"{session}.{agent}" if agent else session)).unlink(missing_ok=True)


# ---------- housekeeping ----------

def _gzip(path: Path) -> None:
    stat = path.stat()
    target = path.with_name(path.name + ".gz")
    with path.open("rb") as source, gzip.open(target, "wb", compresslevel=6) as dest:
        shutil.copyfileobj(source, dest)
    os.chown(target, stat.st_uid, stat.st_gid)
    os.chmod(target, stat.st_mode & 0o777)
    os.utime(target, (stat.st_atime, stat.st_mtime))
    path.unlink()


def housekeeping(paths: Paths, now: float | None = None) -> dict[str, int]:
    now = now or time.time()
    try:
        root = projects_dir(paths)
    except Exception:
        return {}
    counts = {"compressed": 0, "deleted": 0}
    if root.is_dir():
        for path in list(root.glob("*/*.jsonl*")) + list(root.glob("*/*/subagents/agent-*.jsonl*")):
            if path.suffix not in (".jsonl", ".gz"):
                continue
            age_days = (now - path.stat().st_mtime) / 86400
            try:
                if age_days > DELETE_AFTER_DAYS:
                    path.unlink()
                    counts["deleted"] += 1
                elif age_days > COMPRESS_AFTER_DAYS and path.suffix == ".jsonl":
                    _gzip(path)
                    counts["compressed"] += 1
            except OSError:
                continue
    folder = stop_dir(paths)
    if folder.is_dir():
        for flag in folder.iterdir():
            if now - flag.stat().st_mtime > 86400:
                flag.unlink(missing_ok=True)
    return counts
