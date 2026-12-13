"""Daily credential check: a cheap live request per provider plus an expiry
read. Results go to the hub (credentials.json); state changes go to the
webhook."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from . import notify
from .paths import Paths, read_env_file, write_private
from .render import upstream_model
from .store import Provider, load_catalog, load_providers, test_model
from .. import geministatus

EXPIRING_DAYS = 7
# Gemini Web cookies tend to need a fresh import after about a month.
COOKIE_MAX_AGE_DAYS = 30
REPEAT_AFTER_SECONDS = 24 * 3600


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, (int, float)):
        # Epoch seconds or milliseconds.
        return datetime.fromtimestamp(value / 1000 if value > 1e12 else value, timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def reauth_command(provider: Provider) -> str:
    return f"thoth provider reauth {provider.name}"


def router_auth_failures(paths: Paths) -> dict[str, int]:
    """Consecutive 401/403 counts the router saw since the last success."""
    if not paths.ledger_file.exists():
        return {}
    try:
        db = sqlite3.connect(f"file:{paths.ledger_file}?mode=ro", uri=True)
        rows = db.execute("SELECT provider, count FROM auth_failures").fetchall()
        db.close()
    except sqlite3.Error:
        return {}
    return {name: count for name, count in rows}


# The gateway reloads its config a moment after render writes it, so a test
# right after `provider add` can briefly see "unknown model".
_RELOAD_RETRIES = 10  # about 20 s: the gateway restarts when its config changes


GEMINI_FASTAPI_HEALTH = "http://127.0.0.1:8000/health"
GEMINI_UNIT = "thoth-gemini-fastapi"


def gemini_fastapi_error() -> str:
    """The last error Gemini-FastAPI logged, e.g. why Google refused the cookies."""
    try:
        result = subprocess.run(["journalctl", "-u", GEMINI_UNIT, "-n", "80", "-o", "cat", "--no-pager"],
                                capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in reversed(result.stdout.splitlines()):
        if "| ERROR" in line or "| CRITICAL" in line or "Error:" in line:
            # loguru lines look like "<time> | ERROR | where - message"
            return line.split(" - ", 1)[-1].strip()[:300]
    return ""


def wait_for_gemini_fastapi(seconds: int, sleep=time.sleep) -> bool:
    """A just-restarted Gemini-FastAPI needs a few seconds to sign in."""
    for _ in range(max(1, seconds // 2)):
        try:
            httpx.get(GEMINI_FASTAPI_HEALTH, timeout=5)
            return True
        except httpx.HTTPError:
            sleep(2)
    return False


def live_test(provider: Provider, spec: dict[str, Any], secrets: dict[str, str], sleep=time.sleep) -> tuple[bool, str]:
    model = test_model(spec, provider)
    if not model:
        return True, "no test model configured; skipped"
    kind = spec["cliproxy"]["kind"]
    if kind == "gemini-web" and not wait_for_gemini_fastapi(40, sleep):
        reason = gemini_fastapi_error() or f"see: journalctl -u {GEMINI_UNIT} -n 40"
        return False, (f"Gemini-FastAPI is not running ({reason}). If Google refused the cookies, "
                       f"import fresh ones: thoth provider reauth {provider.name}")
    detail = ""
    for attempt in range(_RELOAD_RETRIES):
        try:
            response = httpx.post(
                "http://127.0.0.1:8317/v1/chat/completions",
                headers={"authorization": f"Bearer {secrets.get('CLIPROXY_CLIENT_KEY', '')}"},
                json={"model": upstream_model(provider, kind, model), "max_tokens": 1,
                      "messages": [{"role": "user", "content": "ping"}]},
                timeout=60)
        except httpx.HTTPError as exc:
            detail = f"gateway unreachable: {type(exc).__name__}"
        else:
            if response.status_code < 300:
                return True, ""
            detail = f"HTTP {response.status_code}: {response.text[:160]}"
            if "model_not_found" not in response.text and "unknown provider" not in response.text:
                return False, detail
        if attempt < _RELOAD_RETRIES - 1:
            sleep(2)
    return False, detail


def oauth_files_state(paths: Paths, provider: Provider) -> tuple[str | None, str]:
    """Returns (expiry, error). Tokens with a refresh token renew themselves,
    so only a missing file or a token with no refresh token has an expiry."""
    if not provider.auth_files:
        return None, "no OAuth credential recorded; run the reauth command"
    expiry: str | None = None
    for name in provider.auth_files:
        file = paths.cliproxy_auth_dir / name
        if not file.exists():
            return None, f"auth file {name} is missing"
        try:
            data = json.loads(file.read_text())
        except (OSError, ValueError):
            return None, f"auth file {name} is empty or not JSON; run the reauth command"
        if not isinstance(data, dict):
            return None, f"auth file {name} is not a credential; run the reauth command"
        if data.get("disabled"):
            return None, f"auth file {name} is disabled in CLIProxyAPI"
        if not data.get("refresh_token"):
            expires = _parse_time(data.get("expired") or data.get("expires_at"))
            if expires:
                expiry = expires.isoformat()
    return expiry, ""


def check_provider(paths: Paths, provider: Provider, spec: dict[str, Any], secrets: dict[str, str],
                   auth_failures: dict[str, int], previous: dict[str, Any], run_live: bool = True) -> dict[str, Any]:
    row: dict[str, Any] = {
        "name": provider.name, "type": provider.type, "auth": spec["auth"], "tier": provider.tier,
        "reauth_cmd": reauth_command(provider), "last_ok": previous.get("last_ok"),
        "expires_at": None, "cookie_age": None, "last_error": "", "last_live": previous.get("last_live"),
    }
    if not provider.enabled:
        row["state"] = "disabled"
        return row

    errors: list[str] = []
    expires: datetime | None = None
    if spec["auth"] == "oauth":
        expiry, error = oauth_files_state(paths, provider)
        if error:
            errors.append(error)
        expires = _parse_time(expiry)
    elif spec["auth"] == "cookie":
        cookie_file = paths.credentials_dir / f"{provider.name}.cookies.json"
        if cookie_file.exists():
            stored = json.loads(cookie_file.read_text())
            if not stored.get("cookies"):
                errors.append("saved in the old two-cookie form, which Google now refuses; "
                              f"import the whole Cookie header: thoth provider reauth {provider.name}")
            imported = _parse_time(stored.get("imported_at"))
            if imported:
                row["cookie_age"] = f"{(_now() - imported).days} days"
                expires = imported + timedelta(days=COOKIE_MAX_AGE_DAYS)
        else:
            errors.append("cookie file missing")
    else:
        if not (paths.credentials_dir / f"{provider.name}.key").exists():
            errors.append("API key file missing")

    if spec["auth"] == "cookie" and provider.name in geministatus.refused():
        errors.append(f"Google refused the cookies ({geministatus.refused()[provider.name]}); "
                      f"sign in again: thoth provider browser-login {provider.name} "
                      f"(or paste cookies: thoth provider reauth {provider.name})")

    if auth_failures.get(provider.name, 0) >= 3:
        errors.append(f"router saw {auth_failures[provider.name]} auth failures in a row")

    if run_live and not errors:
        ok, detail = live_test(provider, spec, secrets)
        row["last_live"] = _now().isoformat(timespec="minutes")
        if ok:
            row["last_ok"] = _now().isoformat(timespec="minutes")
        else:
            errors.append(detail)

    if expires:
        row["expires_at"] = expires.date().isoformat()
    if errors:
        row["state"] = "failing"
        row["last_error"] = "; ".join(errors)
    elif expires and expires < _now():
        row["state"] = "failing"
        row["last_error"] = "credential expired"
    elif expires and expires - _now() < timedelta(days=EXPIRING_DAYS):
        row["state"] = "expiring"
    else:
        row["state"] = "ok"
    return row


def decide_alerts(rows: list[dict[str, Any]], alerts: dict[str, Any], now: float) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Alert on every state change, and once a day while expiring or failing.
    No repeat for an unchanged state inside 24 h."""
    events = []
    new_alerts = dict(alerts)
    for row in rows:
        previous = alerts.get(row["name"], {})
        changed = previous.get("state") != row["state"]
        bad = row["state"] in ("expiring", "failing")
        stale = now - previous.get("alerted_at", 0) >= REPEAT_AFTER_SECONDS
        first_seen_ok = not previous and row["state"] in ("ok", "disabled")
        if (changed and not first_seen_ok) or (bad and stale):
            events.append({
                "event": f"credential.{row['state']}", "provider": row["type"], "name": row["name"],
                "state": row["state"], "expires_at": row.get("expires_at"), "last_error": row.get("last_error"),
                "reauth_cmd": row.get("reauth_cmd"), "hub_url": "",
            })
            new_alerts[row["name"]] = {"state": row["state"], "alerted_at": now}
        elif changed:
            new_alerts[row["name"]] = {"state": row["state"], "alerted_at": previous.get("alerted_at", 0)}
    return events, new_alerts


