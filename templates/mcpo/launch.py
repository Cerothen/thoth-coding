"""Starts the MCP bridge (mcp-proxy) for Open WebUI.

Every stdio server in the config is served as a native MCP server at
/servers/<name>/mcp. The bearer key comes from the environment
(MCP_PROXY_AUTH_TOKEN), never the command line, so it does not show up in
`ps` for other local users.
"""

import os
import sys

from mcp_proxy.__main__ import main

# Popped, so the servers it starts do not inherit the key (mcp-proxy drops its own variable too).
os.environ["MCP_PROXY_AUTH_TOKEN"] = os.environ.pop("MCPO_API_KEY")
sys.argv = [
    "mcp-proxy",
    "--host", "127.0.0.1",
    "--port", os.environ.get("MCPO_PORT", "8811"),
    # Servers need PATH, HOME and the like from the unit's environment.
    "--pass-environment",
    "--named-server-config", os.environ.get("MCPO_CONFIG", "/etc/thoth/mcpo/config.json"),
]
main()
