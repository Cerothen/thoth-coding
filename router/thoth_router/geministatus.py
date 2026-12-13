"""Gemini Web sign-in results, as Gemini-FastAPI last saw them.

thoth's launcher (templates/gemini-fastapi/launch.py) writes each client's
result to /run/thoth-gemini/status.json; client ids are provider names.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

STATUS_FILE = Path(os.environ.get("THOTH_GEMINI_STATUS", "/run/thoth-gemini/status.json"))


def refused(status_file: Path | None = None) -> dict[str, str]:
    """Provider name -> why Google refused its cookies, for clients that failed to sign in."""
    try:
        data = json.loads((status_file or STATUS_FILE).read_text())
    except (OSError, ValueError):
        return {}
    clients = data.get("clients") if isinstance(data, dict) else None
    return {name: (info.get("error") or "sign-in failed")
            for name, info in (clients or {}).items()
            if isinstance(info, dict) and info.get("ok") is False}


def overlay(rows: list[dict[str, Any]], status_file: Path | None = None) -> list[dict[str, Any]]:
    """Marks gemini-web providers whose cookies Google refused as failing, whatever the last check said."""
    failed = refused(status_file)
    for row in rows:
        if row.get("type") == "gemini-web" and row.get("name") in failed and row.get("state") != "disabled":
            row["state"] = "failing"
            row["last_error"] = (f"Google refused the cookies ({failed[row['name']]}). With a browser "
                                 "sign-in, thoth takes fresh cookies from it (once a day); otherwise "
                                 f"use Sign in with browser, or thoth provider reauth {row['name']}")
    return rows
