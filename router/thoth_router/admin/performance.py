"""Where request time goes, and what would make the local model faster.

Two sources are joined here:
  - the router's request history (requests.db): every request through the
    router, for any provider, with time to first token and machine load;
  - Ollama's own journal: exact queue, load, prompt and reply times for every
    call, including calls from apps that skip the router. The router can't
    measure these: Ollama leaves them out of its Anthropic-style replies.

Log formats: Ollama's Go server ("starting llama-server", "[GIN]" access
lines) and the llama-server it runs ("prompt eval time", "eval time").
"""

from __future__ import annotations

import bisect
import json
import re
import sqlite3
import statistics
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .paths import Paths

RANGES = {"1h": 3600, "24h": 86400, "7d": 7 * 86400}
OLLAMA_UNIT = "thoth-ollama"
LOCAL_CLIENTS = ("127.0.0.1", "::1", "")
MAX_CALLS_RETURNED = 200

_LOG_FILTER = (r"starting llama-server|llama-server started in|reloading model|offloaded \d+/\d+ layers"
               r"|new prompt, |eval time =|^\[GIN\].*POST")

_LOAD = re.compile(r'msg="starting llama-server".* -c (\d+)')
_LOAD_MODEL = re.compile(r"--model (\S+)")
_LOAD_KV = re.compile(r"--cache-type-k (\S+)")
_LOAD_THREADS = re.compile(r" -t (\d+)")
_LOADED = re.compile(r"llama-server started in ([\d.]+) seconds")
_RELOADING = re.compile(r'msg="reloading model" reason="([^"]*)"')
_LAYERS = re.compile(r"offloaded (\d+)/(\d+) layers")
_PROMPT_START = re.compile(r"new prompt, .*task\.n_tokens = (\d+)")
_PROMPT_DONE = re.compile(r"prompt eval time =\s*([\d.]+) ms /\s*(\d+) tokens")
_REPLY_DONE = re.compile(r"\beval time =\s*([\d.]+) ms /\s*(\d+) tokens")
_ACCESS = re.compile(r'^\[GIN\][^|]*\|\s*(\d+)\s*\|\s*(\S+)\s*\|\s*(\S*)\s*\|\s*POST\s+"([^"?]+)')
_GO_DURATION = re.compile(r"([\d.]+)(h|ms|m|s|µs|us|ns)")
_GO_UNITS = {"h": 3_600_000, "m": 60_000, "s": 1000, "ms": 1, "µs": 0.001, "us": 0.001, "ns": 0.000001}

INFERENCE_PATHS = ("/api/chat", "/api/generate", "/v1/messages", "/v1/chat/completions", "/v1/completions",
                   "/v1/responses")


@dataclass
class ModelLoad:
    """One start of the model in Ollama, with the settings it started with."""
    ts: float
    model: str = ""
    context: int = 0
    kv: str = "f16"
    threads: int | None = None
    layers_on_gpu: int | None = None
    layers: int | None = None
    load_ms: int = 0
    reason: str = ""  # Ollama's reason for replacing a loaded model; empty after an unload

    def config(self) -> dict[str, Any]:
        return {"model": self.model, "context": self.context, "kv": self.kv, "threads": self.threads,
                "layers_on_gpu": self.layers_on_gpu, "layers": self.layers}


@dataclass
class LocalCall:
    """One model call as Ollama saw it. Times in ms."""
    end: float = 0.0
    client: str = ""
    path: str = ""
    status: int = 0
    total_ms: int = 0
    queue_ms: int = 0   # waited for another call to finish
    load_ms: int = 0    # waited for the model to load
    prompt_ms: int = 0
    reply_ms: int = 0
    prompt_tokens: int | None = None      # whole prompt
    new_prompt_tokens: int | None = None  # the part that was not cached
    reply_tokens: int | None = None
    config: dict[str, Any] = field(default_factory=dict)

    @property
    def direct(self) -> bool:
        """From another machine, so not through the router."""
        return self.client not in LOCAL_CLIENTS


