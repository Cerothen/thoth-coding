"""Request history: the router's light request log, stopping running
requests, Claude Code session trees and the stop hook."""

import asyncio
import gzip
import json
import os
import subprocess
import time
from pathlib import Path

import httpx
import pytest
import respx
import yaml
from fastapi.testclient import TestClient

from thoth_router.app import create_app
from thoth_router.config import Settings
from thoth_router.requestlog import ReplyCollector, RequestLog, newest_message
from thoth_router.agent import sessions

REPO = Path(__file__).resolve().parents[2]
ROUTES = {"default_alias": "sonnet", "aliases": {"sonnet": {"targets": [
    {"backend": "cliproxy", "model": "claude-sonnet-5-5", "provider": "claude"}]}}}
AUTH = {"x-api-key": "thk-test", "anthropic-version": "2023-06-01"}


@pytest.fixture
def client(tmp_path):
    routes = tmp_path / "routes.yaml"
    routes.write_text(yaml.safe_dump(ROUTES))
    keys = tmp_path / "keys"
    keys.write_text("claude-code thk-test\n")
    settings = Settings(etc_dir=tmp_path, var_dir=tmp_path, routes_file=routes, keys_file=keys,
                        ledger_file=tmp_path / "ledger.db", state_file=tmp_path / "state.json",
                        ollama_url="http://ollama.test", cliproxy_url="http://cliproxy.test", cliproxy_key="cpk")
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def sse(*events):
    return b"".join(b"event: x\ndata: " + json.dumps(e).encode() + b"\n\n" for e in events)


def test_newest_message_and_reply_collector():
    body = {"messages": [{"role": "user", "content": "first"}, {"role": "assistant", "content": "ok"},
                         {"role": "user", "content": [{"type": "tool_result", "content": "file list", "is_error": True},
                                                      {"type": "text", "text": "and now?"}]}]}
    assert newest_message("anthropic", body) == "[tool result, error] file list\nand now?"
    assert newest_message("openai", {"messages": [{"role": "tool", "content": "42"}]}) == "[tool result] 42"

    reply = ReplyCollector()
    stream = sse({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hello "}},
                 {"type": "content_block_start", "content_block": {"type": "tool_use", "name": "Read"}},
                 {"type": "content_block_delta", "delta": {"type": "input_json_delta", "partial_json": '{"f":1}'}})
    for i in range(0, len(stream), 7):  # split anywhere, as a network would
        reply.feed(stream[i:i + 7])
    assert reply.text == 'Hello \n[tool call Read] {"f":1}'

    openai = ReplyCollector()
    openai.feed(b'data: {"choices":[{"delta":{"content":"Hi"}}]}\n\ndata: [DONE]\n\n')
    assert openai.text == "Hi"


@respx.mock
def test_requests_are_logged_with_claude_code_session_and_agent(client):
    respx.post("http://cliproxy.test/v1/messages").mock(return_value=httpx.Response(200, json={
        "type": "message", "content": [{"type": "text", "text": "Done."}],
        "usage": {"input_tokens": 12, "output_tokens": 3}}))
    headers = dict(AUTH, **{"x-claude-code-session-id": "s1", "x-claude-code-agent-id": "a1",
                            "x-claude-code-agent-type": "Explore", "x-claude-code-request-class": "subagent"})
    response = client.post("/v1/messages", headers=headers,
                           json={"model": "sonnet", "messages": [{"role": "user", "content": "look around"}]})
    assert response.headers["request-id"].startswith("thoth-")
    log = client.app.state.router.requestlog
    [row] = log.list()
    assert (row["session"], row["agent"], row["agent_type"], row["outcome"]) == ("s1", "a1", "Explore", "ok")
    assert (row["input_tokens"], row["output_tokens"], row["provider"]) == (12, 3, "claude")
    full = log.get(row["id"])
    assert full["prompt"] == "look around" and "Done." in full["reply"]


def test_hub_request_endpoints_need_sign_in(client):
    assert client.get("/hub/api/requests").status_code in (401, 503)
    assert client.post("/hub/api/requests/stop", json={"id": 1}).status_code == 403  # no CSRF header


def test_stopping_a_stream_ends_it_with_an_error_event(tmp_path):
    from thoth_router.proxy import Forwarder
    from thoth_router.routing import Cooldowns, RouteTable
    from thoth_router.ledger import Ledger

    routes = tmp_path / "routes.yaml"
    routes.write_text(yaml.safe_dump(ROUTES))

    async def scenario():
        log = RequestLog(tmp_path / "requests.db")
        gate = asyncio.Event()

        async def slow_stream():
            yield sse({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "part"}})
            await gate.wait()  # the model "thinks" until stopped
            yield b"never sent"

        def handler(request):
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=slow_stream())

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            forwarder = Forwarder(RouteTable.load(routes, "http://ollama.test", "http://cliproxy.test"), Cooldowns(),
                                  Ledger(tmp_path / "ledger.db"), "cpk", http, requestlog=log)
            response = await forwarder.forward("anthropic", {"model": "sonnet", "stream": True, "messages": []},
                                               {"x-claude-code-session-id": "s9"}, "claude-code")
            chunks = []
            async for chunk in response.body_iterator:
                chunks.append(chunk)
                if len(chunks) == 1:
                    assert log.live()[0]["reply"] == "part"
                    assert log.cancel(session="s9", by="tester") == [log.live()[0]["id"]]
            await response.background()
            return log, b"".join(chunks)

    log, body = asyncio.run(scenario())
    assert b"Stopped from the Thoth Hub" in body and b"never sent" not in body
    assert log.list()[0]["outcome"] == "stopped" and not log.live()


