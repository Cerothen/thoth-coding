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
    # Stateless HTTP side: every request stands alone, so there is no
    # long-lived GET stream to break when Open WebUI hangs up (the SDK logged a
    # ClosedResourceError traceback each time). Each server is still one
    # process, so a Playwright browser keeps its pages between calls.
    "--stateless",
    "--named-server-config", os.environ.get("MCPO_CONFIG", "/etc/thoth/mcpo/config.json"),
]
main()
