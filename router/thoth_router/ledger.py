"""SQLite ledger: one row per routed request, plus auth-failure signals that
the daily credential check reads."""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
  id INTEGER PRIMARY KEY,
  ts REAL NOT NULL,
  client TEXT, alias TEXT, backend TEXT, provider TEXT, model TEXT,
  status INTEGER, outcome TEXT,
  input_tokens INTEGER, output_tokens INTEGER,
  latency_ms INTEGER, escalated INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS requests_ts ON requests(ts);
CREATE TABLE IF NOT EXISTS auth_failures (
  provider TEXT PRIMARY KEY,
  count INTEGER NOT NULL,
  first_ts REAL, last_ts REAL, last_status INTEGER
);
"""


class Ledger:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_SCHEMA)
        # Added 26.12.14: the upstream's error text, so the debug report says why.
        columns = {row[1] for row in self._db.execute("PRAGMA table_info(requests)")}
        if "detail" not in columns:
            self._db.execute("ALTER TABLE requests ADD COLUMN detail TEXT")
            self._db.commit()

    def record(self, *, client: str, alias: str, backend: str, provider: str, model: str,
               status: int, outcome: str, input_tokens: int | None, output_tokens: int | None,
               latency_ms: int, escalated: bool = False, detail: str | None = None) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO requests (ts, client, alias, backend, provider, model, status, outcome,"
                " input_tokens, output_tokens, latency_ms, escalated, detail) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (time.time(), client, alias, backend, provider, model, status, outcome,
                 input_tokens, output_tokens, latency_ms, int(escalated), detail[:300] if detail else None))
            self._db.commit()

    def auth_failure(self, provider: str, status: int) -> int:
        """Counts consecutive 401/403s; returns the new count."""
        now = time.time()
        with self._lock:
            self._db.execute(
                "INSERT INTO auth_failures (provider, count, first_ts, last_ts, last_status)"
                " VALUES (?, 1, ?, ?, ?) ON CONFLICT(provider) DO UPDATE SET"
                " count = count + 1, last_ts = excluded.last_ts, last_status = excluded.last_status",
                (provider, now, now, status))
            self._db.commit()
            row = self._db.execute("SELECT count FROM auth_failures WHERE provider = ?", (provider,)).fetchone()
        return int(row[0])

    def auth_ok(self, provider: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM auth_failures WHERE provider = ?", (provider,))
            self._db.commit()

    def summary(self, hours: int = 24) -> dict:
        since = time.time() - hours * 3600
        with self._lock:
            rows = self._db.execute(
                "SELECT alias, provider, COUNT(*), SUM(COALESCE(input_tokens,0)), SUM(COALESCE(output_tokens,0)),"
                " SUM(outcome NOT IN ('ok', 'client-limit')), CAST(AVG(latency_ms) AS INTEGER), SUM(escalated)"
                " FROM requests WHERE ts >= ? GROUP BY alias, provider ORDER BY COUNT(*) DESC", (since,)).fetchall()
        return {
            "hours": hours,
            "rows": [
                {"alias": r[0], "provider": r[1], "requests": r[2], "input_tokens": r[3],
                 "output_tokens": r[4], "errors": r[5], "avg_latency_ms": r[6], "escalations": r[7]}
                for r in rows
            ],
        }
