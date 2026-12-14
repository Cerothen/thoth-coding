"""Remaining usage per provider, without asking any provider anything.

Every figure here comes from this machine:
  - Subscription windows (Claude 5-hour and weekly, ChatGPT/Codex primary and
    secondary) are the rate-limit headers CLIProxyAPI already saw on real
    requests. It keeps the latest set per credential and serves it on its
    local management API, so reading it sends nothing upstream.
  - Metered cost is the router's own token ledger times the prices you set
    (`thoth provider set <name> --price-in X --price-out Y`, USD per 1M tokens).
  - Prepaid remaining is the amount you loaded (`--prepaid`) minus that cost
    since you set it: an estimate, since providers bill their own way.
Nothing polls a provider, so usage checks can never look like bot traffic.
"""

from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from .paths import Paths, read_env_file
from .store import Provider, load_catalog, load_providers

CLIPROXY_MANAGEMENT_URL = "http://127.0.0.1:8317/v0/management/auth-files"
LEDGER_FILE = Path("/var/lib/thoth/router/ledger.db")

_CLAUDE_WINDOWS = (("5h", "5-hour window"), ("7d", "Weekly window"))
_CODEX_WINDOWS = (("primary", "Short window"), ("secondary", "Weekly window"))


def _float(value: Any) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _epoch_iso(value: Any) -> str | None:
    number = _float(value)
    if number is None:
        return None
    return datetime.fromtimestamp(number, timezone.utc).isoformat(timespec="minutes")


def windows_from_signals(signals: dict[str, str], observed_at: str | None = None) -> dict[str, Any]:
    """Turns the rate-limit headers of a real response into windows and credits."""
    lower = {k.lower(): v for k, v in (signals or {}).items()}
    windows = []
    for key, label in _CLAUDE_WINDOWS:
        used = _float(lower.get(f"anthropic-ratelimit-unified-{key}-utilization"))
        status = lower.get(f"anthropic-ratelimit-unified-{key}-status")
        if used is None and not status:
            continue
        windows.append({"label": label, "used_percent": round(used * 100, 1) if used is not None else None,
                        "status": status or "", "resets_at": _epoch_iso(lower.get(f"anthropic-ratelimit-unified-{key}-reset"))})
    for key, label in _CODEX_WINDOWS:
        used = _float(lower.get(f"x-codex-{key}-used-percent"))
        if used is None:
            continue
        minutes = _float(lower.get(f"x-codex-{key}-window-minutes"))
        if minutes:
            label = f"{int(minutes // 60)}-hour window" if minutes < 1440 * 2 else f"{int(minutes // 1440)}-day window"
        resets = _epoch_iso(lower.get(f"x-codex-{key}-reset-at"))
        if not resets and _float(lower.get(f"x-codex-{key}-reset-after-seconds")) is not None:
            base = datetime.fromisoformat(observed_at).timestamp() if observed_at else time.time()
            resets = _epoch_iso(base + float(lower[f"x-codex-{key}-reset-after-seconds"]))
        windows.append({"label": label, "used_percent": round(used, 1),
                        "status": "limit reached" if lower.get("x-codex-limit-reached", "").lower() == "true" else "",
                        "resets_at": resets})
    credits = None
    if "x-codex-credits-balance" in lower or "x-codex-credits-unlimited" in lower:
        credits = {"balance": lower.get("x-codex-credits-balance", ""),
                   "unlimited": lower.get("x-codex-credits-unlimited", "").lower() == "true"}
    return {"windows": windows, "credits": credits}


def gateway_quotas(secrets: dict[str, str], timeout: float = 5.0) -> dict[str, dict[str, Any]]:
    """Auth file name -> last observed quota, from CLIProxyAPI's local management API."""
    try:
        response = httpx.get(CLIPROXY_MANAGEMENT_URL, timeout=timeout,
                             headers={"X-Management-Key": secrets.get("CLIPROXY_MANAGEMENT_KEY", "")})
        response.raise_for_status()
        files = response.json().get("files", [])
    except (httpx.HTTPError, ValueError):
        return {}
    return {f.get("name", ""): f.get("quota") or {} for f in files if isinstance(f, dict)}


def ledger_totals(ledger_file: Path, since: float) -> dict[str, dict[str, Any]]:
    """Requests and tokens per provider since a time, from the router's ledger (read-only)."""
    if not ledger_file.exists():
        return {}
    try:
        db = sqlite3.connect(f"file:{ledger_file}?mode=ro", uri=True, timeout=5)
        rows = db.execute(
            "SELECT provider, COUNT(*), SUM(COALESCE(input_tokens,0)), SUM(COALESCE(output_tokens,0)),"
            " MAX(CASE WHEN status < 400 THEN ts END) FROM requests WHERE ts >= ? GROUP BY provider", (since,)).fetchall()
        db.close()
    except sqlite3.Error:
        return {}
    return {r[0]: {"requests": r[1], "input_tokens": r[2] or 0, "output_tokens": r[3] or 0, "last_ok_ts": r[4]}
            for r in rows if r[0]}


def _cost(totals: dict[str, Any], provider: Provider) -> float:
    return round(totals.get("input_tokens", 0) / 1e6 * provider.price_in
                 + totals.get("output_tokens", 0) / 1e6 * provider.price_out, 4)


def _month_start(now: datetime) -> float:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()


