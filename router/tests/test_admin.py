import hashlib
import hmac
import json
import io
import httpx
from pathlib import Path

import pytest
import yaml

from thoth_router.admin import cli, credcheck, discover, notify, render
from thoth_router.admin.store import load_providers


@pytest.fixture
def admin(thoth_dirs, monkeypatch):
    """Runs CLI commands with systemctl and live tests stubbed out."""
    monkeypatch.setattr(render, "_systemctl", lambda *a: None)
    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(credcheck, "live_test", lambda *a: (True, ""))

    def no_discovery(*args):
        raise discover.DiscoveryError("offline test")
    monkeypatch.setattr(discover, "discover", no_discovery)

    def run(*argv):
        cli.main(list(argv))
    return run


def key_file(tmp_path, value="sk-test-123"):
    path = tmp_path / "key.txt"
    path.write_text(value)
    return str(path)


def test_render_with_no_providers_keeps_coordinator(thoth_dirs, monkeypatch):
    monkeypatch.setattr(render, "_systemctl", lambda *a: None)
    render.render_all(thoth_dirs)
    routes = yaml.safe_load(thoth_dirs.routes_file.read_text())
    assert routes["aliases"]["thoth-coordinator"]["targets"][0]["backend"] == "ollama"
    # Cloud-only aliases are empty, local-fallback ones end on Ollama.
    assert routes["aliases"]["opus"]["targets"] == []
    assert routes["aliases"]["sonnet"]["targets"][-1]["provider"] == "ollama"
    config = yaml.safe_load(thoth_dirs.cliproxy_config.read_text())
    assert config["server"]["host"] == "127.0.0.1"
    assert config["management"]["allow-remote"] is False
    assert config["access"]["api-keys"] == ["client-key"]


def test_add_orders_targets_by_tier_and_prefixes_compat_models(admin, thoth_dirs, tmp_path):
    admin("provider", "add", "oneprovider", "--name", "op", "--api-key-file", key_file(tmp_path), "--no-test")
    admin("provider", "add", "anthropic-api", "--name", "anth", "--api-key-file", key_file(tmp_path), "--no-test")
    providers = {p.name: p for p in load_providers(thoth_dirs)}
    assert providers["op"].tier == 2 and providers["op"].privacy_ok is False

    routes = yaml.safe_load(thoth_dirs.routes_file.read_text())
    opus = [t["model"] for t in routes["aliases"]["opus"]["targets"]]
    assert opus == ["op/claude-opus-5-5", "anth/claude-opus-5-5"]

    config = yaml.safe_load(thoth_dirs.cliproxy_config.read_text())
    groups = {g["name"]: g for g in config["api-keys"]["claude"]}
    assert groups["op"]["base-url"] == "https://api.oneprovider.dev"
    assert groups["op"]["priority"] > groups["anth"]["priority"]
    assert groups["op"]["keys"][0]["api-key"] == "sk-test-123"
    assert (thoth_dirs.credentials_dir / "op.key").stat().st_mode & 0o777 == 0o600


def test_remove_refuses_to_orphan_alias_then_undo(admin, thoth_dirs, tmp_path):
    admin("provider", "add", "anthropic-api", "--name", "anth", "--api-key-file", key_file(tmp_path), "--no-test")
    with pytest.raises(SystemExit):
        admin("provider", "remove", "anth")
    admin("provider", "remove", "anth", "--force")
    assert load_providers(thoth_dirs) == []
    assert not (thoth_dirs.credentials_dir / "anth.key").exists()
    admin("provider", "undo")
    assert [p.name for p in load_providers(thoth_dirs)] == ["anth"]
    admin("provider", "undo")
    assert load_providers(thoth_dirs) == []


def test_set_and_disable(admin, thoth_dirs, tmp_path):
    admin("provider", "add", "openai-api", "--name", "oai", "--api-key-file", key_file(tmp_path), "--no-test")
    admin("provider", "set", "oai", "--tier", "1", "--weight", "5", "--models", "gpt-x")
    provider = load_providers(thoth_dirs)[0]
    assert (provider.tier, provider.weight, provider.models) == (1, 5, ["gpt-x"])
    admin("provider", "disable", "oai", "--force")
    config = yaml.safe_load(thoth_dirs.cliproxy_config.read_text())
    assert "api-keys" not in config or not config["api-keys"]


def test_gemini_web_cookies_render_env(admin, thoth_dirs, tmp_path):
    cookies = tmp_path / "cookies.json"
    cookies.write_text(json.dumps([{"name": "__Secure-1PSID", "value": "AAA"}, {"name": "__Secure-1PSIDTS", "value": "BBB"}]))
    admin("provider", "add", "gemini-web", "--name", "gweb", "--cookie-file", str(cookies), "--no-test")
    env = thoth_dirs.gemini_env.read_text()
    assert 'CONFIG_GEMINI__CLIENTS__0__COOKIES="__Secure-1PSID=AAA; __Secure-1PSIDTS=BBB"' in env
    assert "SECURE_1PSID" not in env
    assert f"CONFIG_STORAGE__MEDIA_PATH={thoth_dirs.var}/gemini-fastapi/media" in env
    assert "CONFIG_SERVER__HOST=127.0.0.1" in env
    config = yaml.safe_load(thoth_dirs.cliproxy_config.read_text())
    compat = config["api-keys"]["openai-compatibility"][0]
    assert compat["base-url"] == "http://127.0.0.1:8000/v1"
    assert compat["models"][0]["alias"].startswith("gemini-web/")


