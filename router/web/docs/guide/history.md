# History

What went through the router, from every client.

## Running now

The requests that are being answered, with the first words of the answer. **Stop** ends one: the client gets an error that says so.

## Sessions

Each Claude Code session with its prompts, replies, tool calls and sub-agents. Open one that is **Live** to follow it.

- **Stop this turn** ends what the session is doing.
- **Stop this sub-agent** ends only that one.
- **Let it go on** takes a stop back.

## Requests

One line for each prompt. If a prompt led to several requests, for example from sub-agents, the line opens a list of them. **Show older ones** loads more.

*Tokens per second* is how fast the reply was written. Open a request to see its **Speed**: for the local model also how long it waited, loaded and read the prompt, and how busy the machine was. More under [Performance](performance.md).

Text is shortened to a few KB, compressed after 7 days and deleted after 31.
