"""Request speed: Ollama's log, the router's own timing and the findings."""

import json

import httpx
import pytest
import respx
import yaml
from fastapi.testclient import TestClient

from thoth_router import resources
from thoth_router.admin import performance
from thoth_router.app import create_app
from thoth_router.config import Settings
from thoth_router.requestlog import RequestLog

MODEL = "/var/lib/thoth/ollama/models/blobs/sha256-abc"
SLOT = "slot print_timing: id  0 | task 7 | "


def load(ts, context, seconds, reason=""):
    lines = [(ts, f'time=x level=INFO source=sched.go:307 msg="reloading model" reason="{reason}" runner=y')] if reason else []
    return lines + [
        (ts, 'time=x level=INFO source=llama_server.go:494 msg="starting llama-server" cmd="/opt/llama-server --model '
             f'{MODEL} --port 4001 --host 127.0.0.1 --no-webui --offline -c {context} -np 1 --log-verbosity 4 '
             '--cache-type-k q8_0 --cache-type-v q8_0 -t 8"'),
        (ts + seconds / 2, "load_tensors: offloaded 33/33 layers to GPU"),
        (ts + seconds, f'time=x level=INFO source=llama_server.go:1467 msg="llama-server started in {seconds:.2f} seconds"')]


def call(start, waited, prompt, new, prompt_ms, reply, reply_ms, client="127.0.0.1", path="/v1/messages"):
    """The log lines of one call that arrived at `start`."""
    begun = start + waited
    end = begun + (prompt_ms + reply_ms) / 1000
    total = end - start
    duration = f"{int(total // 60)}m{total % 60:.3f}s" if total >= 60 else f"{total:.6f}s"
    return [
        (begun, f"slot update_slots: id  0 | task 7 | new prompt, n_ctx_slot = 65536, n_keep = 0, task.n_tokens = {prompt}"),
        (end, f"{SLOT}prompt eval time = {prompt_ms:10.2f} ms / {new:5d} tokens (    1.00 ms per token,  1000.00 tokens per second)"),
        (end, f"{SLOT}       eval time = {reply_ms:10.2f} ms / {reply:5d} tokens (   25.00 ms per token,    40.00 tokens per second)"),
        (end, f'[GIN] 2026/12/31 - 17:00:00 | 200 |  {duration} |  {client} | POST     "{path}"')]


def test_ollama_log_is_split_into_waiting_loading_prompt_and_reply():
    log = (load(1000, 65536, 4) + call(999.5, 5, 20000, 20000, 20000, 400, 10000)
           + call(1035, 2, 21000, 1000, 1000, 80, 2000))
    calls, loads = performance.parse_ollama_log(log, {"sha256-abc": "qwen3.5:9b"})
    first, second = [performance.call_view(c) for c in calls]
    assert (loads[0].context, loads[0].kv, loads[0].threads, loads[0].layers_on_gpu) == (65536, "q8_0", 8, 33)
    assert (first["load_ms"], first["prompt_ms"], first["reply_ms"]) == (4000, 20000, 10000)
    assert first["queue_ms"] == pytest.approx(1000, abs=5)
    assert (first["cached_tokens"], first["prompt_tokens_per_s"], first["reply_tokens_per_s"]) == (0, 1000.0, 40.0)
    assert (second["cached_tokens"], second["load_ms"]) == (20000, 0)
    assert second["queue_ms"] == pytest.approx(2000, abs=5)
    assert first["config"]["model"] == "qwen3.5:9b"


def test_cancelled_call_does_not_borrow_the_next_calls_numbers():
    log = load(1000, 65536, 1) + [
        (1010, "slot update_slots: id  0 | task 7 | new prompt, n_ctx_slot = 65536, n_keep = 0, task.n_tokens = 500"),
        (1012, '[GIN] 2026/12/31 - 17:00:00 | 499 |  2.0s |  127.0.0.1 | POST     "/v1/messages"')]
    calls, _ = performance.parse_ollama_log(log + call(1020, 0, 100, 100, 500, 40, 1000))
    assert [(c.status, c.reply_tokens) for c in calls] == [(499, None), (200, 40)]


def test_go_durations():
    assert performance.go_duration_ms("1m2.5s") == 62500
    assert performance.go_duration_ms("340.2ms") == pytest.approx(340.2)
    assert performance.go_duration_ms("12µs") == pytest.approx(0.012)


def test_an_app_with_another_context_size_is_named_as_the_cause():
    log = (load(1000, 65536, 5) + call(1000, 5, 9000, 9000, 9000, 40, 1000)
           + load(1020, 8192, 6, "runner options changed") + call(1020, 6, 3000, 3000, 2000, 40, 1000, "192.168.1.9", "/api/chat")
           + load(1040, 65536, 7, "runner options changed") + call(1040, 7, 9100, 9100, 9000, 40, 1000))
    calls, loads = performance.parse_ollama_log(log)
    found = {f["cause"]: f for f in performance.findings(calls, loads, [])}
    reloads = found["The model reloads because apps ask for different settings"]
    assert "192.168.1.9" in reloads["evidence"] and "8192, 65536" in reloads["evidence"]
    assert "65536" in reloads["fix"] and reloads["cost_ms"] == 13000
    assert "Prompts are read again from the start" in found
    assert [c["context"] for c in performance.by_config(calls)] == [65536, 8192]