def test_openai_compatible_requires_url_and_models(admin, tmp_path):
    with pytest.raises(SystemExit):
        admin("provider", "add", "openai-compatible", "--api-key-file", key_file(tmp_path), "--no-test")


def test_credcheck_states_and_hub_file(admin, thoth_dirs, tmp_path, monkeypatch):
    admin("provider", "add", "anthropic-api", "--name", "anth", "--api-key-file", key_file(tmp_path), "--no-test")
    rows = credcheck.run_check(thoth_dirs)
    assert rows[0]["state"] == "ok" and rows[0]["last_ok"]
    monkeypatch.setattr(credcheck, "live_test", lambda *a: (False, "HTTP 401"))
    rows = credcheck.run_check(thoth_dirs)
    assert rows[0]["state"] == "failing" and "401" in rows[0]["last_error"]
    hub = json.loads((thoth_dirs.hub_dir / "credentials.json").read_text())
    assert hub["providers"][0]["reauth_cmd"] == "thoth provider reauth anth"


def test_oauth_missing_file_is_failing(thoth_dirs):
    from thoth_router.admin.store import Provider
    provider = Provider(name="c", type="claude", plan="max", tier=1, auth_files=["claude-x.json"])
    spec = {"auth": "oauth", "cliproxy": {"kind": "oauth"}}
    row = credcheck.check_provider(thoth_dirs, provider, spec, {}, {}, {}, run_live=False)
    assert row["state"] == "failing"
    thoth_dirs.cliproxy_auth_dir.mkdir(parents=True)
    (thoth_dirs.cliproxy_auth_dir / "claude-x.json").write_text(json.dumps({"type": "claude", "refresh_token": "r"}))
    row = credcheck.check_provider(thoth_dirs, provider, spec, {}, {}, {}, run_live=False)
    assert row["state"] == "ok"


def test_alert_dedupe():
    row = {"name": "a", "type": "claude", "state": "failing"}
    events, alerts = credcheck.decide_alerts([row], {}, now=1000)
    assert len(events) == 1
    events, alerts = credcheck.decide_alerts([row], alerts, now=1000 + 3600)
    assert events == []  # unchanged within 24 h
    events, alerts = credcheck.decide_alerts([row], alerts, now=1000 + 25 * 3600)
    assert len(events) == 1  # daily reminder
    events, alerts = credcheck.decide_alerts([dict(row, state="ok")], alerts, now=1000 + 26 * 3600)
    assert events[0]["event"] == "credential.ok"  # recovery
    events, _ = credcheck.decide_alerts([{"name": "new", "type": "x", "state": "ok"}], {}, now=0)
    assert events == []  # a healthy new provider is not news


def test_notify_hmac_and_formats(tmp_path):
    secret = tmp_path / "s"
    secret.write_text("topsecret")
    event = {"event": "credential.failing", "name": "a", "state": "failing", "reauth_cmd": "thoth provider reauth a"}
    headers, body = notify.build_request({"format": "generic", "secret_file": str(secret)}, event)
    expected = hmac.new(b"topsecret", body, hashlib.sha256).hexdigest()
    assert headers["x-thoth-signature"] == f"sha256={expected}"
    _, discord = notify.build_request({"format": "discord"}, event)
    assert "reauth a" in json.loads(discord)["content"]
    headers, ntfy = notify.build_request({"format": "ntfy"}, event)
    assert headers["content-type"] == "text/plain" and b"failing" in ntfy


def test_notify_retries_then_records_failure(thoth_dirs, monkeypatch):
    notify.save_config(thoth_dirs, "http://hook.test", "generic", None)
    calls = []

    def fake_post(*args, **kwargs):
        calls.append(1)
        raise notify.httpx.ConnectError("down")
    monkeypatch.setattr(notify.httpx, "post", fake_post)
    assert notify.send(thoth_dirs, {"event": "x"}, sleep=lambda s: None) is False
    assert len(calls) == 3
    status = json.loads((thoth_dirs.hub_dir / "notify.json").read_text())
    assert "delivery failed" in status["last_error"] and "url" not in status


def test_router_keys(admin, thoth_dirs, capsys):
    admin("key", "add", "scripts")
    assert "thk-" in capsys.readouterr().out
    assert thoth_dirs.router_keys_file.read_text().startswith("scripts thk-")
    admin("key", "remove", "scripts")
    assert "scripts" not in thoth_dirs.router_keys_file.read_text()


def test_parse_selection():
    available = ["a", "b", "c", "d"]
    assert discover.parse_selection("", available, ["b"]) == ["b"]
    assert discover.parse_selection("all", available, ["b"]) == available
    assert discover.parse_selection("1,3-4", available, []) == ["a", "c", "d"]
    with pytest.raises(ValueError):
        discover.parse_selection("9", available, [])


