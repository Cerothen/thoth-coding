"""Starts Gemini-FastAPI (run.py in the working directory) so that cookies
Google refuses do not crash it.

Upstream exits at start when no client can sign in, and systemd then gives
up after a few restarts. Here it keeps serving (requests fail with an error
until fresh cookies are imported) and records each client's sign-in result
in /run/thoth-gemini/status.json, which the Hub and `thoth provider test`
read to show "re-auth needed" for that provider.
"""

import json
import os
import runpy
import sys
import time
from pathlib import Path

sys.path.insert(0, os.getcwd())  # run.py and the app package live there

from loguru import logger  # noqa: E402

from app.services import client as client_module  # noqa: E402
from app.services import pool as pool_module  # noqa: E402

STATUS = Path(os.environ.get("THOTH_GEMINI_STATUS", "/run/thoth-gemini/status.json"))
clients: dict[str, dict] = {}


def write_status() -> None:
    try:
        STATUS.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATUS.with_suffix(".tmp")
        tmp.write_text(json.dumps({"clients": clients, "updated_at": time.time()}, indent=2))
        os.chmod(tmp, 0o644)  # client ids and error messages only, no cookies
        tmp.replace(STATUS)
    except OSError as exc:
        logger.warning(f"thoth: could not write {STATUS}: {exc}")


original_client_init = client_module.GeminiClientWrapper.init


async def client_init(self, *args, **kwargs):
    client_id = getattr(self, "id", "?")
    try:
        result = await original_client_init(self, *args, **kwargs)
    except Exception as exc:
        clients[client_id] = {"ok": False, "error": str(exc)[:300] or type(exc).__name__, "at": time.time()}
        write_status()
        raise
    clients[client_id] = {"ok": True, "error": "", "at": time.time()}
    write_status()
    return result


original_pool_init = pool_module.GeminiClientPool.init


async def pool_init(self):
    try:
        await original_pool_init(self)
    except RuntimeError as exc:
        logger.error(f"thoth: {exc}. Serving anyway: requests fail until fresh cookies are "
                     "imported (thoth provider reauth <name>).")


client_module.GeminiClientWrapper.init = client_init
pool_module.GeminiClientPool.init = pool_init

runpy.run_path("run.py", run_name="__main__")
