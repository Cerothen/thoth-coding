"""The Hub's Debug button: one paste-ready report of everything that went wrong,
with every key, password, token and email address redacted.

"Errors recorded" are those since the last reset (right-click on Debug), which
stores a timestamp; nothing is deleted.
"""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..admin import performance
from ..admin.paths import Paths, read_env_file
from . import logscan, services
from .. import geministatus

REDACTED = "[REDACTED]"
_GENERIC_SECRETS = [
    re.compile(r"\b(?:sk|thk|pk|rk|xai|AIza)[-_A-Za-z0-9]{12,}"),          # API keys
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}"),  # JWTs
    re.compile(r"\bya29\.[A-Za-z0-9_\-]+"),                                 # Google access tokens
    re.compile(r"(?i)(bearer\s+)\S+"),
    re.compile(r"(?i)([?&](?:code|state|token|key|access_token|refresh_token)=)[^&\s]+"),
]
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
JOURNAL_LINES = 3000  # scanned for error blocks; only those go in the report


def marker_file(paths: Paths) -> Path:
    return paths.hub_dir / "debug-since"


def errors_since(paths: Paths) -> float:
    try:
        return float(marker_file(paths).read_text().strip())
    except (OSError, ValueError):
        return 0.0


def reset(paths: Paths) -> float:
    now = time.time()
    marker_file(paths).parent.mkdir(parents=True, exist_ok=True)
    marker_file(paths).write_text(f"{now}\n")
    return now


def _known_secrets(paths: Paths) -> set[str]:
    """Every secret value thoth stores, so it can be cut out wherever it appears."""
    values: set[str] = set(read_env_file(paths.secrets_file).values())
    if paths.router_keys_file.exists():
        values.update(line.split()[-1] for line in paths.router_keys_file.read_text().splitlines() if line.strip())
    if paths.credentials_dir.exists():
        for file in paths.credentials_dir.iterdir():
            text = file.read_text(errors="replace").strip()
            try:
                data = json.loads(text)
                values.update(str(v) for k, v in data.items() if isinstance(v, str) and k != "imported_at")
                # A Cookie header: each cookie's value is a secret on its own too.
                for pair in str(data.get("cookies") or "").split(";"):
                    values.add(pair.partition("=")[2].strip())
            except ValueError:
                values.add(text)
    if paths.cliproxy_auth_dir.exists():
        for file in paths.cliproxy_auth_dir.glob("*.json"):
            try:
                data = json.loads(file.read_text())
            except (OSError, ValueError):
                continue
            values.update(str(v) for k, v in data.items()
                          if isinstance(v, str) and any(w in k.lower() for w in ("token", "key", "secret", "cookie")))
    return {v for v in values if len(v) >= 6}


def redact(text: str, known: set[str]) -> str:
    for value in sorted(known, key=len, reverse=True):
        text = text.replace(value, REDACTED)
    text = services.redact(text)
    for pattern in _GENERIC_SECRETS:
        text = pattern.sub(lambda m: (m.group(1) if m.groups() else "") + REDACTED, text)
    return _EMAIL.sub("[email]", text)


def _run(argv: list[str], timeout: int = 20) -> str:
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"({argv[0]} unavailable: {exc})"
    return (result.stdout + result.stderr).strip()


def _when(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC") if ts else "the start of the journal"


def _thoth_units() -> list[dict[str, str]]:
    out = _run(["systemctl", "list-units", "thoth-*", "--all", "--no-legend", "--plain", "--no-pager"])
    units = []
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) >= 4 and parts[0].startswith("thoth-"):
            units.append({"unit": parts[0], "load": parts[1], "active": parts[2], "sub": parts[3]})
    return units