def test_choose_reprompts_on_bad_input(capsys):
    answers = iter(["7", "2"])
    picked = discover.choose(["x", "y"], ["x"], True, ask=lambda _: next(answers))
    assert picked == ["y"]
    assert "not in the list" in capsys.readouterr().out


def test_preselect_and_remap():
    available = ["gemini-3.0-pro", "gemini-3.0-flash"]
    assert discover.preselect(available, ["gemini-4-hydrogen"]) == available
    assert discover.preselect(available, ["gemini-3.0-pro"]) == ["gemini-3.0-pro"]
    # A newer release of the same family takes over; an unrelated model does not.
    mapped = discover.remap_offers({"pro": "gemini-2.5-pro", "fast": "gemini-2.5-flash", "other": "grok-5"}, available)
    assert mapped == {"pro": "gemini-3.0-pro", "fast": "gemini-3.0-flash"}
    # Candidate lists: first one chosen wins; "*" is the first chosen model.
    assert discover.remap_offers({"a": ["x", "gemini-3.0-flash"], "b": ["x", "*"]}, available) == \
        {"a": "gemini-3.0-flash", "b": "gemini-3.0-pro"}
    # A Fable alias must not quietly become Haiku.
    assert discover.remap_offers({"thoth-specialist": "claude-fable-5-2"}, ["claude-haiku-5-5", "claude-opus-5-5"]) == {}


def test_picker_accepts_star_and_credential_files_are_checked(tmp_path):
    assert discover.parse_selection("*", ["a", "b"], ["b"]) == ["b"]
    auth = tmp_path / "auth"
    auth.mkdir()
    (auth / "user.json").write_text('{"type": "codex", "refresh_token": "r"}')
    (auth / "user.json.lock").write_text("")
    (auth / "broken.json").write_text("")
    assert cli._new_credential_files(auth, set(), wait_seconds=0) == ["user.json"]


def test_credcheck_survives_a_broken_auth_file(thoth_dirs):
    from thoth_router.admin.store import Provider
    thoth_dirs.cliproxy_auth_dir.mkdir(parents=True, exist_ok=True)
    (thoth_dirs.cliproxy_auth_dir / "empty.json").write_text("")
    provider = Provider(name="gpt", type="chatgpt", plan="free", tier=1, auth_files=["empty.json"])
    expiry, error = credcheck.oauth_files_state(thoth_dirs, provider)
    assert expiry is None and "not JSON" in error


def test_equal_tier_and_weight_keep_the_provider_added_first(admin, thoth_dirs, tmp_path):
    admin("provider", "add", "anthropic-api", "--name", "zz-claude", "--api-key-file", key_file(tmp_path), "--no-test")
    admin("provider", "add", "openai-api", "--name", "aa-gpt", "--api-key-file", key_file(tmp_path), "--no-test",
          "--tier", "3")
    admin("provider", "set", "zz-claude", "--tier", "3")
    routes = yaml.safe_load(thoth_dirs.routes_file.read_text())["aliases"]
    assert routes["thoth-single-file"]["targets"][0]["provider"] == "zz-claude"
    assert all(t["provider"] != "aa-gpt" for t in routes["sonnet"]["targets"])


def test_add_uses_detected_models_and_remaps_aliases(admin, thoth_dirs, tmp_path, monkeypatch):
    monkeypatch.setattr(discover, "discover", lambda *a: ["gemini-3.0-flash", "gemini-3.0-pro"])
    cookies = tmp_path / "c.json"
    cookies.write_text(json.dumps({"secure_1psid": "AAA"}))
    admin("provider", "add", "gemini-web", "--name", "gweb", "--cookie-file", str(cookies), "--yes", "--no-test")
    provider = load_providers(thoth_dirs)[0]
    assert provider.models == ["gemini-3.0-flash", "gemini-3.0-pro"]
    assert provider.offers["thoth-research"] == "gemini-3.0-flash"
    routes = yaml.safe_load(thoth_dirs.routes_file.read_text())
    assert routes["aliases"]["thoth-research"]["targets"][0]["model"] == "gemini-web/gemini-3.0-flash"
    config = yaml.safe_load(thoth_dirs.cliproxy_config.read_text())
    names = [m["name"] for m in config["api-keys"]["openai-compatibility"][0]["models"]]
    assert names == ["gemini-3.0-flash", "gemini-3.0-pro"]


def test_set_offer_validates_model(admin, thoth_dirs, tmp_path):
    admin("provider", "add", "anthropic-api", "--name", "anth", "--api-key-file", key_file(tmp_path), "--no-test")
    admin("provider", "set", "anth", "--offer", "opus=claude-sonnet-5-5")
    assert load_providers(thoth_dirs)[0].offers["opus"] == "claude-sonnet-5-5"
    with pytest.raises(SystemExit):
        admin("provider", "set", "anth", "--offer", "opus=not-a-model")


