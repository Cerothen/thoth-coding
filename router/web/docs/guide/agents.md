# Sub-agents and tool access

A sub-agent is a helper with instructions of its own, such as a reviewer. The coordinator hands work to it.

## Sub-agents

- **Description** tells the coordinator when to use it. Say what it is good at.
- **Model** is an [alias](routing.md#aliases), so the sub-agent follows your providers.
- **Instructions** is what it is told before every task.

New Claude Code sessions use a change. A sub-agent that came with Thoth can always go **Back to the original**, and a deleted one can be restored. Updates of Thoth leave your edited ones alone.

## Tool access

What Claude Code may do with each model: read files, change them, run commands, use the web. The narrower setting wins:

1. the sub-agent’s own
2. its model’s
3. **Everyone**

A change applies to the next tool call, in running sessions too.

> **Warning:** This guides models. It is not a sandbox: a command that is allowed can still do harm.

### Rules for single tools

One rule a line: a tool, or a tool with a pattern in brackets. `*` matches anything.

| Rule | Matches |
| --- | --- |
| `Bash(git push *)` | Every `git push` |
| `Edit(*/migrations/*)` | Changes in any `migrations` folder |
| `mcp__serena__*` | All tools of the MCP server `serena` |