def _ledger_errors(paths: Paths, since: float) -> list[str]:
    if not paths.ledger_file.exists():
        return []
    try:
        db = sqlite3.connect(f"file:{paths.ledger_file}?mode=ro", uri=True)
        columns = {row[1] for row in db.execute("PRAGMA table_info(requests)")}
        detail = "detail" if "detail" in columns else "NULL"
        rows = db.execute(
            "SELECT ts, client, alias, provider, model, status, outcome, input_tokens, output_tokens,"
            f" {detail} FROM requests"
            " WHERE ts >= ? AND outcome NOT IN ('ok', 'client-limit') ORDER BY ts DESC LIMIT 40", (since,)).fetchall()
        db.close()
    except sqlite3.Error as exc:
        return [f"(ledger unreadable: {exc})"]
    # cut-off = the reply hit its output or context limit (stop_reason max_tokens).
    return [f"{_when(r[0])} client={r[1]} alias={r[2]} provider={r[3]} model={r[4]} status={r[5]} outcome={r[6]}"
            f" tokens_in={r[7] if r[7] is not None else '?'} tokens_out={r[8] if r[8] is not None else '?'}"
            + (f"\n    error: {r[9]}" if r[9] else "")
            for r in rows]


def _file(path: Path, limit: int = 6000) -> str:
    try:
        return path.read_text(errors="replace")[:limit]
    except OSError:
        return "(missing)"


LOG_FILE_UNIT_LINES = 5000  # per service, newest kept


# Time ranges the Hub offers for the report and the log download.
WINDOW_SECONDS = {"15m": 15 * 60, "1h": 3600, "6h": 6 * 3600, "24h": 24 * 3600, "7d": 7 * 24 * 3600}
WINDOWS = ("auto", "reset", *WINDOW_SECONDS)
DEFAULT_WINDOW = "auto"


def window_start(paths: Paths, window: str, now: float | None = None) -> tuple[float, str]:
    """(start time, human description) for a report or log window.
    auto: the last 15 minutes or since the last clear, whichever is shorter."""
    now = time.time() if now is None else now
    cleared = errors_since(paths)
    if window == "reset":
        if cleared:
            return cleared, f"since the last clear ({_when(cleared)})"
        return now - WINDOW_SECONDS["7d"], "the last 7 days (never cleared)"
    if window == "auto":
        quarter_hour = now - WINDOW_SECONDS["15m"]
        if cleared > quarter_hour:
            return cleared, f"since the last clear ({_when(cleared)})"
        return quarter_hour, "the last 15 minutes"
    seconds = WINDOW_SECONDS.get(window)
    if seconds is None:
        raise ValueError(f"window must be one of {', '.join(WINDOWS)}")
    labels = {"15m": "15 minutes", "1h": "hour", "6h": "6 hours", "24h": "24 hours", "7d": "7 days"}
    return now - seconds, f"the last {labels[window]}"


def log_window(paths: Paths, window: str) -> tuple[str, str]:
    """(journalctl --since value, human description) for a log download."""
    start, described = window_start(paths, window)
    return f"@{int(start)}", described


def build_log_file(paths: Paths, window: str) -> tuple[str, str]:
    """Every thoth service's full log for the window, redacted. Returns (filename, text)."""
    since_arg, described = log_window(paths, window)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    lines = [f"# thoth service logs, {described}, written {_when(time.time())}",
             "# Keys, passwords, tokens and emails are redacted.", ""]
    for unit in _thoth_units():
        log = _run(["journalctl", "-u", unit["unit"], "--since", since_arg, "-n", str(LOG_FILE_UNIT_LINES),
                    "--no-pager", "-o", "short-iso"], timeout=60)
        lines += [f"===== {unit['unit']}: {unit['active']} ({unit['sub']}) =====", log or "(no entries)", ""]
    return f"thoth-logs-{stamp}.txt", redact("\n".join(lines), _known_secrets(paths))