def test_live_test_retries_while_gateway_reloads(monkeypatch):
    from thoth_router.admin.store import Provider
    responses = iter([
        notify.httpx.Response(400, text='{"error":{"code":"model_not_found"}}'),
        notify.httpx.Response(200, json={}),
    ])
    monkeypatch.setattr(credcheck.httpx, "post", lambda *a, **k: next(responses))
    monkeypatch.setattr(credcheck, "wait_for_gemini_fastapi", lambda *a: True)
    provider = Provider(name="g", type="gemini-web", plan="plus", tier=1, models=["m1"])
    spec = {"cliproxy": {"kind": "gemini-web"}, "test_model": "missing"}
    assert credcheck.live_test(provider, spec, {}, sleep=lambda s: None) == (True, "")


def test_render_restarts_gateway_only_when_its_config_changes(thoth_dirs, monkeypatch):
    # CLIProxyAPI does not notice an atomically replaced config, so a change must restart it.
    calls = []
    monkeypatch.setattr(render, "_systemctl", lambda *a: calls.append(a) or 0)
    render.render_all(thoth_dirs)
    assert ("restart", "thoth-cliproxyapi") in calls
    assert calls.index(("reset-failed", "thoth-cliproxyapi")) < calls.index(("restart", "thoth-cliproxyapi"))
    calls.clear()
    render.render_all(thoth_dirs)
    assert ("restart", "thoth-cliproxyapi") not in calls


def test_gemini_web_takes_a_pasted_cookie_header(admin, thoth_dirs, tmp_path):
    header = tmp_path / "header.txt"
    header.write_text('Cookie: SID=x y; __Secure-1PSID=AAA; NID="q"\n')
    admin("provider", "add", "gemini-web", "--name", "gweb", "--cookie-file", str(header), "--no-test", "--no-discover")
    stored = json.loads((thoth_dirs.credentials_dir / "gweb.cookies.json").read_text())
    assert stored["cookies"] == 'SID=x y; __Secure-1PSID=AAA; NID="q"'
    env = thoth_dirs.gemini_env.read_text()
    assert 'CONFIG_GEMINI__CLIENTS__0__COOKIES="SID=x y; __Secure-1PSID=AAA; NID=\\"q\\""' in env


def test_gemini_web_refuses_cookies_without_psid(admin, thoth_dirs, tmp_path, capsys):
    header = tmp_path / "header.txt"
    header.write_text("SID=x; NID=y")
    with pytest.raises(SystemExit):
        admin("provider", "add", "gemini-web", "--cookie-file", str(header), "--no-test", "--no-discover")
    assert "__Secure-1PSID" in capsys.readouterr().err


def test_old_two_cookie_files_are_left_out(thoth_dirs):
    # Google refuses them and Gemini-FastAPI would exit at every start.
    from thoth_router.admin.render import gemini_cookie_header
    assert gemini_cookie_header({"secure_1psid": "A", "secure_1psidts": "B"}) == ""
    assert gemini_cookie_header({"cookies": "__Secure-1PSID=A; SID=c"}) == "__Secure-1PSID=A; SID=c"


def test_disable_warns_instead_of_refusing_and_hub_yaml_is_written(admin, thoth_dirs, tmp_path, capsys):
    admin("provider", "add", "openai-api", "--name", "oai", "--api-key-file", key_file(tmp_path), "--no-test")
    admin("provider", "disable", "oai")
    assert "warning" in capsys.readouterr().out
    assert (thoth_dirs.etc / "hub.yaml").exists()


def test_gemini_live_test_reports_why_the_service_is_down(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(credcheck.httpx, "get", lambda *a, **k: (_ for _ in ()).throw(credcheck.httpx.ConnectError("refused")))
    log = "2026-12-13 15:03:35 | ERROR    | app.services.client:init:80 - Google refused the cookies of gweb\n"
    monkeypatch.setattr(credcheck.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=log))
    from thoth_router.admin.store import Provider
    provider = Provider(name="gweb", type="gemini-web", plan="plus", tier=1, weight=0)
    spec = {"cliproxy": {"kind": "gemini-web"}, "test_model": "m", "plans": {"plus": ["m"]}}
    ok, detail = credcheck.live_test(provider, spec, {}, sleep=lambda s: None)
    assert not ok
    assert "Google refused the cookies of gweb" in detail and "reauth gweb" in detail


def test_shipped_subagents_have_valid_yaml_front_matter():
    # Claude Code skips an agent whose front matter does not parse.
    from pathlib import Path
    for path in (Path(__file__).parents[2] / "templates" / "claude" / "agents").glob("*.md"):
        header = path.read_text().split("---")[1]
        meta = yaml.safe_load(header)
        assert meta["name"] == path.stem and meta["description"] and meta["model"], path.name