def test_model_on_the_cpu_queue_and_heat_are_found():
    log = [(ts, line.replace("33/33", "20/33")) for ts, line in load(1000, 131072, 1)]
    log += call(1001, 0, 100, 100, 1000, 50, 10000) + call(1001, 11, 100, 100, 1000, 50, 10000)
    calls, loads = performance.parse_ollama_log(log)
    hot = [{"provider": "ollama", "perf": {"gpu_temp": 86, "ram_free_mb": 300, "swap_used_mb": 2000}}]
    causes = [f["cause"] for f in performance.findings(calls, loads, hot)]
    assert causes[0] == "Part of the model runs on the CPU"
    assert {"Requests wait in line", "The model writes slowly", "The GPU gets hot and slows down",
            "The container is short of memory"} <= set(causes)


def test_no_calls_is_a_readable_report(thoth_dirs, monkeypatch):
    monkeypatch.setattr(performance, "read_ollama_log", lambda since: [])
    text = performance.as_text(performance.report(thoth_dirs))
    assert "0 calls" in text and "none found" in text


def test_resource_summary_keeps_averages_and_worst_cases():
    summary = resources.summarize([
        {"ts": 1, "gpu_util": 90, "gpu_temp": 70, "ram_free_mb": 4000, "model_gpu_pct": 100, "context": 65536},
        {"ts": 3, "gpu_util": 50, "gpu_temp": 80, "ram_free_mb": 3000, "model_gpu_pct": 100, "context": 65536}])
    assert summary == {"samples": 2, "gpu_util": 70, "gpu_temp": 80, "ram_free_mb": 3000, "model_gpu_pct": 100,
                       "context": 65536}
    assert resources.summarize([]) == {}


def test_old_history_database_gains_the_speed_columns(tmp_path):
    import sqlite3
    path = tmp_path / "requests.db"
    log = RequestLog(path)
    log._db.close()
    db = sqlite3.connect(path)
    for column in ("first_ms", "visible_ms", "cached_tokens", "ahead", "perf"):
        db.execute(f"ALTER TABLE requests DROP COLUMN {column}")
    db.commit()
    db.close()
    assert performance.read_requests(path, 0) == []  # read before the router upgraded it
    assert RequestLog(path).list() == []


@respx.mock
def test_local_stream_records_speed_and_stops_sampling(tmp_path, monkeypatch):
    monkeypatch.setattr(resources, "read_gpu", lambda: {"gpu_util": 95.0, "gpu_temp": 71.0})
    respx.get("http://ollama.test/api/ps").mock(return_value=httpx.Response(200, json={
        "models": [{"name": "thoth-coordinator", "size": 100, "size_vram": 80, "context_length": 65536}]}))
    events = [{"type": "message_start", "message": {"usage": {"input_tokens": 0, "output_tokens": 0}}},
              {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "hm"}},
              {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hi"}},
              {"type": "message_delta", "delta": {"stop_reason": "end_turn"},
               "usage": {"input_tokens": 50, "cache_read_input_tokens": 950, "output_tokens": 9}}]
    body = b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events)
    respx.post("http://ollama.test/v1/messages").mock(return_value=httpx.Response(200, content=body))
    routes, keys = tmp_path / "routes.yaml", tmp_path / "keys"
    routes.write_text(yaml.safe_dump({"default_alias": "local", "aliases": {"local": {"targets": [
        {"backend": "ollama", "model": "thoth-coordinator", "provider": "ollama"}]}}}))
    keys.write_text("claude-code thk-test\n")
    settings = Settings(etc_dir=tmp_path, var_dir=tmp_path, routes_file=routes, keys_file=keys,
                        ledger_file=tmp_path / "ledger.db", state_file=tmp_path / "state.json",
                        ollama_url="http://ollama.test", cliproxy_url="http://cliproxy.test", cliproxy_key="k")
    with TestClient(create_app(settings)) as client:
        state = client.app.state.router
        # The fake reply is instant; a sample taken "earlier" stands in for one during it.
        state.sampler._samples.append({"ts": 9e12, "gpu_util": 95.0, "model_gpu_pct": 80.0})
        client.post("/v1/messages", headers={"x-api-key": "thk-test"},
                    json={"model": "local", "stream": True, "messages": [{"role": "user", "content": "hi"}]})
        [row] = state.requestlog.list()
        assert state.sampler.active == 0
    assert row["cached_tokens"] == 950 and row["ahead"] == 0
    assert 0 <= row["first_ms"] <= row["visible_ms"]
    assert json.loads(row["perf"])["model_gpu_pct"] == 80


def test_report_links_local_calls_to_router_requests_and_speeds(thoth_dirs, monkeypatch):
    log = RequestLog(thoth_dirs.requests_file)
    running = log.start("anthropic", "claude-code", {"model": "local", "messages": []}, {})
    log.finish(running, alias="local", provider="ollama", model="thoth-coordinator", status=200, outcome="ok",
               input_tokens=100, output_tokens=40, escalated=False)
    [row] = log.list()
    end = row["end_ts"]
    entries = load(end - 60, 65536, 1) + call(end - 40, 0, 100, 100, 500, 80, 2000, "192.168.1.9", "/api/chat") \
        + call(end - 1.5, 0, 100, 100, 500, 40, 1000)
    monkeypatch.setattr(performance, "read_ollama_log", lambda since: entries)
    recent = performance.report(thoth_dirs, "1h")["local"]["recent"]
    assert [(c["request"], c["direct"]) for c in recent] == [(row["id"], False), (None, True)]
    assert performance.request_speeds(thoth_dirs, end - 100) == {row["id"]: 40.0}
    assert performance.request_detail(thoth_dirs, row["id"])["reply_ms"] == 1000