def go_duration_ms(text: str) -> float:
    """Go's duration format: 1m2.5s, 340.2ms, 12µs."""
    return sum(float(number) * _GO_UNITS[unit] for number, unit in _GO_DURATION.findall(text))


def parse_ollama_log(entries: list[tuple[float, str]], model_names: dict[str, str] | None = None
                     ) -> tuple[list[LocalCall], list[ModelLoad]]:
    """Calls and model loads from (time, line) pairs, oldest first. Calls run
    one at a time (OLLAMA_NUM_PARALLEL=1), so lines belong to the newest call."""
    calls: list[LocalCall] = []
    loads: list[ModelLoad] = []
    call: LocalCall | None = None
    prompt_started = 0.0
    reload_reason = ""
    for ts, line in entries:
        if match := _LOAD.search(line):
            path = _LOAD_MODEL.search(line)
            blob = Path(path.group(1).strip('"')).name if path else ""
            kv, threads = _LOAD_KV.search(line), _LOAD_THREADS.search(line)
            loads.append(ModelLoad(ts, model=(model_names or {}).get(blob, blob[:19]), context=int(match.group(1)),
                                   kv=kv.group(1) if kv else "f16", threads=int(threads.group(1)) if threads else None,
                                   reason=reload_reason))
            reload_reason = ""
        elif match := _RELOADING.search(line):
            reload_reason = match.group(1)
        elif (match := _LOADED.search(line)) and loads:
            loads[-1].load_ms = int(float(match.group(1)) * 1000)
        elif (match := _LAYERS.search(line)) and loads:
            loads[-1].layers_on_gpu, loads[-1].layers = int(match.group(1)), int(match.group(2))
        elif match := _PROMPT_START.search(line):
            call = LocalCall(prompt_tokens=int(match.group(1)))
            prompt_started = ts
        elif match := _PROMPT_DONE.search(line):
            call = call or LocalCall()
            call.prompt_ms, call.new_prompt_tokens = int(float(match.group(1))), int(match.group(2))
        elif (match := _REPLY_DONE.search(line)) and call:
            call.reply_ms, call.reply_tokens = int(float(match.group(1))), int(match.group(2))
        elif (match := _ACCESS.search(line)) and match.group(4) in INFERENCE_PATHS:
            # No timings at all: the call was refused or cancelled before the model ran.
            call = call or LocalCall()
            call.end, call.status, call.client, call.path = ts, int(match.group(1)), match.group(3), match.group(4)
            call.total_ms = int(go_duration_ms(match.group(2)))
            arrived = ts - call.total_ms / 1000
            if prompt_started:
                waited = max(0, int((prompt_started - arrived) * 1000))
                own_loads = sum(l.load_ms for l in loads if arrived - 0.5 <= l.ts <= prompt_started)
                call.load_ms = min(waited, own_loads)
                call.queue_ms = waited - call.load_ms
            call.config = loads[-1].config() if loads else {}
            calls.append(call)
            call, prompt_started = None, 0.0
    return calls, loads


# ---------- reading the sources ----------