def test_copilot_discovery_keeps_only_its_prefixed_models(thoth_dirs, monkeypatch):
    from thoth_router.admin.store import Provider
    listed = ["claude-sonnet-5-5", "copilot/claude-sonnet-5.5", "copilot/gpt-6.2-sol", "gemini-web/x"]
    monkeypatch.setattr(discover, "_get", lambda *a, **k: {"data": [{"id": i} for i in listed]})
    spec = yaml.safe_load((thoth_dirs.home / "providers.d" / "copilot.yaml").read_text())
    provider = Provider(name="copilot", type="copilot", plan="pro", tier=2)
    assert discover.discover(thoth_dirs, provider, spec, {}) == ["claude-sonnet-5.5", "gpt-6.2-sol"]
    assert render.upstream_model(provider, "copilot", "gpt-6.2-sol") == "copilot/gpt-6.2-sol"


def test_copilot_paid_backs_up_claude_and_free_only_takes_role_aliases(admin, thoth_dirs, monkeypatch):
    logins = iter([["claude-a.json"], ["copilot-1.json"], ["copilot-2.json"]])
    monkeypatch.setattr(cli, "_oauth_login", lambda *a: next(logins))
    admin("provider", "add", "claude", "--name", "claude", "--plan", "max", "--yes", "--no-test")
    monkeypatch.setattr(discover, "discover", lambda *a: ["claude-opus-5.5", "claude-sonnet-5.5", "gpt-6.2-sol"])
    admin("provider", "add", "copilot", "--name", "copilot-pro", "--plan", "pro-plus", "--yes", "--no-test")
    monkeypatch.setattr(discover, "discover", lambda *a: ["fusion-standard"])
    admin("provider", "add", "copilot", "--name", "copilot-free", "--plan", "free", "--yes", "--no-test")

    routes = yaml.safe_load(thoth_dirs.routes_file.read_text())["aliases"]
    sonnet = [t["model"] for t in routes["sonnet"]["targets"]]
    assert sonnet[:2] == ["claude-sonnet-5-5", "copilot/claude-sonnet-5.5"]  # Claude first, Copilot backs it up
    assert all(t["provider"] != "copilot-free" for t in routes["opus"]["targets"])
    review = [t["model"] for t in routes["thoth-review"]["targets"]]
    assert review[-2:] == ["copilot/claude-opus-5.5", "copilot/fusion-standard"]
    assert routes["copilot"]["targets"][0]["model"] == "copilot/claude-opus-5.5"


def test_thoth_mcp_cli_shows_and_adds_presets(thoth_dirs, monkeypatch, capsys):
    from thoth_router.agent import mcp
    cli.main(["mcp", "show", "stripe"])
    shown = capsys.readouterr().out
    assert "Concerns:" in shown and "Live-mode keys are refused" in shown and "api_key" in shown
    calls = {}

    def fake_job(paths, preset, name, values):
        calls.update(preset=preset, name=name, values=values)
        return ["true"]
    monkeypatch.setattr(mcp, "preset_job", fake_job)
    monkeypatch.setattr(cli.subprocess, "run", lambda argv, check=False: type("R", (), {"returncode": 0})())
    cli.main(["mcp", "add", "docker", "--name", "docker-ro", "--yes", "--confirm-risk", "--set", "read_only=true"])
    assert calls == {"preset": "docker", "name": "docker-ro", "values": {"read_only": "true", "confirm_risk": "yes"}}
    with pytest.raises(SystemExit):
        cli.main(["mcp", "add", "no-such-preset", "--yes"])


def test_usage_reads_limits_from_observed_headers_and_costs_from_the_ledger(admin, thoth_dirs, tmp_path, monkeypatch):
    import sqlite3
    import time as time_module
    from datetime import datetime, timezone
    from thoth_router.admin import usage
    claude = usage.windows_from_signals({"Anthropic-Ratelimit-Unified-5h-Utilization": "0.23",
                                         "Anthropic-Ratelimit-Unified-5h-Status": "allowed",
                                         "Anthropic-Ratelimit-Unified-5h-Reset": "1787296800",
                                         "Anthropic-Ratelimit-Unified-7d-Utilization": "0.91",
                                         "Anthropic-Ratelimit-Unified-7d-Status": "allowed_warning"})
    assert [w["label"] for w in claude["windows"]] == ["5-hour window", "Weekly window"]
    assert claude["windows"][0]["used_percent"] == 23.0 and claude["windows"][0]["resets_at"].startswith("2026-08-21")
    codex = usage.windows_from_signals({"X-Codex-Primary-Used-Percent": "81", "X-Codex-Primary-Window-Minutes": "300",
                                        "X-Codex-Secondary-Used-Percent": "12", "X-Codex-Secondary-Reset-At": "1787588999",
                                        "X-Codex-Credits-Balance": "0", "X-Codex-Credits-Unlimited": "false"})
    assert codex["windows"][0] == {"label": "5-hour window", "used_percent": 81.0, "status": "", "resets_at": None}
    assert codex["credits"] == {"balance": "0", "unlimited": False}

    monkeypatch.setattr(cli, "_oauth_login", lambda *a: ["claude-a.json"])
    admin("provider", "add", "claude", "--name", "claude", "--plan", "max", "--yes", "--no-test")
    admin("provider", "add", "anthropic-api", "--name", "api", "--api-key-file", key_file(tmp_path), "--no-test")
    admin("provider", "set", "api", "--price-in", "3", "--price-out", "15", "--prepaid", "20")
    ledger = tmp_path / "ledger.db"
    db = sqlite3.connect(ledger)
    db.execute("CREATE TABLE requests (ts REAL, provider TEXT, status INTEGER, input_tokens INTEGER, output_tokens INTEGER)")
    db.execute("INSERT INTO requests VALUES (?, 'api', 200, 1000000, 100000)", (time_module.time() + 5,))
    db.execute("INSERT INTO requests VALUES (?, 'claude', 200, 10, 10)", (time_module.time(),))
    db.commit()
    db.close()
    monkeypatch.setattr(usage, "gateway_quotas", lambda secrets: {"claude-a.json": {
        "observed_at": "2026-12-13T17:00:00Z", "signals": {"anthropic-ratelimit-unified-5h-utilization": "0.5"}}})
    rows = {r["name"]: r for r in usage.collect(thoth_dirs, ledger)}
    assert rows["claude"]["windows"][0]["used_percent"] == 50.0 and rows["claude"]["requests_24h"] == 1
    assert rows["api"]["cost"]["month"] == 4.5 and rows["api"]["prepaid"]["remaining"] == 15.5