def test_history_compresses_after_7_days_and_deletes_after_31(tmp_path):
    log = RequestLog(tmp_path / "requests.db")
    for age_days in (1, 10, 40):
        running = log.start("openai", "open-webui", {"model": "m", "messages": [{"role": "user", "content": f"q{age_days}"}]}, {})
        running.reply.feed_json(json.dumps({"choices": [{"message": {"content": f"a{age_days}"}}]}).encode())
        log.finish(running, alias="m", provider="p", model="m", status=200, outcome="ok",
                   input_tokens=1, output_tokens=1, escalated=False)
        log._db.execute("UPDATE requests SET ts = ? WHERE id = ?", (time.time() - age_days * 86400, running.id))
    log._db.commit()
    assert log.housekeeping(force=True) == {"deleted": 1, "compressed": 1}
    rows = {r["preview"]: r for r in log.list()}
    assert set(rows) == {"q1", ""}  # the compressed row has no plain preview left
    old = log.get([r for r in log.list() if r["preview"] == ""][0]["id"])
    assert (old["prompt"], old["reply"]) == ("q10", "a10")  # still readable
    # A restarted router closes rows it never finished.
    log.start("openai", "x", {"messages": []}, {})
    assert RequestLog(tmp_path / "requests.db").list()[0]["outcome"] == "interrupted"


def _write_jsonl(path: Path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))


