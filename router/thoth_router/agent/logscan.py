"""Finds the error blocks in a service's journal for the debug report.

A block starts at a line that reports a problem (a traceback, ERROR/FATAL/
panic, a non-zero exit, a journal priority of error or worse; or, kept apart
as warnings, a WARN line or journal priority warning), runs on
through the lines that belong to it (indented traceback frames, "During
handling of ...", the final "SomeError: ..." line, Go goroutine dumps, Node
"at ..." frames) and gets a couple of lines of context on each side.

Blocks that differ only in timestamps, PIDs or numbers are reported once with
a repeat count, so a crash loop shows one traceback, not sixty.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

CONTEXT_BEFORE = 2
CONTEXT_AFTER = 2
MAX_BLOCKS = 8          # distinct blocks per service, newest kept
MAX_BLOCK_LINES = 60    # a longer block keeps its head and tail

# Journal priorities: 0 emerg .. 3 err, 4 warning.
_ERROR_PRIORITY = 3
_WARNING_PRIORITY = 4
MAX_WARNING_BLOCKS = 5

_PROBLEM = re.compile(
    r"Traceback \(most recent call last\)"
    r"|\b(?:ERROR|CRITICAL|FATAL|PANIC|EMERG|ALERT|FAIL|FAILED|FAILURE)\b|\bFailed to\b"
    r"|\blevel=(?:error|fatal|panic)\b"
    r"|^panic:|\bpanic\(|\bfatal error:"
    r"|\b[A-Z]\w*(?:Error|Exception)\b:"
    r"|Uncaught|Unhandled"
    r"|Failed with result"
    # Any process exit or crash, except a clean one (status 0 / code 0 / SUCCESS)
    r"|[Pp]rocess (?:exited|terminated|died|crashed)(?!.*(?:status=0/|code[ =:]0\b|SUCCESS))"
    r"|exit(?:ed with)? (?:code|status) [1-9]"
    r"|Start request repeated too quickly|start-limit-hit"
    r"|Segmentation fault|core dumped|Out of memory|oom-kill|Killed process"
    # OS-level failures, wherever they appear (OSError and friends, Go, Node, C)
    r"|\bOSError\b|\[Errno \d+\]|\berrno[ =:]|\bE(?:ACCES|PERM|NOENT|ADDRINUSE|CONNREFUSED|ROFS|NOSPC)\b"
    r"|Permission denied|No such file or directory|Read-only file system|Connection refused"
    r"|Address already in use|No space left on device|Too many open files",
)
_WARNING = re.compile(r"\bWARN(?:ING)?\b|\blevel=warn|\bdeprecat", re.IGNORECASE)
_CONTINUATION = re.compile(
    r"^\s"                                   # indented frames and code excerpts
    r"|^Traceback \(most recent call last\)"
    r"|^During handling of the above exception"
    r"|^The above exception was the direct cause"
    r"|^\+-+|^\|"                            # Python exception groups
    r"|^[\w.]*(?:Error|Exception|Exit|Interrupt|Warning)\b"  # the final "X: message"
    r"|^Caused by\b|^goroutine \d+|^created by\b|^\[signal "
    r"|^\s*at\s|^\s*~+\^+",
)
_VOLATILE = re.compile(
    r"0x[0-9a-fA-F]+|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|\d+(?:\.\d+)?"
)


@dataclass
class Entry:
    ts: float
    source: str
    message: str
    priority: int = 6

    def render(self) -> str:
        when = datetime.fromtimestamp(self.ts, timezone.utc).strftime("%H:%M:%S") if self.ts else "--:--:--"
        return f"{when} {self.source}: {self.message}"


@dataclass
class Block:
    entries: list[Entry]
    count: int = 1
    last_ts: float = 0.0
    key: str = field(default="", repr=False)
    severity: str = "error"


def compact_access_log(message: str) -> str:
    """Caddy logs each failed request as JSON with every header: the user's
    name and e-mail from forward_auth, cookies, the host name. The report
    keeps only what helps: level, message, method, path, status and error."""
    if not message.startswith("{") or '"request"' not in message:
        return message
    try:
        record = json.loads(message)
    except ValueError:
        return message
    request = record.get("request")
    if not isinstance(record, dict) or not isinstance(request, dict):
        return message
    parts = [f"{record.get('level', '?')}: {record.get('msg', '')}",
             f"{request.get('method', '')} {str(request.get('uri', '')).split('?')[0]}"]
    for key in ("status", "upstream", "error"):
        if record.get(key) not in (None, ""):
            parts.append(f"{key}={record[key]}")
    return " ".join(parts)


def parse_journal_json(text: str) -> list[Entry]:
    """Lines of `journalctl -o json`."""
    entries = []
    for line in text.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        message = record.get("MESSAGE", "")
        if isinstance(message, list):  # journald stores non-UTF-8 text as bytes
            message = bytes(message).decode("utf-8", "replace")
        try:
            ts = int(record.get("__REALTIME_TIMESTAMP", 0)) / 1_000_000
            priority = int(record.get("PRIORITY", 6))
        except ValueError:
            ts, priority = 0.0, 6
        source = record.get("SYSLOG_IDENTIFIER") or record.get("_COMM") or "?"
        message = compact_access_log(str(message))
        for part in str(message).splitlines() or [""]:
            entries.append(Entry(ts, source, part.rstrip(), priority))
    return entries


# Lines that mention a problem word without reporting one: table headers
# (thoth provider test prints "LAST ERROR") and systemd's normal endings.
_NOT_PROBLEM = re.compile(
    r"\bLAST ERROR\b|^NAME\s+\S+.*\bSTATE\b"
    r"|Deactivated successfully|^Finished \S+|^Started \S+|^Starting \S+"
    r"|\berrors?=0\b|\b0 (?:errors|failed)\b|\[(?:info|debug) ?\]"
    # A browser closed a live log or event stream: normal, not a fault.
    r"|aborting with incomplete response.*context canceled"
    # Known harmless start-up notes: Caddy without its admin API or TLS on :80,
    # code-server's missing proprietary vsda module, Open WebUI's CORS notice
    # and an old regex in pydub, SearXNG asked directly (not through Caddy).
    r"|admin endpoint disabled|HTTP/[23] skipped because it requires TLS"
    r"|File not found: \S*/vsda/"
    r"|CORS_ALLOW_ORIGIN IS SET TO|pydub/utils\.py:\d+: SyntaxWarning"
    r"|X-Forwarded-For nor X-Real-IP header is set"
)


def _is_error(entry: Entry) -> bool:
    if _NOT_PROBLEM.search(entry.message):
        return False
    if entry.priority <= _ERROR_PRIORITY:
        return True
    return bool(_PROBLEM.search(entry.message)) and not _NOT_PROBLEM.search(entry.message)


def _is_warning(entry: Entry) -> bool:
    if _NOT_PROBLEM.search(entry.message):
        return False
    if entry.priority == _WARNING_PRIORITY:
        return True
    return bool(_WARNING.search(entry.message)) and not _NOT_PROBLEM.search(entry.message)


def _is_problem(entry: Entry) -> bool:
    return _is_error(entry) or _is_warning(entry)


def _normalize(entries: list[Entry]) -> str:
    return "\n".join(f"{e.source}:{_VOLATILE.sub('#', e.message)}" for e in entries)


def _collapse_repeated_lines(entries: list[Entry]) -> list[Entry]:
    """Consecutive identical lines become one line with a count."""
    out: list[Entry] = []
    repeats = 0
    for entry in entries:
        if out and out[-1].source == entry.source and out[-1].message == entry.message:
            repeats += 1
            continue
        if repeats:
            out[-1] = Entry(out[-1].ts, out[-1].source, f"{out[-1].message}  (x{repeats + 1})", out[-1].priority)
            repeats = 0
        out.append(entry)
    if repeats:
        out[-1] = Entry(out[-1].ts, out[-1].source, f"{out[-1].message}  (x{repeats + 1})", out[-1].priority)
    return out


def _trim(entries: list[Entry]) -> list[Entry]:
    if len(entries) <= MAX_BLOCK_LINES:
        return entries
    half = MAX_BLOCK_LINES // 2
    gap = Entry(0.0, "...", f"{len(entries) - 2 * half} lines left out")
    return entries[:half] + [gap] + entries[-half:]


# A service that is being stopped often logs a SIGTERM traceback (asyncio
# CancelledError, a killed start-up helper) that says nothing about a fault.
_STOPPING = re.compile(r"^Stopping \S+")
_STOPPED = re.compile(r"^Stopped \S+")
STOP_SLACK_SECONDS = 1.0  # a service may log the signal just before systemd's "Stopping" line


def stop_windows(entries: list[Entry]) -> set[int]:
    """Indexes of the lines logged while systemd was stopping the service."""
    windows: list[tuple[float, float]] = []
    opened: float | None = None
    for entry in entries:
        if entry.source != "systemd":
            continue
        if _STOPPING.search(entry.message) and opened is None:
            opened = entry.ts
        elif _STOPPED.search(entry.message) and opened is not None:
            windows.append((opened - STOP_SLACK_SECONDS, entry.ts))
            opened = None
    return {i for i, e in enumerate(entries)
            if any(start <= e.ts <= stop for start, stop in windows)}


def error_blocks(entries: list[Entry]) -> list[Block]:
    """Distinct error blocks, oldest first, each with how often it happened."""
    stopping = stop_windows(entries)

    def problem(i: int) -> bool:
        return i not in stopping and _is_problem(entries[i])

    spans: list[list[int]] = []
    index = 0
    while index < len(entries):
        if not problem(index):
            index += 1
            continue
        end = index
        # Run on through the lines that belong to this error, and any problem
        # lines that follow straight on (the crash, then systemd's report of it).
        while end + 1 < len(entries) and end + 1 not in stopping and (
            _CONTINUATION.search(entries[end + 1].message) or problem(end + 1)
        ):
            end += 1
        start = max(0, index - CONTEXT_BEFORE)
        stop = min(len(entries) - 1, end + CONTEXT_AFTER)
        # Context never joins two errors into one block: in a crash loop each
        # crash must stay its own block so identical ones can be counted.
        if spans and start <= spans[-1][1]:
            start = spans[-1][1] + 1
        spans.append([start, stop, index, end])
        index = end + 1

    blocks: dict[str, Block] = {}
    for start, stop, core_start, core_end in spans:
        chunk = entries[start:stop + 1]
        # Same error, same block: context lines (which shift in a crash loop) do not count.
        key = _normalize(entries[core_start:core_end + 1])
        if key in blocks:
            # Show the latest occurrence: its context is the most current.
            blocks[key].count += 1
            blocks[key].last_ts = chunk[-1].ts
            blocks[key].entries = _trim(_collapse_repeated_lines(chunk))
        else:
            severity = "error" if any(_is_error(e) for e in chunk) else "warning"
            blocks[key] = Block(_trim(_collapse_repeated_lines(chunk)), 1, chunk[-1].ts, key, severity)
    ordered = sorted(blocks.values(), key=lambda b: b.last_ts)
    errors = [b for b in ordered if b.severity == "error"][-MAX_BLOCKS:]
    warnings = [b for b in ordered if b.severity == "warning"][-MAX_WARNING_BLOCKS:]
    return errors + warnings


def _render(block: Block) -> str:
    when = datetime.fromtimestamp(block.last_ts, timezone.utc).strftime("%H:%M:%S") if block.last_ts else "?"
    header = f"-- seen {block.count} times, last at {when} UTC --" if block.count > 1 else f"-- at {when} UTC --"
    return "```\n" + header + "\n" + "\n".join(e.render() for e in block.entries) + "\n```"


def summarize(entries: list[Entry]) -> str:
    """The report text for one service, or "" when nothing went wrong.
    Errors come first; warnings follow in their own, smaller section."""
    blocks = error_blocks(entries)
    out = []
    quiet = sum(1 for i in stop_windows(entries) if _is_problem(entries[i]))
    if quiet:
        out.append(f"({quiet} error or warning lines logged while systemd stopped the service are left out.)")
    for severity, title in (("error", "Errors"), ("warning", "Warnings")):
        group = [b for b in blocks if b.severity == severity]
        if group:
            total = sum(b.count for b in group)
            out.append(f"{title}: {len(group)} distinct, {total} in all")
            out += [_render(b) for b in group]
    if not blocks:
        return ""
    return "\n".join(out)