def test_scheduled_checks_send_no_test_prompt_to_subscriptions_already_proven_by_traffic():
    from datetime import datetime, timedelta, timezone
    oauth, keyed = {"auth": "oauth"}, {"auth": "api_key"}
    now = datetime.now(timezone.utc)
    live, proven = credcheck.should_run_live(oauth, {}, scheduled=True, quick=False, recent_ok_ts=now.timestamp())
    assert not live and proven
    recent = {"last_live": (now - timedelta(days=1)).isoformat()}
    assert credcheck.should_run_live(oauth, recent, True, False, None) == (False, None)
    old = {"last_live": (now - timedelta(days=4)).isoformat()}
    assert credcheck.should_run_live(oauth, old, True, False, None) == (True, None)
    assert credcheck.should_run_live(keyed, recent, True, False, None) == (True, None)
    assert credcheck.should_run_live(oauth, {"last_live": now.isoformat()}, False, True, None) == (False, None)
    assert credcheck.should_run_live(oauth, recent, False, False, None) == (True, None)  # a manual test always runs


def test_models_pick_skips_the_prompt_and_rejects_unknown_models(admin, thoth_dirs, tmp_path, monkeypatch):
    monkeypatch.setattr(discover, "discover", lambda *a: ["gemini-3.0-flash", "gemini-3.0-pro"])
    cookies = tmp_path / "c.json"
    cookies.write_text(json.dumps({"secure_1psid": "AAA"}))
    admin("provider", "add", "gemini-web", "--name", "gweb", "--cookie-file", str(cookies), "--yes", "--no-test")
    admin("provider", "models", "gweb", "--choose", "--pick", "gemini-3.0-pro")
    assert load_providers(thoth_dirs)[0].models == ["gemini-3.0-pro"]
    with pytest.raises(SystemExit):
        admin("provider", "models", "gweb", "--choose", "--pick", "gpt-9")
    assert load_providers(thoth_dirs)[0].models == ["gemini-3.0-pro"]


def test_copilot_login_failure_explains_the_403():
    spec = yaml.safe_load(open(Path(__file__).resolve().parents[2] / "providers.d" / "copilot.yaml"))
    help_text = spec["cliproxy"]["login_help"]
    assert "github.com/settings/copilot" in help_text and "403" in help_text


def test_copilot_access_reads_plan_limits_and_premium_models(thoth_dirs, monkeypatch, capsys):
    from thoth_router.admin.store import Provider
    thoth_dirs.cliproxy_auth_dir.mkdir(parents=True, exist_ok=True)
    (thoth_dirs.cliproxy_auth_dir / "copilot-1.json").write_text(json.dumps({
        "type": "copilot", "refresh_token": "gho_x", "access_token": "tid=1",
        "base_url": "https://api.individual.githubcopilot.com", "expired": "2999-01-01T00:00:00Z"}))
    directory = {"data": [
        {"id": "fusion-standard", "billing": {"multiplier": 0}},
        {"id": "claude-haiku-5.5", "billing": {"is_premium": True, "multiplier": 0.33}},
        {"id": "claude-opus-5.5", "billing": {"is_premium": True, "multiplier": 3, "restricted_to": ["pro_plus", "max"]}},
        {"id": "gpt-6.1-terra", "policy": {"state": "unconfigured"}},
        {"id": "text-embedding-4", "capabilities": {"type": "embeddings"}}]}
    seen = []

    def fake_get(url, headers, **kwargs):
        seen.append((url, headers.get("authorization")))
        body = {"copilot_plan": "free"} if url.endswith("/copilot_internal/user") else directory
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(discover.httpx, "get", fake_get)
    monkeypatch.setattr(discover, "discover", lambda *a: ["claude-haiku-5.5", "fusion-standard"])
    spec = yaml.safe_load((thoth_dirs.home / "providers.d" / "copilot.yaml").read_text())
    provider = Provider(name="cp", type="copilot", plan="pro", tier=2, auth_files=["copilot-1.json"])
    found = discover.detect(thoth_dirs, provider, spec, {})
    assert found.access.plan == "free"
    assert found.available == ["claude-haiku-5.5", "claude-opus-5.5", "fusion-standard", "gpt-6.1-terra"]
    assert found.access.blocked["claude-opus-5.5"] == "needs Pro+, Max"
    assert "settings/copilot" in found.access.blocked["gpt-6.1-terra"]
    assert found.access.extra == {"claude-haiku-5.5": "uses premium requests x0.33"}
    assert found.suggested == ["fusion-standard"]  # included in the plan; premium is opt-in
    # The saved token was fresh, so no exchange; the directory got the gateway's identity.
    assert [u for u, _ in seen] == ["https://api.github.com/copilot_internal/user",
                                    "https://api.individual.githubcopilot.com/models"]
    # The CLI shows blocked models without a number, so they can't be picked.
    answers = iter(["2"])
    out = io.StringIO()
    picked = discover.choose(found.available, found.suggested, True, ask=lambda _: next(answers), out=out,
                             access=found.access)
    assert picked == ["fusion-standard"]  # numbers skip the blocked models
    assert "x     claude-opus-5.5  (needs Pro+, Max)" in out.getvalue()
    assert "$  1) claude-haiku-5.5  (uses premium requests x0.33)" in out.getvalue()