# Subscription logins (OAuth, Gemini Web cookies) are checked the way a person
# uses them, not like a bot: a scheduled run sends no test prompt when real
# traffic already proved the login works, and otherwise at most one every few
# days. A test after auth failures waits an hour between tries.
SUBSCRIPTION_AUTH = ("oauth", "cookie")
SCHEDULED_LIVE_EVERY = timedelta(days=3)
QUICK_LIVE_EVERY = timedelta(hours=1)


def should_run_live(spec: dict[str, Any], previous: dict[str, Any], scheduled: bool, quick: bool,
                    recent_ok_ts: float | None) -> tuple[bool, str | None]:
    """(send a live test?, last_ok to record instead)."""
    last_live = _parse_time(previous.get("last_live"))
    if quick:
        return not (last_live and _now() - last_live < QUICK_LIVE_EVERY), None
    if not scheduled or spec["auth"] not in SUBSCRIPTION_AUTH:
        return True, None
    if recent_ok_ts:
        return False, datetime.fromtimestamp(recent_ok_ts, timezone.utc).isoformat(timespec="minutes")
    return not (last_live and _now() - last_live < SCHEDULED_LIVE_EVERY), None


def run_check(paths: Paths, only: list[str] | None = None, quick: bool = False,
              scheduled: bool = False) -> list[dict[str, Any]]:
    catalog = load_catalog(paths)
    providers = load_providers(paths)
    secrets = read_env_file(paths.secrets_file)
    failures = router_auth_failures(paths)

    status_file = paths.hub_dir / "credentials.json"
    previous_rows = {}
    if status_file.exists():
        previous_rows = {r["name"]: r for r in json.loads(status_file.read_text()).get("providers", [])}

    from .usage import LEDGER_FILE, ledger_totals
    recent = ledger_totals(LEDGER_FILE, time.time() - 86400) if scheduled else {}
    rows = []
    for provider in providers:
        wanted = (not only or provider.name in only) and (not quick or failures.get(provider.name, 0) > 0)
        if not wanted and provider.name in previous_rows:
            rows.append(previous_rows[provider.name])
            continue
        previous = previous_rows.get(provider.name, {})
        spec = catalog[provider.type]
        live, proven_ok = should_run_live(spec, previous, scheduled, quick,
                                          recent.get(provider.name, {}).get("last_ok_ts"))
        row = check_provider(paths, provider, spec, secrets, failures, previous, run_live=live)
        if proven_ok and row["state"] != "failing":
            row["last_ok"] = proven_ok
        rows.append(row)

    write_private(status_file, json.dumps({"checked_at": _now().isoformat(timespec="seconds"),
                                            "providers": rows}, indent=2), 0o644)

    alerts_file = paths.credcheck_dir / "alerts.json"
    alerts = json.loads(alerts_file.read_text()) if alerts_file.exists() else {}
    events, new_alerts = decide_alerts(rows, alerts, time.time())
    thoth_env = read_env_file(paths.thoth_env)
    for event in events:
        event["hub_url"] = f"http://{thoth_env.get('THOTH_HUB_HOST', 'localhost')}:4000/"
        notify.send(paths, event)
    write_private(alerts_file, json.dumps(new_alerts, indent=2))
    return rows
