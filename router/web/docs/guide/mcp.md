# MCP servers

An MCP server gives Claude Code more tools, for example for GitHub, a database or a browser.

## Servers

Each Claude Code session starts the servers for itself. **Check now** asks Claude Code whether they work.

### Add a server

1. Press **Add MCP server** and pick one. You see what it can reach, how risky it is and how to set it up.
2. Fill in its values and press **Add**.
3. If it signs in with your account, choose **Sign in** from its menu.

**Another server** takes any npm or Python package, command or address.

> **Warning:** Only add servers that you trust. One that runs here has the rights of the user that runs Claude Code.

### Change a server

Stored values are hidden. Type a new one to replace it. Open Claude Code sessions use a change after a restart.

### When a server fails

Open its **Log** from the menu of the row. Every session writes there, and new lines appear by themselves.

## Thoth’s own server

Thoth has an MCP server too. It tells Claude Code about this installation: services, providers, usage, routing and sub-agents. Each client is known by its [key](clients.md#keys).

| Access | Meaning |
| --- | --- |
| **off** | The client doesn’t see the area |
| **read** | It sees the area |
| **write** | It may also make the changes listed under the area |
