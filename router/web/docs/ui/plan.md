# Plan of the Hub

```
Goal     Look after a Thoth server: what runs, who is signed in, where requests go, what they cost.
Kinds    provider · alias · agent (sub-agent) · access (tool access) · mcp · thothmcp · service
Links    alias → provider: LinkList, ordered · alias → alias: PickLink · agent → alias: PickLink
Pages    Overview · History · Usage | Providers · Routing · Sub-agents · MCP servers | Services · Clients · Settings · Help
Windows  job · terminal · chat · browser · logs · request · session · update · debug report
```

`src/app/tree.tsx` is the map, `src/app/types.ts` what the server answers.

## Where the Hub departs from the guide

Decided by Cerothen:

| Guide | Hub | Why |
| --- | --- | --- |
| Four languages | English. All texts are in `src/locales/en.json`, so another language is one more file and a line in `LANGUAGES` | Wanted so |
| Teal as the main colour | Thoth blue, from `branding/` | It is the colour of the logo |
| Theme and language for each person | One choice for everyone, kept on the server in `hub.yaml` | The Hub has one shared look |
| Pages in the sidebar | Terminal, logs, chat and the browser view are windows over the page | They belong to an item and are used in passing |
| Status in lists | Service cards on the Overview; the Services page is a list | Seen at a glance |
| Errors in plain words only | A plain sentence, then the original message behind a link, with a copy button | It is needed to find the cause |

Following from what the Hub is:

- It asks the server again every few seconds (`refetchInterval`) instead of holding a WebSocket open. Only the terminal, the browser view, chat and logs stream.
- Saving some items starts a command. Its window takes the place of the editor.
- Addresses are after the `#`, because the router's API has the paths, and the Hub is served from `/` and `/hub/`.
- The sign-in page is a plain file of the router (`static/login.html`), so that signing in works even if the app wasn't built. It has no help.
- `rules` are in the pages: hardly two of them check the same thing.