def test_routing_order_per_alias_then_reset(admin, thoth_dirs, tmp_path, capsys):
    admin("provider", "add", "oneprovider", "--name", "op", "--api-key-file", key_file(tmp_path), "--no-test")
    admin("provider", "add", "anthropic-api", "--name", "anth", "--api-key-file", key_file(tmp_path), "--no-test")

    def chain(alias):
        routes = yaml.safe_load(thoth_dirs.routes_file.read_text())
        return [t["provider"] for t in routes["aliases"][alias]["targets"]]

    assert chain("opus") == ["op", "anth"]
    admin("routing", "order", "opus", "anth,op")
    assert chain("opus") == ["anth", "op"]
    assert chain("sonnet")[:2] == ["op", "anth"]  # other aliases keep tier and weight
    with pytest.raises(SystemExit):
        admin("routing", "order", "opus", "nobody")
    admin("routing", "reset", "opus")
    assert chain("opus") == ["op", "anth"]
    # Weight moves a provider within its tier for every alias without its own order.
    admin("provider", "set", "anth", "--tier", "1")
    assert chain("opus")[0] == "anth"


def test_token_history_groups_and_buckets(tmp_path):
    from thoth_router.admin import usage
    from thoth_router.ledger import Ledger
    ledger = Ledger(tmp_path / "ledger.db")
    for alias, provider in (("thoth-single-file", "claude"), ("thoth-single-file", "claude"), ("thoth-coordinator", "ollama")):
        ledger.record(client="claude-code", alias=alias, backend="x", provider=provider, model="m", status=200,
                      outcome="ok", input_tokens=100, output_tokens=10, latency_ms=5, escalated=False)
    by_provider = usage.history(tmp_path / "ledger.db", "provider", "24h")
    claude = next(r for r in by_provider["rows"] if r["name"] == "claude")
    assert claude["requests"] == 2 and claude["input_tokens"] == 200 and sum(claude["series"]) == 220
    assert len(claude["series"]) == 24 and by_provider["bucket"] == "hour"
    agents = usage.history(tmp_path / "ledger.db", "subagent", "7d", {"thoth-single-file": ["single-file-coder"]})
    names = {r["name"] for r in agents["rows"]}
    assert names == {"single-file-coder", "main session (coordinator)"} and len(agents["rows"][0]["series"]) == 7
    with pytest.raises(ValueError):
        usage.history(tmp_path / "ledger.db", "provider", "1y")


def test_alias_add_edit_targets_and_remove(admin, thoth_dirs, tmp_path):
    from thoth_router.admin.cli import alias_view
    admin("provider", "add", "oneprovider", "--name", "op", "--api-key-file", key_file(tmp_path), "--no-test")
    admin("provider", "add", "anthropic-api", "--name", "anth", "--api-key-file", key_file(tmp_path), "--no-test")
    routes = lambda: yaml.safe_load(thoth_dirs.routes_file.read_text())["aliases"]
    view = {a["name"]: a for a in alias_view(thoth_dirs)["aliases"]}
    models = {p["name"]: p["models"] for p in alias_view(thoth_dirs)["providers"]}
    op_model, anth_model = models["op"][0], models["anth"][-1]

    # A new alias, served by two providers in the order given, then Ollama.
    admin("alias", "set", "thoth-docs", "--description=Docs writer", "--local-fallback",
          f"--targets=anth={anth_model},op={op_model}")
    chain = routes()["thoth-docs"]["targets"]
    assert [t["provider"] for t in chain] == ["anth", "op", "ollama"]
    assert chain[0]["model"].endswith(anth_model)
    # Reorder and drop a provider; the shipped template is untouched.
    admin("alias", "set", "thoth-docs", f"--targets=op={op_model}", "--no-local-fallback")
    assert [t["provider"] for t in routes()["thoth-docs"]["targets"]] == ["op"]
    assert "thoth-docs" not in (thoth_dirs.home / "templates" / "aliases.yaml").read_text()
    # Changing a shipped alias keeps it shipped; taking every provider off works too.
    assert view["opus"]["shipped"]
    admin("alias", "set", "opus", "--targets=")
    assert routes()["opus"]["targets"] == []
    with pytest.raises(SystemExit):
        admin("alias", "set", "thoth-docs", "--targets=op=not-a-model")
    with pytest.raises(SystemExit):
        admin("alias", "remove", "thoth-coordinator")  # the default alias
    with pytest.raises(SystemExit):
        admin("alias", "remove", "sonnet")  # thoth-coordinator escalates to it
    admin("alias", "remove", "thoth-docs")
    assert "thoth-docs" not in routes()
    admin("alias", "remove", "opus")
    assert "opus" not in routes()
    admin("provider", "undo")  # brings opus back with its targets cleared, as before the removal
    assert "opus" in routes() and routes()["opus"]["targets"] == []


