"""Who is asking: Hub sessions from a password login, or a forward_auth header."""

from __future__ import annotations

import logging
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("thoth.hub")

PAM_SERVICE_FILE = Path("/etc/pam.d/thoth-hub")
MAX_FAILURES = 5
LOCKOUT_SECONDS = 600


@dataclass
class Session:
    user: str
    method: str
    expires: float


class Sessions:
    """In memory on purpose: restarting the agent signs everyone out."""

    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    def create(self, user: str, method: str, hours: float) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._sessions[token] = Session(user, method, time.time() + hours * 3600)
        return token

    def get(self, token: str) -> Session | None:
        if not token:
            return None
        with self._lock:
            session = self._sessions.get(token)
            if session and session.expires < time.time():
                del self._sessions[token]
                return None
            return session

    def drop(self, token: str) -> None:
        with self._lock:
            self._sessions.pop(token, None)


class LoginLimiter:
    """Locks an address out for a while after repeated wrong passwords."""

    def __init__(self) -> None:
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, peer: str) -> list[float]:
        cutoff = time.time() - LOCKOUT_SECONDS
        recent = [t for t in self._failures.get(peer, []) if t > cutoff]
        self._failures[peer] = recent
        return recent

    def locked(self, peer: str) -> bool:
        with self._lock:
            return len(self._recent(peer)) >= MAX_FAILURES

    def fail(self, peer: str) -> None:
        with self._lock:
            self._recent(peer).append(time.time())

    def clear(self, peer: str) -> None:
        with self._lock:
            self._failures.pop(peer, None)


def check_password(user: str, password: str) -> bool:
    """Checks a system account password through PAM (the agent runs as root)."""
    import pam  # imported here so tests can run without libpam

    service = "thoth-hub" if PAM_SERVICE_FILE.exists() else "login"
    return bool(pam.authenticate(user, password, service=service))