def build_report(paths: Paths, failed_jobs: list[dict[str, Any]], attached_logs: str = "",
                 window: str = DEFAULT_WINDOW) -> str:
    """The paste-ready report for a time window (see window_start). With
    attached_logs (a file name from build_log_file), service logs are left
    out and the prompt points to it."""
    since, described = window_start(paths, window)
    since_arg = f"@{int(since)}"
    lines: list[str] = []
    add = lines.append

    add("I run thoth-coding (github.com/Cerothen/thoth-coding) in a Proxmox LXC. Please help me debug it.")
    add("Below is its debug report from the Thoth Hub. Keys, passwords, tokens and emails are redacted.")
    if attached_logs:
        add(f"The full service logs are in the attached file {attached_logs}; read them for the errors.")
    add("")
    add(f"# Thoth debug report, {_when(time.time())}")
    add(f"Time range: {described}, from {_when(since)}")
    add("")
    add("## System")
    os_release = dict(line.split("=", 1) for line in _file(Path("/etc/os-release")).splitlines() if "=" in line)
    add(f"- OS: {os_release.get('PRETTY_NAME', '?').strip(chr(34))}; kernel {_run(['uname', '-r'])}; "
        f"virtualization {_run(['systemd-detect-virt'])}")
    add(f"- Uptime: {_run(['uptime', '-p'])}")
    add("- Memory:\n```\n" + _run(["free", "-m"]) + "\n```")
    add("- Disk:\n```\n" + _run(["df", "-h", "/", "/opt", str(paths.var)]) + "\n```")
    add("- GPU:\n```\n" + _run(["nvidia-smi", "--query-gpu=name,driver_version,memory.used,memory.total",
                                 "--format=csv"]) + "\n```")
    add("")
    add("## thoth")
    add(f"- Release: {_file(paths.home / 'VERSION').strip() or 'from source'}")
    state = {}
    try:
        state = json.loads(_file(paths.etc / "state.json", 200000))
    except ValueError:
        pass
    components = state.get("components") or {}
    add("- Components: " + (", ".join(f"{n} {c.get('version', '?')}" for n, c in components.items()) or "none recorded"))
    add("- Failed units:\n```\n" + (_run(["systemctl", "--failed", "--no-legend", "--plain", "--no-pager"]) or "none") + "\n```")
    add("")
    add("## Services")
    for unit in _thoth_units():
        status = services.unit_status(unit["unit"])
        add(f"### {unit['unit']}: {unit['active']} ({unit['sub']}), restarts {status.get('NRestarts', '?')}")
        if attached_logs:
            continue
        journal = _run(["journalctl", "-u", unit["unit"], "--since", since_arg, "-n", str(JOURNAL_LINES),
                        "--no-pager", "-o", "json"], timeout=30)
        summary = logscan.summarize(logscan.parse_journal_json(journal))
        restarts = status.get("NRestarts", "0")
        if summary:
            add(summary)
        elif unit["active"] == "failed" or restarts not in ("", "0", "?"):
            # Something went wrong but logged nothing that looks like an error.
            tail = _run(["journalctl", "-u", unit["unit"], "-n", "15", "--no-pager", "-o", "short-iso"])
            add("No error lines found. Last log lines:\n```\n" + tail + "\n```")
        else:
            add("No warnings or errors.")
    add("")
    add("## Providers")
    try:
        creds = json.loads(_file(paths.hub_dir / "credentials.json", 200000))
    except ValueError:
        creds = {}
    rows = geministatus.overlay(creds.get("providers") or [])
    for row in rows:
        add(f"- {row.get('name')} ({row.get('type')}, tier {row.get('tier')}): {row.get('state')}"
            + (f"; last error: {row.get('last_error')}" if row.get("last_error") else ""))
    if not rows:
        add("- none configured (or never checked)")
    add("")
    add("## Router requests that failed or were cut off")
    errors = _ledger_errors(paths, since)
    add("```\n" + ("\n".join(errors) or "none") + "\n```")
    add("")
    add("## Request speed")
    add("```\n" + performance.as_text(performance.report(paths, "24h")) + "\n```")
    add("")
    add("## Hub commands that failed")
    if failed_jobs:
        for job in failed_jobs:
            add(f"### {job['title']} (exit {job['exit_code']})\n```\n" + job["output"][-4000:] + "\n```")
    else:
        add("none")
    add("")
    add("## Configuration")
    for path in (paths.providers_file, paths.etc / "hub.yaml", paths.thoth_env, paths.cliproxy_config):
        add(f"### {path}\n```\n{_file(path).strip() or '(empty)'}\n```")
    return redact("\n".join(lines), _known_secrets(paths))