def collect(paths: Paths, ledger_file: Path = LEDGER_FILE, now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or datetime.now(timezone.utc)
    catalog = load_catalog(paths)
    providers = load_providers(paths)
    secrets = read_env_file(paths.secrets_file)
    quotas = gateway_quotas(secrets) if any(catalog[p.type]["auth"] == "oauth" for p in providers) else {}
    month = ledger_totals(ledger_file, _month_start(now))
    day = ledger_totals(ledger_file, now.timestamp() - 86400)
    rows = []
    for provider in providers:
        spec = catalog[provider.type]
        row: dict[str, Any] = {"name": provider.name, "type": provider.type, "auth": spec["auth"],
                               "windows": [], "credits": None, "observed_at": None, "cost": None, "prepaid": None,
                               "requests_24h": day.get(provider.name, {}).get("requests", 0)}
        for auth_file in provider.auth_files:
            quota = quotas.get(auth_file) or {}
            parsed = windows_from_signals(quota.get("signals") or {}, quota.get("observed_at"))
            if parsed["windows"] or parsed["credits"]:
                row.update(parsed)
                row["observed_at"] = quota.get("observed_at")
                break
        if provider.price_in or provider.price_out:
            row["cost"] = {"currency": "USD", "month": _cost(month.get(provider.name, {}), provider),
                           "last_24h": _cost(day.get(provider.name, {}), provider),
                           "price_in": provider.price_in, "price_out": provider.price_out}
        if provider.prepaid:
            since = datetime.fromisoformat(provider.prepaid_since).timestamp() if provider.prepaid_since else 0
            spent = _cost(ledger_totals(ledger_file, since).get(provider.name, {}), provider)
            row["prepaid"] = {"loaded": provider.prepaid, "since": provider.prepaid_since, "spent": spent,
                              "remaining": round(provider.prepaid - spent, 2),
                              "estimate": not (provider.price_in or provider.price_out)}
        if spec["auth"] == "oauth" and not row["windows"]:
            row["note"] = ("Limits appear after the first request through the router"
                           if provider.type in ("claude", "chatgpt") else "This provider does not report its limits")
        rows.append(row)
    return rows


# ---------- token history (Hub: Routing and usage) ----------

HISTORY_RANGES = {"24h": (86400, 3600, "hour"), "7d": (7 * 86400, 86400, "day"), "30d": (30 * 86400, 86400, "day")}
HISTORY_GROUPS = ("provider", "model", "alias", "subagent")


def _subagent_names(aliases_to_agents: dict[str, list[str]], alias: str) -> tuple[str, str]:
    """(label, detail) for one alias in the per-sub-agent view."""
    agents = aliases_to_agents.get(alias) or []
    if agents:
        return ", ".join(sorted(agents)), f"model alias {alias}"
    if alias == "thoth-coordinator":
        return "main session (coordinator)", "thoth-coordinator"
    return f"no sub-agent ({alias})", "main session, background tasks or other clients"


def history(ledger_file: Path, group: str, range_name: str, aliases_to_agents: dict[str, list[str]] | None = None,
            now: float | None = None) -> dict[str, Any]:
    """Requests and tokens per group over a range, with a per-bucket token series.
    Sub-agents are told apart by the model alias each one uses (the router sees
    the alias, not the agent), so agents that share an alias share a row."""
    if group not in HISTORY_GROUPS or range_name not in HISTORY_RANGES:
        raise ValueError("unknown group or range")
    span, bucket, bucket_name = HISTORY_RANGES[range_name]
    now = now if now is not None else datetime.now(timezone.utc).timestamp()
    start = now - span
    buckets = span // bucket
    column = {"provider": "provider", "model": "model", "alias": "alias", "subagent": "alias"}[group]
    rows: list[tuple] = []
    if ledger_file.exists():
        try:
            db = sqlite3.connect(f"file:{ledger_file}?mode=ro", uri=True, timeout=5)
            rows = db.execute(
                f"SELECT {column}, CAST((ts - ?) / ? AS INTEGER), COUNT(*), SUM(COALESCE(input_tokens,0)),"
                " SUM(COALESCE(output_tokens,0)), SUM(outcome NOT IN ('ok', 'client-limit'))"
                f" FROM requests WHERE ts >= ? GROUP BY {column}, 2", (start, bucket, start)).fetchall()
            db.close()
        except sqlite3.Error:
            rows = []
    table: dict[str, dict[str, Any]] = {}
    for key, index, requests, tokens_in, tokens_out, errors in rows:
        key = key or "?"
        if group == "subagent":
            name, detail = _subagent_names(aliases_to_agents or {}, key)
        else:
            name, detail = key, ""
        row = table.setdefault(name, {"name": name, "detail": detail, "requests": 0, "input_tokens": 0,
                                      "output_tokens": 0, "errors": 0, "series": [0] * buckets})
        row["requests"] += requests
        row["input_tokens"] += tokens_in or 0
        row["output_tokens"] += tokens_out or 0
        row["errors"] += errors or 0
        if 0 <= index < buckets:
            row["series"][index] += (tokens_in or 0) + (tokens_out or 0)
    ordered = sorted(table.values(), key=lambda r: r["input_tokens"] + r["output_tokens"], reverse=True)
    note = ("Sub-agents are matched by the model alias they use; agents on the same alias share a row."
            if group == "subagent" else "")
    return {"group": group, "range": range_name, "bucket": bucket_name, "rows": ordered, "note": note}