def test_model_family_ignores_dates_and_keeps_sizes():
    family = discover.model_family
    assert family("claude-opus-5-5") == ("claude-opus", (5, 5))
    assert family("claude-opus-5.6") == ("claude-opus", (5, 6))
    assert family("claude-opus-4-20250514") == ("claude-opus", (4,))
    assert family("gpt-5-2026-08-06") == ("gpt", (5,))
    assert family("gemini-3.0-pro") == family("gemini-3-pro")
    assert family("qwen3-32b") == ("qwen-32b", (3,))
    assert family("llama-3.3-70b")[0] != family("llama-3.1-405b")[0]


def refresh_of(available, models, offers, **access):
    found = discover.Detection(available=available, access=discover.Access(**access), suggested=[])
    return discover.refresh_choice(found, models, offers)


def test_refresh_choice_moves_aliases_to_newer_versions():
    result = refresh_of(["opus-5", "opus-5.5", "opus-6", "other-9"], ["opus-5.5"], {"opus": "opus-5.5"})
    assert result.models == ["opus-5.5", "opus-6"] and result.added == ["opus-6"]
    assert result.offers == {"opus": "opus-6"}
    # An older version kept on purpose, with the newer one already in use, stays.
    kept = refresh_of(["opus-5", "opus-6"], ["opus-5", "opus-6"], {"opus": "opus-5"})
    assert kept.offers == {"opus": "opus-5"} and not kept.moved and not kept.added
    # Also when an even newer one appears: only the alias on the newest version moves.
    later = refresh_of(["opus-5", "opus-6", "opus-7"], ["opus-5", "opus-6"], {"opus": "opus-5", "review": "opus-6"})
    assert later.offers == {"opus": "opus-5", "review": "opus-7"}


def test_refresh_choice_handles_removed_and_paid_models():
    gone = refresh_of(["opus-6", "x-1"], ["opus-5", "x-1"], {"opus": "opus-5"})
    assert gone.models == ["x-1", "opus-6"] and gone.dropped == ["opus-5"] and gone.offers == {"opus": "opus-6"}
    # Nothing replaces it: the alias keeps its target.
    stuck = refresh_of(["x-1"], ["opus-5"], {"opus": "opus-5"})
    assert stuck.models == ["opus-5"] and stuck.unlisted == ["opus-5"] and stuck.offers == {"opus": "opus-5"}
    # Never switches to a model that costs extra or that the account can't use.
    paid = refresh_of(["opus-5", "opus-6", "opus-7"], ["opus-5"], {"opus": "opus-5"},
                      extra={"opus-6": "$"}, blocked={"opus-7": "needs Max"})
    assert paid.models == ["opus-5"] and not paid.moved


def test_provider_refresh_updates_routes_and_survives_a_broken_provider(admin, thoth_dirs, tmp_path, monkeypatch, capsys):
    admin("provider", "add", "anthropic-api", "--name", "anth", "--api-key-file", key_file(tmp_path), "--no-test")
    admin("provider", "add", "oneprovider", "--name", "op", "--api-key-file", key_file(tmp_path), "--no-test")

    def listing(paths, provider, spec, secrets):
        if provider.name == "op":
            raise discover.DiscoveryError("down")
        return ["claude-haiku-5-5", "claude-opus-5-5", "claude-opus-5-6", "claude-sonnet-5-5"]
    monkeypatch.setattr(discover, "discover", listing)

    def opus():
        routes = yaml.safe_load(thoth_dirs.routes_file.read_text())
        return {t["provider"]: t["model"] for t in routes["aliases"]["thoth-multi-file"]["targets"]}
    before = opus()
    admin("provider", "refresh", "--dry-run")
    assert opus() == before
    admin("provider", "refresh")
    assert opus() == {**before, "anth": "anth/claude-opus-5-6"}
    assert "op: could not list models" in capsys.readouterr().out
    admin("provider", "refresh")
    assert "no changes" in capsys.readouterr().out
    admin("provider", "undo")
    assert opus() == before
    with pytest.raises(SystemExit):
        admin("provider", "refresh", "op")
