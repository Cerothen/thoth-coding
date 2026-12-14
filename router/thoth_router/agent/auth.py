"""Who is asking: Hub sessions from a password login, or a forward_auth header."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import threading
import time
from dataclasses import asdict, dataclass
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


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Sessions:
    """Hub sign-ins. With a file, they survive restarts of the agent (and of
    the whole LXC) until they expire or the user signs out. The file holds
    only SHA-256 digests of the cookies, root-only, so reading it does not
    give anyone a way in."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()
        self._load()

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            stored = json.loads(self.path.read_text())
            now = time.time()
            self._sessions = {digest: Session(**fields) for digest, fields in stored.items()
                              if fields.get("expires", 0) > now}
        except (OSError, ValueError, TypeError):
            log.warning("hub: could not read saved sign-ins from %s; everyone signs in again", self.path)
            self._sessions = {}

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as handle:
                json.dump({d: asdict(s) for d, s in self._sessions.items()}, handle)
            os.replace(temp, self.path)
        except OSError:
            log.exception("hub: could not save sign-ins")

    def create(self, user: str, method: str, hours: float) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self._lock:
            # Drop expired ones whenever someone signs in, so the file stays small.
            self._sessions = {d: s for d, s in self._sessions.items() if s.expires > now}
            self._sessions[_digest(token)] = Session(user, method, now + hours * 3600)
            self._save()
        return token

    def get(self, token: str) -> Session | None:
        if not token:
            return None
        digest = _digest(token)
        with self._lock:
            session = self._sessions.get(digest)
            if session and session.expires < time.time():
                del self._sessions[digest]
                self._save()
                return None
            return session

    def drop(self, token: str) -> None:
        with self._lock:
            if self._sessions.pop(_digest(token), None):
                self._save()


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
