# Clients and keys

A client is any program that uses the models: Claude Code, Open WebUI, a script.

## Connect a client

Fill in the **base address** and a key. Programs made for Anthropic use the first card, those made for OpenAI the second. As the model, give an [alias](routing.md#aliases).

## Keys

Give each program a key of its own. History, usage and the access to [Thoth’s own MCP server](mcp.md#thoths-own-server) are kept for each key.

1. Type a name and press **Create**.
2. Copy the key into the program.

Keys *From Thoth* belong to the services it installed and can’t be deleted. Deleting one of yours locks out the program that uses it.
