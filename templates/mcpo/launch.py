"""Starts mcpo with its API key from the environment instead of the command
line, so the key never shows up in `ps` for other local users."""

import os
import sys

from mcpo import app

sys.argv = [
    "mcpo",
    "--host", "127.0.0.1",
    "--port", os.environ.get("MCPO_PORT", "8811"),
    "--api-key", os.environ["MCPO_API_KEY"],
    # The key guards the docs and specs too, not only the tool calls.
    "--strict-auth",
    "--config", os.environ.get("MCPO_CONFIG", "/etc/thoth/mcpo/config.json"),
]
app()