def _session_files(root: Path):
    t = lambda s: f"2026-12-14T10:00:{s:02d}.000Z"
    main = root / "-home-coder-app" / "s1.jsonl"
    _write_jsonl(main, [
        {"type": "user", "timestamp": t(0), "cwd": "/home/coder/app", "message": {"role": "user", "content": "Fix the bug"}},
        {"type": "assistant", "timestamp": t(1), "requestId": "thoth-1", "message": {
            "id": "m1", "model": "thoth-coordinator", "usage": {"input_tokens": 100, "output_tokens": 10},
            "content": [{"type": "text", "text": "Delegating."},
                        {"type": "tool_use", "id": "tu1", "name": "Agent", "input": {
                            "subagent_type": "single-file-coder", "description": "fix it", "prompt": "Fix app.py line 3"}}]}},
        {"type": "assistant", "timestamp": t(1), "message": {"id": "m1", "model": "thoth-coordinator",
                                                            "usage": {"input_tokens": 100, "output_tokens": 10}, "content": []}},
        {"type": "user", "timestamp": t(9), "toolUseResult": {"agentId": "ag1", "totalTokens": 50, "totalToolUseCount": 1},
         "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tu1",
                                                  "content": [{"type": "text", "text": "Fixed."}]}]}},
        {"type": "user", "timestamp": t(10), "message": {"role": "user", "content": "<system-reminder>x</system-reminder>"}},
    ])
    _write_jsonl(root / "-home-coder-app" / "s1" / "subagents" / "agent-ag1.jsonl", [
        {"type": "user", "timestamp": t(2), "isSidechain": True, "message": {"role": "user", "content": "Fix app.py line 3"}},
        {"type": "assistant", "timestamp": t(3), "message": {"id": "m2", "model": "claude-sonnet-5-5",
         "usage": {"input_tokens": 40, "output_tokens": 5},
         "content": [{"type": "tool_use", "id": "tu2", "name": "Edit", "input": {"file_path": "app.py"}}]}},
        {"type": "user", "timestamp": t(4), "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "tu2", "content": "ok"}]}},
    ])
    return main


def test_session_tree_nests_sub_agents_with_router_providers(thoth_dirs, tmp_path, monkeypatch):
    root = tmp_path / "projects"
    monkeypatch.setattr(sessions, "projects_dir", lambda paths: root)
    _session_files(root)
    log = RequestLog(thoth_dirs.requests_file)
    for agent, provider in ((None, "ollama"), ("ag1", "claude")):
        running = log.start("anthropic", "claude-code", {"messages": []},
                            {"x-claude-code-session-id": "s1", **({"x-claude-code-agent-id": agent} if agent else {})})
        log.finish(running, alias="a", provider=provider, model="m", status=200, outcome="ok",
                   input_tokens=7, output_tokens=2, escalated=False)

    [listed] = sessions.list_sessions(thoth_dirs)
    assert (listed["id"], listed["title"], listed["subagents"]) == ("s1", "Fix the bug", 1)

    tree = sessions.tree(thoth_dirs, "s1")
    kinds = [e["kind"] for e in tree["events"]]
    assert kinds == ["prompt", "text", "agent"]  # the system reminder is not a prompt
    assert tree["tokens"] == {"input": 100, "output": 10}  # one reply, counted once
    assert list(tree["router"]["providers"]) == ["ollama/m"]
    agent = tree["events"][2]
    assert (agent["agent_id"], agent["output"], agent["totalToolUseCount"]) == ("ag1", "Fixed.", 1)
    assert agent["done"] - agent["ts"] == 8  # invoked at :01, merged back at :09
    assert [e["name"] for e in agent["events"] if e["kind"] == "tool"] == ["Edit"]
    assert agent["models"] == ["claude-sonnet-5-5"] and list(agent["router"]["providers"]) == ["claude/m"]

    with pytest.raises(sessions.SessionError):
        sessions.tree(thoth_dirs, "../etc")


def test_transcripts_gzip_after_7_days_still_read_and_delete_after_31(thoth_dirs, tmp_path, monkeypatch):
    root = tmp_path / "projects"
    monkeypatch.setattr(sessions, "projects_dir", lambda paths: root)
    main = _session_files(root)
    old = root / "-home-coder-app" / "s0.jsonl"
    _write_jsonl(old, [{"type": "user", "message": {"content": "ancient"}}])
    week_ago, month_ago = time.time() - 8 * 86400, time.time() - 32 * 86400
    os.utime(main, (week_ago, week_ago))
    os.utime(old, (month_ago, month_ago))
    counts = sessions.housekeeping(thoth_dirs)
    assert counts == {"compressed": 1, "deleted": 1}
    assert not main.exists() and gzip.open(str(main) + ".gz").read()
    assert sessions.tree(thoth_dirs, "s1")["compressed"] is True
    assert [e["kind"] for e in sessions.tree(thoth_dirs, "s1")["events"]] == ["prompt", "text", "agent"]


def test_stop_hook_stops_sub_agent_or_session_until_the_next_prompt(thoth_dirs, tmp_path):
    hook = REPO / "templates" / "claude" / "hub-stop-guard.sh"
    home = tmp_path / "home-dev"
    home.mkdir()
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "THOTH_STOP_DIR": str(sessions.stop_dir(thoth_dirs))}

    def run(event, agent=None):
        payload = {"hook_event_name": event, "session_id": "s1", "tool_name": "Bash", **({"agent_id": agent} if agent else {})}
        out = subprocess.run(["bash", str(hook)], input=json.dumps(payload), capture_output=True, text=True,
                             env=env, check=True).stdout
        return json.loads(out) if out.strip() else None

    run("UserPromptSubmit")
    assert run("PreToolUse", "ag1") is None
    time.sleep(1.1)  # file times must differ from the prompt marker
    sessions.request_stop(thoth_dirs, "s1", "ag1")
    assert run("PreToolUse", "ag1")["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert run("PreToolUse", "ag2") is None  # other sub-agents carry on
    assert run("PreToolUse") is None
    sessions.request_stop(thoth_dirs, "s1")
    assert run("PreToolUse")["continue"] is False
    assert sessions.stop_flags(thoth_dirs, "s1") == {"", "ag1"}
    time.sleep(1.1)
    run("UserPromptSubmit")  # a new prompt starts clean
    assert run("PreToolUse") is None and run("PreToolUse", "ag1") is None
    with pytest.raises(sessions.SessionError):
        sessions.request_stop(thoth_dirs, "s1/../x")


def test_tool_calls_are_counted_per_tool_and_mcp_server_with_failures(tmp_path):
    log = RequestLog(tmp_path / "requests.db")
    first = log.start("anthropic", "claude-code", {"messages": [{"role": "user", "content": "go"}]},
                      {"x-claude-code-session-id": "s1"})
    first.reply.feed(sse(
        {"type": "content_block_start", "content_block": {"type": "tool_use", "id": "t1", "name": "mcp__github__list_issues"}},
        {"type": "content_block_start", "content_block": {"type": "tool_use", "id": "t2", "name": "Bash"}}))
    log.finish(first, alias="a", provider="p", model="m", status=200, outcome="ok",
               input_tokens=1, output_tokens=1, escalated=False)
    assert log.list()[0]["tools"] == "mcp__github__list_issues,Bash"
    # The next request carries the results; Bash failed.
    second = log.start("anthropic", "claude-code", {"messages": [{"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": "[3 issues]"},
        {"type": "tool_result", "tool_use_id": "t2", "content": "boom", "is_error": True}]}]}, {})
    log.finish(second, alias="a", provider="p", model="m", status=200, outcome="ok",
               input_tokens=1, output_tokens=1, escalated=False)
    by_tool = {r["name"]: r for r in log.tool_usage("tool")["rows"]}
    assert by_tool["Bash"]["failed"] == 1 and by_tool["Bash"]["server"] == "built-in / app"
    assert by_tool["mcp__github__list_issues"]["failed"] == 0 and by_tool["mcp__github__list_issues"]["with_result"] == 1
    assert [r["name"] for r in log.tool_usage("server")["rows"]] in (["github", "built-in / app"], ["built-in / app", "github"])
    # OpenAI-style calls (Open WebUI) are counted too, without a failure flag.
    third = log.start("openai", "open-webui", {"messages": [{"role": "user", "content": "x"}]}, {})
    third.reply.feed(b'data: {"choices":[{"delta":{"tool_calls":[{"id":"c1","function":{"name":"fetch","arguments":"{}"}}]}}]}\n\n')
    log.finish(third, alias="a", provider="p", model="m", status=200, outcome="ok",
               input_tokens=1, output_tokens=1, escalated=False)
    assert {r["name"]: r["clients"] for r in log.tool_usage("tool")["rows"]}["fetch"] == ["open-webui"]
