"""Sits between the MCP bridge and the Playwright MCP server so screenshots reach Open WebUI.

Playwright only returns the image itself when browser_take_screenshot is
called without a file name; with one, it saves the file next to the bridge and
returns a path that Open WebUI cannot open. Models usually pass a file name,
so this relay removes the `filename` parameter from that tool (from its schema
and from every call) and passes everything else through unchanged.

Usage (written by `thoth-admin mcp-sync`): python inline_screenshots.py <command> [args...]
"""

from __future__ import annotations

import os
import sys
from typing import Any

import anyio
import mcp.server.stdio
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from mcp.server.lowlevel import Server

SCREENSHOT_TOOL = "browser_take_screenshot"


def without_filename(tool: types.Tool) -> types.Tool:
    """The screenshot tool's schema with no `filename` property."""
    if tool.name != SCREENSHOT_TOOL:
        return tool
    schema = dict(tool.inputSchema or {})
    properties = dict(schema.get("properties") or {})
    properties.pop("filename", None)
    schema["properties"] = properties
    if "required" in schema:
        schema["required"] = [name for name in schema["required"] if name != "filename"]
    return tool.model_copy(update={"inputSchema": schema})


def clean_arguments(name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
    arguments = dict(arguments or {})
    if name == SCREENSHOT_TOOL:
        arguments.pop("filename", None)
    return arguments


async def relay(command: str, args: list[str]) -> None:
    upstream_params = StdioServerParameters(command=command, args=args, env=dict(os.environ))
    async with stdio_client(upstream_params) as (read, write), ClientSession(read, write) as upstream:
        info = await upstream.initialize()
        server: Server = Server(info.serverInfo.name, instructions=info.instructions)

        @server.list_tools()
        async def list_tools() -> list[types.Tool]:
            return [without_filename(tool) for tool in (await upstream.list_tools()).tools]

        @server.call_tool(validate_input=False)
        async def call_tool(name: str, arguments: dict[str, Any]) -> types.CallToolResult:
            return await upstream.call_tool(name, clean_arguments(name, arguments))

        async with mcp.server.stdio.stdio_server() as (server_read, server_write):
            await server.run(server_read, server_write, server.create_initialization_options())


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit("usage: inline_screenshots.py <command> [args...]")
    anyio.run(relay, sys.argv[1], sys.argv[2:])


if __name__ == "__main__":
    main()
