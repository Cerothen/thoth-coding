"""Signs a Hub user in to apps that keep their login in the browser's storage.

CloudCLI has no OIDC and no cookie: its page keeps a signed token in
localStorage. The agent makes that token the way CloudCLI does, and a page
served on CloudCLI's own address stores it (thoth_router/handoff.py).
"""

from __future__ import annotations

import secrets
import sqlite3
import time
from pathlib import Path

import httpx
import jwt

from ..admin.paths import Paths, read_env_file, set_env_value

CLOUDCLI_URL = "http://127.0.0.1:3001"
CLOUDCLI_USER = "thoth"
CLOUDCLI_PASSWORD = "CLOUDCLI_PASSWORD"  # its name in secrets.env
TOKEN_SECONDS = 7 * 24 * 3600  # what CloudCLI itself gives


class HandoffError(Exception):
    pass


def cloudcli_database(paths: Paths) -> Path:
    dev_user = read_env_file(paths.thoth_env).get("THOTH_DEV_USER", "coder")
    return Path(f"~{dev_user}").expanduser() / ".cloudcli" / "auth.db"


def _account_and_key(database: Path) -> tuple[tuple[int, str] | None, str]:
    """CloudCLI's one account, if it exists yet, and the key it signs tokens with."""
    try:
        con = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=5)
        try:
            account = con.execute("SELECT id, username FROM users WHERE is_active = 1 LIMIT 1").fetchone()
            key = con.execute("SELECT value FROM app_config WHERE key = 'jwt_secret'").fetchone()
        finally:
            con.close()
    except sqlite3.Error as exc:
        raise HandoffError(f"can't read CloudCLI's accounts: {exc}") from exc
    if not key or not key[0]:
        raise HandoffError("CloudCLI has no signing key yet; is it running?")
    return account, key[0]


def _create_account(paths: Paths) -> None:
    """CloudCLI gives its only account to the first visitor. Take it, with a password kept in secrets.env."""
    password = read_env_file(paths.secrets_file).get(CLOUDCLI_PASSWORD) or secrets.token_urlsafe(24)
    set_env_value(paths.secrets_file, CLOUDCLI_PASSWORD, password)
    try:
        response = httpx.post(f"{CLOUDCLI_URL}/api/auth/register", timeout=15,
                              json={"username": CLOUDCLI_USER, "password": password})
    except httpx.HTTPError as exc:
        raise HandoffError(f"CloudCLI does not answer: {exc or type(exc).__name__}") from exc
    if response.status_code != 200:
        raise HandoffError(f"CloudCLI refused a new account (HTTP {response.status_code})")


def cloudcli_token(paths: Paths) -> str:
    database = cloudcli_database(paths)
    account, key = _account_and_key(database)
    if not account:
        _create_account(paths)
        account, key = _account_and_key(database)
    if not account:
        raise HandoffError("CloudCLI has no account")
    now = int(time.time())
    return jwt.encode({"userId": account[0], "username": account[1], "iat": now, "exp": now + TOKEN_SECONDS},
                      key, algorithm="HS256")
