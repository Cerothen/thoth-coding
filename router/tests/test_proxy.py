import json

import httpx
import pytest
import respx
import yaml
from fastapi.testclient import TestClient

from thoth_router.app import create_app
from thoth_router.config import Settings

ROUTES = {
    "default_alias": "thoth-coordinator",
    "aliases": {
        "thoth-coordinator": {"description": "local", "escalate_to": "sonnet",
                              "targets": [{"backend": "ollama", "model": "thoth-coordinator", "provider": "ollama"}]},
        "sonnet": {"description": "coder", "targets": [
            {"backend": "cliproxy", "model": "claude-sonnet-5-5", "provider": "claude", "tier": 1},
            {"backend": "cliproxy", "model": "op/claude-sonnet-5-5", "provider": "op", "tier": 2, "privacy_ok": False},
            {"backend": "ollama", "model": "thoth-coordinator", "provider": "ollama"},
        ]},
    },
    "match": {"claude-sonnet-*": "sonnet"},
}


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


AUTH = {"x-api-key": "thk-test", "anthropic-version": "2023-06-01"}


def test_rejects_missing_key(client):
    assert client.post("/v1/messages", json={"model": "sonnet"}).status_code == 401


@respx.mock
def test_coordinator_goes_to_ollama_untranslated(client):
    route = respx.post("http://ollama.test/v1/messages").mock(
        return_value=httpx.Response(200, json={"type": "message", "usage": {"input_tokens": 5, "output_tokens": 2}}))
    response = client.post("/v1/messages", headers=AUTH,
                           json={"model": "thoth-coordinator", "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]})
    assert response.status_code == 200
    sent = json.loads(route.calls[0].request.content)
    assert sent["model"] == "thoth-coordinator"
    assert route.calls[0].request.headers["anthropic-version"] == "2023-06-01"
    assert response.headers["x-thoth-target"] == "ollama/thoth-coordinator"


@respx.mock
def test_fails_over_on_429_and_sets_cooldown(client):
    respx.post("http://cliproxy.test/v1/messages").mock(side_effect=[
        httpx.Response(429, headers={"retry-after": "120"}, json={"error": "quota"}),
        httpx.Response(200, json={"type": "message"}),
        httpx.Response(200, json={"type": "message"}),
    ])
    body = {"model": "claude-sonnet-5-5-latest", "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]}
    response = client.post("/v1/messages", headers=AUTH, json=body)
    assert response.status_code == 200
    assert response.headers["x-thoth-target"] == "op/op/claude-sonnet-5-5"
    # The cooled-down target is skipped on the next request.
    second = client.post("/v1/messages", headers=AUTH, json=body)
    assert second.headers["x-thoth-target"] == "op/op/claude-sonnet-5-5"


@respx.mock
def test_privacy_filter_skips_oneprovider(client):
    respx.post("http://cliproxy.test/v1/messages").mock(return_value=httpx.Response(500, json={}))
    ollama = respx.post("http://ollama.test/v1/messages").mock(return_value=httpx.Response(200, json={}))
    body = {"model": "sonnet", "messages": [{"role": "user", "content": "here is sk-ant-abcdefghijklmnopqrstu"}]}
    response = client.post("/v1/messages", headers=AUTH, json=body)
    assert response.status_code == 200
    assert ollama.called
    cliproxy_models = [json.loads(c.request.content)["model"] for c in respx.calls if "cliproxy" in str(c.request.url)]
    assert "op/claude-sonnet-5-5" not in cliproxy_models


@respx.mock
def test_escalation_sends_looping_turn_to_sonnet(client):
    route = respx.post("http://cliproxy.test/v1/messages").mock(return_value=httpx.Response(200, json={}))
    failure = {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "E1", "is_error": True}]}
    body = {"model": "thoth-coordinator", "messages": [failure, {"role": "assistant", "content": "again"}, failure]}
    response = client.post("/v1/messages", headers=AUTH, json=body)
    assert response.headers["x-thoth-escalated"] == "1"
    assert json.loads(route.calls[0].request.content)["model"] == "claude-sonnet-5-5"


@respx.mock
def test_streaming_passthrough(client):
    sse = b'event: message_start\ndata: {"usage":{"input_tokens":7}}\n\nevent: message_delta\ndata: {"usage":{"output_tokens":3}}\n\n'
    respx.post("http://ollama.test/v1/messages").mock(
        return_value=httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"}))
    response = client.post("/v1/messages", headers=AUTH, json={"model": "thoth-coordinator", "stream": True, "messages": []})
    assert response.content == sse
    usage = client.app.state.router.ledger.summary(24)["rows"][0]
    assert (usage["input_tokens"], usage["output_tokens"]) == (7, 3)


@respx.mock
def test_gzipped_upstream_stream_reaches_the_client_decoded(client):
    # CLIProxyAPI gzips its SSE replies; the router must not pass the compressed bytes on.
    import gzip
    sse = b'event: message_start\ndata: {"usage":{"input_tokens":5}}\n\nevent: message_delta\ndata: {"usage":{"output_tokens":2}}\n\n'
    respx.post("http://ollama.test/v1/messages").mock(return_value=httpx.Response(
        200, content=gzip.compress(sse), headers={"content-type": "text/event-stream", "content-encoding": "gzip"}))
    response = client.post("/v1/messages", headers=AUTH, json={"model": "thoth-coordinator", "stream": True, "messages": []})
    assert response.content == sse
    usage = client.app.state.router.ledger.summary(24)["rows"][0]
    assert (usage["input_tokens"], usage["output_tokens"]) == (5, 2)


@respx.mock
def test_openai_endpoint_and_all_targets_failing(client):
    respx.post("http://cliproxy.test/v1/chat/completions").mock(return_value=httpx.Response(503, json={}))
    respx.post("http://ollama.test/v1/chat/completions").mock(side_effect=httpx.ConnectError("down"))
    response = client.post("/v1/chat/completions", headers={"authorization": "Bearer thk-test"},
                           json={"model": "sonnet", "messages": [{"role": "user", "content": "hi"}]})
    assert response.status_code >= 500
    assert "every target" in response.json()["error"]["message"]


def test_models_and_count_tokens(client):
    models = client.get("/v1/models", headers=AUTH).json()
    assert {m["id"] for m in models["data"]} == {"thoth-coordinator", "sonnet"}
    count = client.post("/v1/messages/count_tokens", headers=AUTH, json={"messages": [{"role": "user", "content": "x" * 400}]})
    assert count.json()["input_tokens"] > 50


@respx.mock
def test_ollama_replies_are_capped_so_a_looping_model_stops_early(client):
    from thoth_router.proxy import OLLAMA_MAX_OUTPUT_TOKENS, cap_output
    route = respx.post("http://ollama.test/v1/messages").mock(
        return_value=httpx.Response(200, json={"type": "message", "usage": {"input_tokens": 5, "output_tokens": 2}}))
    client.post("/v1/messages", headers=AUTH, json={
        "model": "thoth-coordinator", "max_tokens": 128000, "thinking": {"type": "enabled", "budget_tokens": 64000},
        "messages": [{"role": "user", "content": "hi"}]})
    sent = json.loads(route.calls[0].request.content)
    assert sent["max_tokens"] == OLLAMA_MAX_OUTPUT_TOKENS
    assert sent["thinking"]["budget_tokens"] < sent["max_tokens"]
    assert cap_output("anthropic", {"max_tokens": 10})["max_tokens"] == 10  # smaller limits are kept
    assert cap_output("openai", {}, 100) == {"max_tokens": 100}
    assert cap_output("openai", {"max_completion_tokens": 500}, 100) == {"max_completion_tokens": 100}


def test_replies_that_hit_their_limit_are_recorded_as_cut_off():
    from thoth_router.proxy import outcome_from_text
    assert outcome_from_text(200, 'data: {"delta":{"stop_reason":"max_tokens"},"usage":{"output_tokens":16384}}') == "cut-off"
    assert outcome_from_text(200, '{"choices":[{"finish_reason":"length"}]}') == "cut-off"
    assert outcome_from_text(200, 'data: {"delta":{"stop_reason":"end_turn"}}') == "ok"
    assert outcome_from_text(400, "{}") == "client-error"


@respx.mock
def test_a_turn_too_big_for_the_local_context_overflows_to_the_escalation_alias(client):
    from thoth_router import proxy
    sonnet = respx.post("http://cliproxy.test/v1/messages").mock(
        return_value=httpx.Response(200, json={"type": "message", "usage": {"input_tokens": 5, "output_tokens": 2}}))
    local = respx.post("http://ollama.test/v1/messages").mock(
        return_value=httpx.Response(200, json={"type": "message", "usage": {"input_tokens": 5, "output_tokens": 2}}))
    huge = "x" * int(proxy.OLLAMA_CONTEXT * 3.5)  # more tokens than the local context holds
    response = client.post("/v1/messages", headers=AUTH, json={
        "model": "thoth-coordinator", "max_tokens": 1000, "messages": [{"role": "user", "content": huge}]})
    assert response.status_code == 200 and sonnet.called and not local.called
    assert response.headers["x-thoth-escalated"] == "1"
    # A turn that fits stays local, with its reply limited to the room left.
    client.post("/v1/messages", headers=AUTH, json={
        "model": "thoth-coordinator", "max_tokens": 128000, "messages": [{"role": "user", "content": "hi"}]})
    assert local.called
    assert proxy.local_reply_room({"messages": [{"role": "user", "content": "y" * 35000}]}, 20000, 16384) < 16384


def test_old_long_tool_results_are_trimmed_once_the_prompt_passes_half_the_context():
    from thoth_router.proxy import TRIM_STUB, trim_old_tool_results

    def turn(i, text):
        return [{"role": "assistant", "content": [{"type": "tool_use", "id": f"t{i}", "name": "Read", "input": {}}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{i}", "content": text}]}]

    messages = [m for i in range(5) for m in turn(i, f"file {i} " + "x" * 9000)]
    messages[3]["content"][0]["content"] = "short"
    body = {"messages": messages}
    assert trim_old_tool_results(body, context=1_000_000) is body  # far from full: untouched
    trimmed = trim_old_tool_results(body, context=20000)
    results = [m["content"][0]["content"] for m in trimmed["messages"] if m["role"] == "user"]
    assert results[0].startswith(TRIM_STUB.split("(")[0]) and "9007 characters" in results[0]
    assert results[1] == "short"                        # short ones are kept
    assert all(r.startswith("file") for r in results[2:])  # the newest three are kept
    assert body["messages"][1]["content"][0]["content"].startswith("file 0")  # the original is not changed


def test_a_stop_at_the_clients_own_limit_is_not_a_cut_off():
    from thoth_router.proxy import client_limited
    assert client_limited("cut-off", {"max_tokens": 1000}, {"max_tokens": 1000}) == "client-limit"
    assert client_limited("cut-off", {"max_tokens": 64000}, {"max_tokens": 16384}) == "cut-off"  # thoth's cap
    assert client_limited("cut-off", {}, {"max_tokens": 16384}) == "cut-off"
    assert client_limited("ok", {"max_tokens": 10}, {"max_tokens": 10}) == "ok"


@respx.mock
def test_provider_limit_400_fails_over_and_is_recorded(client, tmp_path):
    respx.post("http://cliproxy.test/v1/messages").mock(side_effect=[
        httpx.Response(400, json={"error": {"message": "prompt token count of 140000 exceeds the limit of 128000"}}),
        httpx.Response(200, json={"type": "message"}),
    ])
    body = {"model": "sonnet", "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]}
    response = client.post("/v1/messages", headers=AUTH, json=body)
    assert response.status_code == 200
    assert response.headers["x-thoth-target"] == "op/op/claude-sonnet-5-5"
    import sqlite3
    rows = sqlite3.connect(tmp_path / "ledger.db").execute("SELECT status, outcome, detail FROM requests").fetchall()
    assert (400, "failover", "prompt token count of 140000 exceeds the limit of 128000") in rows


@respx.mock
def test_plain_bad_request_goes_back_to_the_client(client):
    route = respx.post("http://cliproxy.test/v1/messages").mock(
        return_value=httpx.Response(400, json={"error": {"message": "messages: field required"}}))
    response = client.post("/v1/messages", headers=AUTH, json={"model": "sonnet", "stream": True, "messages": []})
    assert response.status_code == 400
    assert response.json()["error"]["message"] == "messages: field required"
    assert route.call_count == 1