def _journal(*args: str) -> list[tuple[float, str]]:
    try:
        out = subprocess.run(["journalctl", "-u", OLLAMA_UNIT, "-o", "json", "--no-pager",
                              "--output-fields=MESSAGE", *args],
                             capture_output=True, text=True, timeout=60, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    entries = []
    for line in out.splitlines():
        try:
            record = json.loads(line)
            message = record.get("MESSAGE") or ""
            if isinstance(message, list):  # journald stores non-UTF-8 text as bytes
                message = bytes(message).decode("utf-8", "replace")
            entries.append((int(record["__REALTIME_TIMESTAMP"]) / 1_000_000, message))
        except (ValueError, KeyError, TypeError):
            continue
    return entries


def read_ollama_log(since: float) -> list[tuple[float, str]]:
    entries = _journal("--since", f"@{int(since)}", "--grep", _LOG_FILTER)
    # The settings of a model that was loaded before the range began.
    before = _journal("--until", f"@{int(since)}", "--grep", "starting llama-server|offloaded .* layers", "-n", "2")
    return before + entries


def model_names(paths: Paths) -> dict[str, str]:
    """Blob file name -> model tag. Base models win over the coordinator built from them."""
    root = paths.var / "ollama" / "models" / "manifests"
    names: dict[str, str] = {}
    try:
        manifests = [f for f in root.rglob("*") if f.is_file()]
    except OSError:
        return names
    for file in manifests:
        name = f"{file.parent.name}:{file.name}"
        try:
            layers = json.loads(file.read_text()).get("layers") or []
        except (OSError, ValueError):
            continue
        for layer in layers:
            blob = str(layer.get("digest", "")).replace(":", "-")
            if layer.get("mediaType", "").endswith("image.model") and (
                    blob not in names or names[blob].startswith("thoth-coordinator")):
                names[blob] = name
    return names


def read_requests(requests_file: Path, since: float) -> list[dict[str, Any]]:
    """Finished router requests with their speed columns, oldest first."""
    if not requests_file.exists():
        return []
    columns = ("id", "ts", "end_ts", "client", "alias", "provider", "model", "outcome", "input_tokens",
               "output_tokens", "first_ms", "visible_ms", "cached_tokens", "ahead", "perf")
    try:
        db = sqlite3.connect(f"file:{requests_file}?mode=ro", uri=True, timeout=5)
        try:
            rows = db.execute(f"SELECT {', '.join(columns)} FROM requests WHERE ts >= ? AND end_ts IS NOT NULL"
                              " ORDER BY id", (since,)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:  # e.g. the router has not added the speed columns yet
        return []
    requests = [dict(zip(columns, row)) for row in rows]
    for request in requests:
        request["perf"] = json.loads(request["perf"]) if request["perf"] else {}
    return requests


def match_call(request: dict[str, Any], calls: list[LocalCall]) -> LocalCall | None:
    """Ollama's record of a router request: it ended at the same moment, with the same reply length."""
    first = bisect.bisect_left(calls, request["end_ts"] - 3, key=lambda c: c.end)
    last = bisect.bisect_right(calls, request["end_ts"] + 3, key=lambda c: c.end)
    near = [c for c in calls[first:last] if not c.direct]
    same_length = [c for c in near if request.get("output_tokens") and c.reply_tokens == request["output_tokens"]]
    return min(same_length or near, key=lambda c: abs(c.end - request["end_ts"]), default=None)


# ---------- statistics ----------

def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 1) if values else None


def _per_second(tokens: int | None, ms: float | None) -> float | None:
    # Under a quarter second a rate says more about timer precision than speed.
    return round(tokens * 1000 / ms, 1) if tokens and ms and ms >= 250 else None


def call_view(call: LocalCall) -> dict[str, Any]:
    known = call.prompt_tokens is not None and call.new_prompt_tokens is not None
    return dict(asdict(call), direct=call.direct,
                cached_tokens=max(0, call.prompt_tokens - call.new_prompt_tokens) if known else None,
                prompt_tokens_per_s=_per_second(call.new_prompt_tokens, call.prompt_ms),
                reply_tokens_per_s=_per_second(call.reply_tokens, call.reply_ms))


def reply_speed(request: dict[str, Any], call: LocalCall | None) -> float | None:
    """Tokens per second while the reply was written. Without Ollama's own
    timing this counts from the first token, which streams alone have."""
    if call is not None:
        return _per_second(call.reply_tokens, call.reply_ms)
    if request.get("provider") == "ollama" or not request.get("first_ms"):
        return None  # Ollama holds a tool call back until it is complete, so the first token comes late
    writing_ms = (request["end_ts"] - request["ts"]) * 1000 - request["first_ms"]
    return _per_second(request["output_tokens"], writing_ms)


def match_calls(requests: list[dict[str, Any]], calls: list[LocalCall]) -> dict[int, LocalCall]:
    """Router request id -> Ollama's record, for the local requests that have one."""
    found = {r["id"]: match_call(r, calls) for r in requests if r["provider"] == "ollama"}
    return {request_id: call for request_id, call in found.items() if call}


def by_model(requests: list[dict[str, Any]], matched: dict[int, LocalCall]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for request in requests:
        if request["outcome"] in ("ok", "cut-off", "client-limit") and request["provider"]:
            groups.setdefault((request["provider"], request["model"] or ""), []).append(request)
    rows = []
    for (provider, model), items in groups.items():
        speeds = [reply_speed(r, matched.get(r["id"])) for r in items]
        durations = sorted(r["end_ts"] - r["ts"] for r in items)
        rows.append({"provider": provider, "model": model, "requests": len(items),
                     "first_word_s": _median([r["visible_ms"] / 1000 for r in items if r["visible_ms"]]),
                     "total_s": _median(durations), "slowest_s": round(durations[-1], 1),
                     "reply_tokens_per_s": _median([s for s in speeds if s])})
    return sorted(rows, key=lambda r: r["requests"], reverse=True)


def by_config(calls: list[LocalCall]) -> list[dict[str, Any]]:
    """Local speed per set of Ollama settings, so a changed setting can be compared with the old one."""
    groups: dict[str, list[LocalCall]] = {}
    for call in calls:
        if call.config and call.reply_tokens:
            groups.setdefault(json.dumps(call.config, sort_keys=True), []).append(call)
    rows = []
    for key, items in groups.items():
        views = [call_view(c) for c in items]
        rows.append(dict(json.loads(key), calls=len(items), last_used=max(c.end for c in items),
                         prompt_tokens=_median([v["prompt_tokens"] for v in views if v["prompt_tokens"]]),
                         prompt_tokens_per_s=_median([v["prompt_tokens_per_s"] for v in views if v["prompt_tokens_per_s"]]),
                         reply_tokens_per_s=_median([v["reply_tokens_per_s"] for v in views if v["reply_tokens_per_s"]])))
    return sorted(rows, key=lambda r: r["last_used"], reverse=True)


def time_split(calls: list[LocalCall]) -> dict[str, int]:
    split = {name: sum(getattr(c, name) for c in calls) for name in ("queue_ms", "load_ms", "prompt_ms", "reply_ms")}
    split["total_ms"] = sum(c.total_ms for c in calls)
    return split


# ---------- findings ----------

SLOW_REPLY_TOKENS_PER_S = 15   # a 9B model fully on a 12 GB card is well above this
HOT_GPU_CELSIUS = 83           # where consumer NVIDIA cards start to lower their clock
SHARE_WORTH_NAMING = 0.15


def _seconds(ms: float) -> str:
    return f"{ms / 1000:.0f} s" if ms < 120_000 else f"{ms / 60_000:.0f} min"


def findings(calls: list[LocalCall], loads: list[ModelLoad], requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Likely causes of slow local replies, costliest first. Each has the
    evidence, what to change, and the time it took in the range."""
    if not calls:
        return []
    found: list[dict[str, Any]] = []

    def add(cause: str, evidence: str, fix: str, cost_ms: float) -> None:
        found.append({"cause": cause, "evidence": evidence, "fix": fix, "cost_ms": int(cost_ms)})

    split = time_split(calls)
    total = max(1, split["total_ms"])
    views = [call_view(c) for c in calls]
    machine = [r["perf"] for r in requests if r["provider"] == "ollama" and r["perf"]]
    newest = loads[-1] if loads else None

    if newest and newest.layers and newest.layers_on_gpu is not None and newest.layers_on_gpu < newest.layers:
        add("Part of the model runs on the CPU",
            f"{newest.layers_on_gpu} of {newest.layers} layers are on the GPU, at {newest.context} tokens of context.",
            "Find a context that fits: `thoth ollama fit`. Or pick a smaller model: `thoth ollama model`.",
            split["prompt_ms"] + split["reply_ms"])

    # Ollama replaced a loaded model because a request asked for other settings.
    # Loads after a restart (thoth ollama fit) have no reason and don't count.
    switches = [(old, new) for old, new in zip(loads, loads[1:])
                if new.reason and (new.context, new.threads) != (old.context, old.threads)]
    if switches:
        contexts = ", ".join(str(c) for c in sorted({l.context for pair in switches for l in pair}))
        direct = sorted({c.client for c in calls if c.direct})
        add("The model reloads because apps ask for different settings",
            f"{len(switches)} reloads; context sizes used: {contexts}."
            + (f" Calls that skip the router came from {', '.join(direct)}." if direct else ""),
            "Point every app at the router, or give the app that calls Ollama directly the model `thoth-coordinator` "
            f"and the context size {max(l.context for pair in switches for l in pair)}.",
            sum(new.load_ms for _, new in switches))

    switched = {id(new) for _, new in switches}
    cold = [l for l in loads if l.load_ms and id(l) not in switched and l.ts >= calls[0].end - calls[0].total_ms / 1000 - 1]
    cold_ms = sum(l.load_ms for l in cold)
    if cold and cold_ms > SHARE_WORTH_NAMING * total:
        add("Requests wait for the model to load",
            f"{len(cold)} loads took {_seconds(cold_ms)}.",
            "Keep the model in GPU memory longer: `thoth ollama keep-alive 60m`, or `forever`.", cold_ms)

    if split["queue_ms"] > SHARE_WORTH_NAMING * total:
        waiting = sum(1 for c in calls if c.queue_ms > 1000)
        add("Requests wait in line", f"{waiting} of {len(calls)} calls waited for another one, {_seconds(split['queue_ms'])} in all. "
            "Ollama answers one request at a time here.",
            "Move side jobs (chat titles, tags, home automation, sub-agents) to an alias on a cloud provider.",
            split["queue_ms"])

    if split["prompt_ms"] > SHARE_WORTH_NAMING * total:
        known = [v for v in views if v["cached_tokens"] is not None]
        prompt_tokens = sum(v["prompt_tokens"] for v in known)
        cached_share = sum(v["cached_tokens"] for v in known) / prompt_tokens if prompt_tokens else None
        average = prompt_tokens // len(known) if known else 0
        if cached_share is not None and cached_share < 0.5:
            add("Prompts are read again from the start",
                f"Only {cached_share:.0%} of prompt tokens came from the cache; the average prompt is {average} tokens.",
                "Different apps taking turns push each other's prompt out of the cache. Keep one app on the local model, "
                "and shorten tool lists and system prompts that change on every call.", split["prompt_ms"])
        else:
            add("Reading long prompts takes the time", f"The average prompt is {average} tokens.",
                "Start a new session sooner, use `/compact`, or turn off MCP servers you don't need: "
                "their tool lists are part of every prompt.", split["prompt_ms"])

    speed = _median([v["reply_tokens_per_s"] for v in views if v["reply_tokens_per_s"]])
    if speed and speed < SLOW_REPLY_TOKENS_PER_S:
        add("The model writes slowly", f"The median is {speed} tokens per second.",
            "Try a smaller model: `thoth ollama model`. If the GPU is also below full use, look for another program on it.",
            split["reply_ms"])
    elif split["reply_ms"] > 0.5 * total:
        lengths = [c.reply_tokens for c in calls if c.reply_tokens]
        add("Long replies take the time",
            f"Replies average {sum(lengths) // max(1, len(lengths))} tokens"
            + (f" at {speed} tokens per second" if speed else "") + ". Hidden thinking counts too.",
            "Turn thinking off in apps that need quick answers, such as Home Assistant.", split["reply_ms"])

    if machine:
        hottest = max((m.get("gpu_temp") or 0 for m in machine), default=0)
        if hottest >= HOT_GPU_CELSIUS:
            add("The GPU gets hot and slows down", f"It reached {hottest} °C.", "Check the airflow and fans of the host.", 0)
        swap = max((m.get("swap_used_mb") or 0 for m in machine), default=0)
        free = min((m["ram_free_mb"] for m in machine if m.get("ram_free_mb") is not None), default=None)
        if free is not None and free < 1024 and swap > 512:
            add("The container is short of memory", f"Free memory fell to {free} MB with {swap} MB in swap.",
                "Give the LXC more memory. Ollama also keeps earlier prompts in RAM, up to 8 GB.", 0)
    return sorted(found, key=lambda f: f["cost_ms"], reverse=True)


# ---------- views ----------

def report(paths: Paths, range_name: str = "24h", now: float | None = None) -> dict[str, Any]:
    if range_name not in RANGES:
        raise ValueError("unknown range")
    since = (now or time.time()) - RANGES[range_name]
    calls, loads = parse_ollama_log(read_ollama_log(since), model_names(paths))
    requests = read_requests(paths.requests_file, since)
    matched = match_calls(requests, calls)
    request_ids = {id(call): request_id for request_id, call in matched.items()}
    return {
        "range": range_name,
        "findings": findings(calls, loads, requests),
        "models": by_model(requests, matched),
        "local": {"calls": len(calls), "direct_calls": sum(c.direct for c in calls), "time": time_split(calls),
                  "configs": by_config(calls), "loads": [asdict(l) for l in loads if l.ts >= since],
                  "recent": [dict(call_view(c), request=request_ids.get(id(c)))
                             for c in reversed(calls[-MAX_CALLS_RETURNED:])]},
    }


def request_speeds(paths: Paths, since: float) -> dict[int, float]:
    """Reply tokens per second of each router request since a time, where known."""
    requests = read_requests(paths.requests_file, since)
    local = any(r["provider"] == "ollama" for r in requests)
    calls = parse_ollama_log(read_ollama_log(since))[0] if local else []
    matched = match_calls(requests, calls)
    speeds = {r["id"]: reply_speed(r, matched.get(r["id"])) for r in requests}
    return {request_id: speed for request_id, speed in speeds.items() if speed}


def request_detail(paths: Paths, request_id: int) -> dict[str, Any] | None:
    """Ollama's timing of one router request; None when it wasn't local or the journal no longer has it."""
    request = next((r for r in read_requests(paths.requests_file, 0) if r["id"] == request_id), None)
    if not request or request["provider"] != "ollama":
        return None
    calls, _ = parse_ollama_log(read_ollama_log(request["ts"] - 60), model_names(paths))
    call = match_call(request, calls)
    return call_view(call) if call else None


def as_text(data: dict[str, Any]) -> str:
    """The report for a terminal and for the debug report."""
    def show(value: Any, unit: str = "") -> str:
        return "?" if value is None else f"{value}{unit}"

    lines = [f"Local model, last {data['range']}: {data['local']['calls']} calls"
             f" ({data['local']['direct_calls']} from other machines, not through the router)"]
    split = data["local"]["time"]
    if data["local"]["calls"]:
        lines.append("Time spent: " + ", ".join(f"{label} {_seconds(split[key])}" for label, key in (
            ("waiting in line", "queue_ms"), ("loading the model", "load_ms"),
            ("reading prompts", "prompt_ms"), ("writing replies", "reply_ms"))))
    lines.append("\nLikely causes of slow replies:")
    for item in data["findings"]:
        lines += [f"- {item['cause']} ({_seconds(item['cost_ms'])})" if item["cost_ms"] else f"- {item['cause']}",
                  f"    {item['evidence']}", f"    Fix: {item['fix']}"]
    if not data["findings"]:
        lines.append("- none found")
    lines.append("\nSpeed per Ollama setting:")
    lines += [f"- {c['model'] or '?'}, context {c['context']}, KV cache {c['kv']}, {show(c['threads'])} CPU threads,"
              f" {show(c['layers_on_gpu'])}/{show(c['layers'])} layers on GPU: {c['calls']} calls,"
              f" prompt {show(c['prompt_tokens_per_s'])} tokens/s, reply {show(c['reply_tokens_per_s'])} tokens/s"
              for c in data["local"]["configs"]] or ["- no local calls"]
    lines.append("\nSpeed per model (through the router, medians):")
    lines += [f"- {m['provider']}/{m['model']}: {m['requests']} requests, first word {show(m['first_word_s'], ' s')},"
              f" total {show(m['total_s'], ' s')}, reply {show(m['reply_tokens_per_s'])} tokens/s"
              for m in data["models"]] or ["- no requests"]
    return "\n".join(lines)
