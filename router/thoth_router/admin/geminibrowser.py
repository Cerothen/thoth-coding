"""Gemini Web cookies from a browser profile you signed in to once.

`thoth provider browser-login <name>` opens a plain Chromium (no automation
flags, no DevTools connection: Google refuses sign-in from automated browsers)
on the Hub's virtual screen with a profile kept for that provider. You sign in
to Google there and press Enter; the browser closes and Playwright reads the
cookies from the profile offline, without loading any page. Gemini-FastAPI then renews the short-lived cookie
itself every 10 minutes. When Google ends that session anyway (Gemini-FastAPI
reports the cookies refused), `cookie-refresh` opens Gemini in the same profile
once, in the same plain browser, and takes fresh cookies: at most once a day per provider, so the account
sees an ordinary browser visit, not a script.
"""

from __future__ import annotations

import json
import os
import pwd
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .. import geministatus
from .paths import Paths, read_env_file

DISPLAY = ":99"
REFRESH_EVERY_SECONDS = 24 * 3600
EXIT_MEANINGS = {3: "the browser profile is signed out of Google: sign in again (Sign in with browser)",
                 4: "timed out waiting for the Google sign-in"}


class BrowserError(RuntimeError):
    pass


def profile_dir(paths: Paths, name: str) -> Path:
    return paths.var / "gemini-browser" / name


def has_profile(paths: Paths, name: str) -> bool:
    return (profile_dir(paths, name) / "Default").is_dir()


def _dev_user(paths: Paths) -> str:
    return read_env_file(paths.thoth_env).get("THOTH_DEV_USER", "coder")


def playwright_dir(paths: Paths) -> Path:
    return Path(os.environ.get("THOTH_PREFIX", "/opt/thoth")) / "browser-view" / "playwright"


def _script(paths: Paths) -> Path:
    return paths.home / "templates" / "gemini-browser" / "cookies.mjs"


def _component_installed(paths: Paths, name: str) -> bool:
    try:
        state = json.loads((paths.etc / "state.json").read_text())
    except (OSError, ValueError):
        return False
    return bool(((state.get("components") or {}).get(name) or {}).get("version"))


def ready(paths: Paths) -> str:
    """Empty when a browser sign-in can run, else what is wrong and how to fix it."""
    if not (playwright_dir(paths) / "node_modules" / "playwright").is_dir():
        if _component_installed(paths, "browser-view"):
            return ("the browser view's install did not finish (no Playwright library): "
                    "re-run thoth install --components browser-view and check its output")
        return "the browser view is not installed: thoth install --components browser-view"
    if shutil.which("node") is None:
        return "node is not installed: thoth install --components node"
    if subprocess.run(["systemctl", "is-active", "--quiet", "thoth-xvfb"], check=False).returncode != 0:
        return ("the virtual screen (thoth-xvfb) is not running: see journalctl -u thoth-xvfb -n 30, "
                "then systemctl reset-failed thoth-xvfb && systemctl restart thoth-xvfb thoth-x11vnc")
    return ""


def harvest(paths: Paths, name: str, mode: str) -> str:
    """Runs the browser as the dev user; returns the Cookie header it took."""
    from .cli import cookie_header_from  # one parser for pasted and harvested cookies

    missing = ready(paths)
    if missing:
        raise BrowserError(missing)
    user = _dev_user(paths)
    entry = pwd.getpwnam(user)
    profile = profile_dir(paths, name)
    profile.mkdir(parents=True, exist_ok=True)
    os.chmod(profile.parent, 0o711)
    os.chown(profile, entry.pw_uid, entry.pw_gid)
    os.chmod(profile, 0o700)  # a signed-in Google session
    with tempfile.TemporaryDirectory(prefix="thoth-gemini-") as tmp:
        os.chown(tmp, entry.pw_uid, entry.pw_gid)
        output = Path(tmp) / "cookies.json"
        command = ["runuser", "-u", user, "--", "env", "-i", f"HOME={entry.pw_dir}", f"USER={user}",
                   "LANG=C.UTF-8", f"DISPLAY={DISPLAY}", f"THOTH_PLAYWRIGHT_DIR={playwright_dir(paths)}",
                   "PATH=/usr/local/bin:/usr/bin:/bin",
                   "node", str(_script(paths)), mode, str(profile), str(output)]
        # login streams to the terminal (or Hub job); refresh runs quietly.
        result = subprocess.run(command, check=False, timeout=1200,
                                capture_output=(mode != "login"), text=True)
        if result.returncode != 0:
            detail = EXIT_MEANINGS.get(result.returncode) or (
                (result.stdout or "") + (result.stderr or "")).strip()[-300:] or f"exit {result.returncode}"
            raise BrowserError(detail)
        header = cookie_header_from(output.read_text())
    if "__Secure-1PSID=" not in header:
        raise BrowserError("the browser returned no __Secure-1PSID cookie")
    return header


def store(paths: Paths, name: str, header: str) -> None:
    from .paths import write_private
    payload = {"cookies": header, "source": "browser",
               "imported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    write_private(paths.credentials_dir / f"{name}.cookies.json", json.dumps(payload))


def _state_file(paths: Paths) -> Path:
    return paths.credcheck_dir / "cookie-refresh.json"


def load_state(paths: Paths) -> dict[str, Any]:
    try:
        return json.loads(_state_file(paths).read_text())
    except (OSError, ValueError):
        return {}


def _save_state(paths: Paths, state: dict[str, Any]) -> None:
    _state_file(paths).parent.mkdir(parents=True, exist_ok=True)
    _state_file(paths).write_text(json.dumps(state, indent=2) + "\n")


def should_refresh(paths: Paths, name: str, force: bool, if_refused: bool, now: float | None = None) -> str:
    """Empty when a refresh should run now, else why not."""
    if not has_profile(paths, name):
        return "no browser profile (sign in once: thoth provider browser-login " + name + ")"
    if if_refused and name not in geministatus.refused():
        return "Google still accepts the cookies"
    last = load_state(paths).get(name, {}).get("attempted_at", 0)
    if not force and (now or time.time()) - last < REFRESH_EVERY_SECONDS:
        return "already tried in the last 24 h (use --force to try now)"
    return ""


def record(paths: Paths, name: str, ok: bool, detail: str) -> None:
    state = load_state(paths)
    state[name] = {"attempted_at": time.time(), "ok": ok, "detail": detail[:300]}
    _save_state(paths, state)


def wait_for_signin(name: str, since: float, seconds: int = 90, sleep=time.sleep) -> bool | None:
    """After new cookies: True/False once Gemini-FastAPI reports this client's
    sign-in (it restarts on new cookies), None if it said nothing in time."""
    for _ in range(max(1, seconds // 3)):
        try:
            data = json.loads(geministatus.STATUS_FILE.read_text())
            info = (data.get("clients") or {}).get(name) or {}
            if info.get("at", 0) >= since:
                return bool(info.get("ok"))
        except (OSError, ValueError):
            pass
        sleep(3)
    return None
