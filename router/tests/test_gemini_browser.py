import json
import time

from thoth_router.admin import cli, geminibrowser


def make_profile(paths, name="gemini-web"):
    (geminibrowser.profile_dir(paths, name) / "Default").mkdir(parents=True)


def test_should_refresh_needs_a_profile_a_refusal_and_a_day(thoth_dirs, monkeypatch):
    assert "no browser profile" in geminibrowser.should_refresh(thoth_dirs, "gemini-web", False, True)
    make_profile(thoth_dirs)
    monkeypatch.setattr(geminibrowser.geministatus, "refused", lambda: {})
    assert "still accepts" in geminibrowser.should_refresh(thoth_dirs, "gemini-web", False, True)
    monkeypatch.setattr(geminibrowser.geministatus, "refused", lambda: {"gemini-web": "expired"})
    assert geminibrowser.should_refresh(thoth_dirs, "gemini-web", False, True) == ""
    geminibrowser.record(thoth_dirs, "gemini-web", False, "signed out")
    assert "24 h" in geminibrowser.should_refresh(thoth_dirs, "gemini-web", False, True)
    assert geminibrowser.should_refresh(thoth_dirs, "gemini-web", True, True) == ""
    later = time.time() + 25 * 3600
    assert geminibrowser.should_refresh(thoth_dirs, "gemini-web", False, True, now=later) == ""


def test_cookie_refresh_stores_browser_cookies(thoth_dirs, monkeypatch, capsys):
    make_profile(thoth_dirs)
    monkeypatch.setattr(cli, "load_providers", lambda paths: [cli.Provider(name="gemini-web", type="gemini-web", plan="plus", tier=1)])
    monkeypatch.setattr(geminibrowser.geministatus, "refused", lambda: {"gemini-web": "expired"})
    monkeypatch.setattr(geminibrowser, "harvest", lambda paths, name, mode: "__Secure-1PSID=a; __Secure-1PSIDTS=b")
    applied = []
    monkeypatch.setattr(cli, "_apply", lambda paths, reason: applied.append(reason))
    monkeypatch.setattr(cli, "backup", lambda paths, reason: None)
    monkeypatch.setattr(geminibrowser, "wait_for_signin", lambda name, since: True)
    monkeypatch.setattr(cli.credcheck, "run_check", lambda paths, **kw: [])
    args = cli.build_parser().parse_args(["provider", "cookie-refresh", "--all", "--if-refused"])
    cli.cmd_cookie_refresh(thoth_dirs, args)
    stored = json.loads((thoth_dirs.credentials_dir / "gemini-web.cookies.json").read_text())
    assert stored["cookies"].startswith("__Secure-1PSID=a") and stored["source"] == "browser"
    assert applied and "accepted" in capsys.readouterr().out
    # The same day again: skipped, no second browser visit.
    cli.cmd_cookie_refresh(thoth_dirs, args)
    assert "skipped" in capsys.readouterr().out and len(applied) == 1


def test_ready_says_whether_the_install_failed_or_never_ran(thoth_dirs, monkeypatch):
    monkeypatch.setenv("THOTH_PREFIX", str(thoth_dirs.var / "prefix"))
    assert "not installed" in geminibrowser.ready(thoth_dirs)
    (thoth_dirs.etc / "state.json").write_text(json.dumps({"components": {"browser-view": {"version": "1"}}}))
    assert "did not finish" in geminibrowser.ready(thoth_dirs)
