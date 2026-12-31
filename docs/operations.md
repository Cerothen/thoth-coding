# Operations

## Files

| Path | Contents |
| --- | --- |
| `/opt/thoth/app/<version>` | this repository at a release; `current` is active |
| `/opt/thoth/<service>/<version>` | service binaries and venvs; `current` is active |
| `/etc/thoth/secrets.env` | generated secrets (mode 600): router keys, CLIProxyAPI keys, code-server password |
| `/etc/thoth/providers.yaml` | providers you added (no secrets) |
| `/etc/thoth/credentials/` | API keys and Gemini cookies, one file per provider (mode 600) |
| `/var/lib/thoth/cliproxyapi/auth` | OAuth tokens (mode 700, gateway user only) |
| `/etc/thoth/routes.yaml` | generated alias chains (edit `/etc/thoth/aliases.yaml` to customise aliases) |
| `/etc/thoth/backups/` | snapshots taken before every provider change |
| `/var/lib/thoth/router/ledger.db` | per-request ledger shown on the hub |
| `/var/log/thoth/` | install logs |

## OAuth on a headless LXC

`thoth provider add claude|chatgpt|grok|antigravity` (or Add provider in the
Hub) prints a login link. After you sign in, the browser lands on a
`http://localhost:<port>/...` address that fails to load: copy that full address
from the address bar and paste it at the prompt (or the Hub's input box). thoth
delivers it to the waiting login. An SSH tunnel (`ssh -L <port>:127.0.0.1:<port>
root@<lxc-ip>`) also still works.

## Thoth Hub

`http://<lxc-ip>:4000/`. The sidebar has these pages:

| Page | What is there |
|---|---|
| Overview | Health, what is running, limits, and a card per service |
| History | Calls running now, Claude Code sessions, all requests |
| Usage | Limits and balances, tokens over time, tool usage |
| Providers, Routing, Sub-agents, MCP servers | What answers requests, and what Claude Code may use |
| Services | Status, log, configuration, secrets, start/stop/restart, root terminal |
| Clients | How to connect an app, router keys |
| Settings | Theme, sign-in, updates, alerts, debug report |

- **Ctrl+K** finds any page, setting, item or help article. **Help** on each page and
  window opens its article.
- A red number in the sidebar counts what needs attention there. The error itself is one
  click away under **Show the original message**.
- A row has one or two buttons and a **More** menu; editing happens in a window over the
  page. Tick rows to edit, test, restart or remove several at once. In a bulk edit,
  fields left on "Keep as it is" stay as they are per row, and provider and alias changes
  are all checked before the first one runs.
- Theme, light or dark, and language are kept on the server (`appearance` in
  `/etc/thoth/hub.yaml`) and are the same for everyone and every browser. Texts are
  English for now; they are all in `router/web/src/locales/en.json`.
- **Settings, Debug report** builds a redacted debug report. Its time range defaults to the
  last 15 minutes or since the errors were last cleared, whichever is shorter, and goes up
  to 7 days. Lines logged while systemd stops a service are left out.

The privileged work runs in `thoth-hub-agent` (root, Unix socket only); the router itself
stays unprivileged.

The Hub is a web app in `router/web` (React and Mantine; its UI rules are in
`router/web/docs/ui`). Releases bring it built. `install.sh --from-source` builds it with
npm; by hand: `cd router/web && npm ci && npm run check && npm run build`.

Sign-in:

- System password through PAM, for the users in `thoth hub login-users`
  (default `root`). Five wrong passwords lock that address out for 10 minutes.
  If root has no password yet, set one with `passwd`.
- Or an OpenID Connect provider (Authentik, Authelia, Keycloak, Google, ...). In the
  Hub: Settings, Sign-in. Or:
  `thoth hub oidc on --issuer https://auth.example.com --client-id thoth
  --client-secret-file <file> --public-url https://<host>/hub/ --allowed-users you`
  - Register `<public-url>/oidc/callback` as the redirect URI (`thoth hub show` prints it).
  - Only `--allowed-users` (user name, verified e-mail or subject id) and
    `--allowed-groups` get in, and they get full control, like the password sign-in.
    If people can pick their own user name at the provider, list subject ids or groups.
  - Google sends no user name or groups: list e-mail addresses and add `--user-claim email`.
  - The issuer must be https. For a private CA add `--ca-file <path>`.
  - Password sign-in: on by default. Turn it off on the same page, which only works
    while you are signed in with OIDC, or with `thoth hub oidc --password-login off`.
    If the provider is down, run `thoth hub oidc --password-login on` on the machine.
    Turning OIDC off also brings the password back.
  - Open WebUI is set up with the same provider and client (`--openwebui off` to leave
    it alone; it restarts when these settings change). Register its redirect URI too:
    `https://<host>/oauth/oidc/login/callback`. If it isn't at the root of the Hub's
    address, set `--openwebui-url`. It signs in to the existing account with the same
    e-mail address and never creates one. It doesn't check that the provider verified
    that address, so use a provider where people can't pick any address they like.
    The settings are in `/etc/thoth/env/open-webui-oidc.env`.
  - Sign out ends the Hub session, not the one at the provider. Someone taken off the
    list keeps an open Hub session until it expires (`--session-hours`, default 12).
- Or your reverse proxy's forward_auth header:
  `thoth hub forward-auth on --trusted-proxies <proxy-ip> --allowed-groups admins`
  (`--user-header`/`--groups-header` default to `Remote-User`/`Remote-Groups`).
  The header is only trusted from the listed proxy addresses.

Exposure: Ollama, CLIProxyAPI and Gemini-FastAPI listen on loopback by default,
the rest on `--bind`. `thoth expose <service> all|local|default` (or the service's
window in the Hub) changes one service and restarts it. Ollama has no authentication.

MCP servers: the Hub's MCP servers page manages the dev user's Claude Code MCP
servers (`claude mcp ...` under the hood). The catalog (`mcp.d/`, 30+ presets:
local files and Git, Fetch, Memory, browsers, GitHub/GitLab/Gitea/Forgejo,
cloud (AWS, Azure, Google, Cloudflare, Microsoft admin), Kubernetes, Docker,
Terraform, databases, Supabase, Jira/Confluence, Linear, Figma, Notion, Slack,
Sentry, Datadog, Grafana, Stripe) shows each one's risk level, concerns, the
access it needs and how to create its credentials, and starts from safe
defaults (read-only modes, scoped tokens, live Stripe keys refused, Docker
through a GET-only socket proxy, Fetch's internal-address guard kept on).
Critical ones need an explicit confirmation. Add one per account (e.g.
`gitea-work`, `gitea-home`). Any other server: Custom (a command, an npx/uvx
package or a URL, with env, headers and an optional OAuth client). Remote
servers without a token sign in with OAuth: Sign in on the row (or
`thoth mcp login <name>`), open the link, and paste the localhost address back
if the browser cannot load it. Secrets reach Claude Code through private
files, never a command line. CLI: `thoth mcp catalog|show|add|add-custom|login`.
Disabled servers are kept in
`/etc/thoth/mcp-disabled.json`. Logs come from each session's
`~/.cache/claude-cli-nodejs/*/mcp-logs-<server>/`.

Browser view: with the `browser-view` component (full profile), Playwright's
Chromium runs headed on Xvfb `:99`; x11vnc serves it on 127.0.0.1:5900 and the
Hub's "Watch the browser" button relays it (view-only by default).

Untrusted certificates: `playwright` keeps certificate checks on. A second
server, `playwright-insecure`, accepts self-signed and private-CA certificates
(`--ignore-https-errors`) with its own fresh profile each session. The
`untrusted-browser-guard.sh` hook makes Claude Code ask before such a browser
opens a site by hostname; a site given by IP address (lab gear, self-signed by
nature) opens without asking. Ask rules (`permissions.ask` in
`~/.claude/settings.json`) also cover its `browser_evaluate` and
`browser_run_code`, which run page JavaScript. Clicking a link on a page does
not ask. It is not shared with Open WebUI, which cannot ask. The Playwright
preset's "Accept untrusted certificates"
option adds the same rules for an extra instance.

Root terminal (xterm.js) in the Hub (Services): off by default, `thoth hub terminal on`.
Settings live in `/etc/thoth/hub.yaml`; `thoth hub show` prints them.

## HTTPS front door (Caddy)

Caddy listens on 443 with a self-signed certificate (`/etc/thoth/caddy/tls.crt`,
SANs: the LXC's hostname and IPv4 addresses); port 80 only redirects to it.
Every service keeps its own port too; close one with `thoth expose <service> local`.
The Hub's cards open the HTTPS address and list the port as "Direct port".

| URL | Goes to |
| --- | --- |
| `https://<host>/` | Open WebUI (127.0.0.1:3000) |
| `https://<host>/hub/` | Thoth Hub (127.0.0.1:4000, `/hub` stripped) |
| `https://<host>/v1/...`, `/mcp` | thoth-router API and the thoth MCP server |
| `https://<host>/code/` | code-server (127.0.0.1:8080, `/code` stripped), after Hub sign-in |
| `https://<host>/proxy/` | CLIProxyAPI (127.0.0.1:8317, `/proxy` stripped); `/v0/management` and `/v8/management` also go there for its panel |
| `https://<host>/proxyadmin` | after Hub sign-in: signs in to the CLIProxyAPI panel and opens `/proxy/management.html` |
| `https://<host>/searxng/` | SearXNG (127.0.0.1:8888, prefix kept, `X-Script-Name: /searxng`), after Hub sign-in |
| `https://<host>:3443/` | CloudCLI (127.0.0.1:3001), after Hub sign-in; `/cloudcli` redirects there |

- CloudCLI has its own port because it has no base-path setting: its pages load
  `/assets`, `/api` and `/ws` from the site root, and `/api` belongs to Open WebUI.
- `/code/` and `/searxng/`: Caddy asks the Hub (`/gate`) on every request and sends
  you to the Hub's sign-in page if needed, then back. For code-server, thoth signs in
  with its password once and Caddy passes that session on (`CODE_SERVER_SESSION` in
  `secrets.env`). The direct port 8080 still asks for the password, and port 8888
  listens on loopback only. The Hub's own cookie is not passed to either app.
- CLIProxyAPI panel: open it through `/proxyadmin`. That page stores a placeholder
  key for the panel; Caddy checks your Hub sign-in on each panel request and puts the
  real management key in. Other clients can still send the key themselves.
- CloudCLI: `/.thoth/login` on port 3443 stores a CloudCLI token (7 days) in the
  browser after the Hub check, and a browser new to it is sent there first. With no
  account yet, thoth creates `thoth` with `CLOUDCLI_PASSWORD` from `secrets.env`.
  Signing out of the Hub does not end a CloudCLI token that was already given.
- Both depend on how those apps store their login. If an update changes that, they show
  their own sign-in form again, and the management key or CloudCLI password still works.
- Routes follow the installed components; installing one more refreshes Caddy.
- Trust the certificate once per device (Hub, Caddy card, Certificate), so the
  Claude Code panel in code-server and service workers work.
- `thoth https` lists the URLs; `thoth https renew` makes a new certificate
  (also made automatically when the hostname or IPs change).
- With Caddy installed, CLIProxyAPI management `allow-remote` is on;
  the management key, or the Hub sign-in on `/proxyadmin`, still guards it.
- forward_auth: requests through Caddy reach the router from 127.0.0.1. Don't add
  127.0.0.1 to `trusted_proxies` unless only your own proxy can reach port 443.
- Hosts that predate Caddy: `thoth install --components caddy` (later updates
  install new components by themselves).

## code-server's own HTTPS (optional)

Off by default: Caddy serves code-server at `https://<host>/code/`.
`thoth code-server tls on` makes code-server serve `https://<host>:8080` itself
with its own self-signed certificate (`/etc/thoth/code-server/tls.crt`,
download it from the code-server card); Caddy then proxies to it over HTTPS.
`thoth code-server tls renew` makes a new one, `off` goes back to plain HTTP.

## Thoth MCP server

Claude Code gets an MCP server named `thoth` (`http://127.0.0.1:4000/mcp`,
added with the claude-code router key). It answers questions about this
install: services and versions, providers, usage limits and costs, routing,
sub-agents and MCP servers. What each client may see or change is set in the
Hub's MCP servers page, Thoth's own server, Edit (stored in `/etc/thoth/mcp-access.yaml`): per area,
`off`, `read` or `write`, read-only for everyone by default. Clients are told
apart by their router key, so give another tool its own key
(`thoth key add <name>`) and add the server there with
`Authorization: Bearer <key>`. Changes made through it are logged by
`thoth-hub-agent`.

## MCP servers in every app

Claude Code's list (`~dev/.claude.json`, managed with `thoth mcp` or the Hub's
MCP tab) is the one source of truth:

- Claude Code CLI, the code-server Claude extension and CloudCLI all run the same
  `claude` as the dev user, so they share it as is.
- Open WebUI gets every server too, kept in step by `thoth-admin mcp-sync`
  (a path unit runs it whenever the list changes; `thoth mcp sync` runs it now):
  - stdio and SSE servers run in the MCP bridge (mcp-proxy, unit `thoth-mcpo`,
    127.0.0.1:8811, keyed). Each one is a native MCP server at
    `/servers/<name>/mcp`, named after the server;
  - Streamable HTTP servers (and the thoth server) are added as native MCP directly;
  - OAuth servers are skipped (their tokens live in Claude Code's store): add
    them in Open WebUI, Admin Settings, and sign in there.
- Open WebUI reads MCP connections live, so adding or removing a server needs no
  restart. (Until 26.12.14 the bridge was mcpo, whose OpenAPI tool servers
  needed one; the first sync after the update restarts Open WebUI once.)
- The servers are admin-only in Open WebUI, like any connection added there.
  thoth puts all of them in Open WebUI's global model defaults (Admin Settings,
  Models), so every chat starts with them ticked; a model with its own tool list
  (Workspace, Models) keeps that list. Untick any of them per chat in the + menu.
- The Hub's MCP servers page shows how each server reaches Open WebUI.

Screenshots in Open WebUI need two things:

- **A native MCP server.** Open WebUI 0.14 shows a tool's image to you only when
  the tool comes from an MCP server. Images from OpenAPI tool servers (the old
  mcpo bridge) reach only the model.
- **No file name in the call.** Playwright returns the image only when the model
  gives no file name, and models usually give one. The bridge runs Playwright
  through `templates/mcpo/inline_screenshots.py`, which drops that parameter.

Claude Code's own Playwright is unchanged.

## Web search (SearXNG)

SearXNG (unit `thoth-searxng`, 127.0.0.1:8888) is a private metasearch engine:
it asks DuckDuckGo, Brave, Bing, Google, Qwant, Startpage and Mojeek, and needs
no API keys.

- Claude Code: the baseline MCP server `searxng` (mcp-searxng) gives
  `searxng_web_search` and `web_url_read`. The coordinator and the researcher
  are told to use it: Claude Code's built-in WebSearch runs on Anthropic's
  servers and fails through the local router, and search engines show
  Playwright captchas.
- Open WebUI: gets the same MCP server through the bridge, and its own web
  search (the globe in the chat box) is pointed at SearXNG by `thoth mcp sync`,
  unless you already picked another engine in Admin Settings, Web Search.
- In a browser: `https://<host>/searxng/`.
- Settings: `/etc/thoth/searxng/settings.yml` is written once and then yours
  (a file still exactly like an earlier thoth default is replaced by the new one)
  (engines, safe search); `systemctl restart thoth-searxng` after editing.
  Address, port and secret key come from `/etc/thoth/env/searxng.env`.
- Wikipedia, Wikidata and OpenStreetMap need `general.contact_url` (their API
  rules), so they start off; set it and turn them on in the settings file.
- SearXNG has no sign-in: it stays on loopback (`thoth expose searxng all`
  opens port 8888 to the LAN).

## Gemini Web cookies

- Gemini-FastAPI renews the short-lived `__Secure-1PSIDTS` itself every 10 minutes
  and keeps the renewed cookies in `/var/lib/thoth/gemini-fastapi/cache`.
- Google can still end the session (a sign-out, a password change, or the browser
  the cookies came from rotating them). Gemini-FastAPI then stays up, and the
  provider shows as failing in the Hub.
- Browser sign-in (needs the browser-view component): Hub, Providers, More, Sign in
  with browser, or `thoth provider browser-login gemini-web`. Chromium opens on the
  virtual screen with a profile kept in `/var/lib/thoth/gemini-browser/<name>`
  (dev user, 700); sign in there once, then press I'm signed in (Enter in the CLI).
- The browser is a plain Chromium with no automation flags, because Google refuses
  sign-in ("This browser or app may not be secure") from automated browsers.
  Playwright only reads the cookies from the profile after the browser closes.
- If Google still refuses, use Re-auth and paste the whole Cookie header from a
  browser where you are signed in (it must include `__Secure-1PSID`).
- When Google refuses the cookies, `thoth-gemini-refresh` opens Gemini once in that
  profile and takes fresh cookies, at most once a day per provider (state in
  `/var/lib/thoth/credcheck/cookie-refresh.json`). Refresh cookies in the Hub, or
  `thoth provider cookie-refresh gemini-web --force`, does it now.
- If the profile itself is signed out, sign in again with the browser.

## Model names

**Refresh models** in the Hub (Providers and Sub-agents pages), or
`thoth provider refresh`, asks every enabled provider which models it serves now:

- A newer version of a model you use is added, and the aliases on the old one move to it. Sub-agents follow their alias.
- An alias you kept on an older version while the newer one was already in use stays there.
- A model that is gone is dropped if another version replaces it; otherwise it is kept, with a warning.
- Models from other families, and ones that cost extra (`$`), are only listed. Tick them with **Pick models**.
- `--dry-run` shows the changes without saving; `thoth provider undo` reverts a refresh.
- Providers you sign in to (Claude, ChatGPT, Copilot and so on) are listed by CLIProxyAPI, which updates its list
  every 3 hours and at start. `thoth restart cliproxyapi` fetches it now.

Provider model names change often. `thoth provider models <name>` shows what
the gateway actually serves; fix a provider with
`thoth provider set <name> --models a,b`.

## Coordinator context

The fit search loads the coordinator at 32K, 48K, 64K, 96K, 128K, 192K and
256K tokens (never above the model's own maximum) and keeps the largest size
that `ollama ps` shows at 100% GPU. It tries a q8_0 KV cache first and
switches to q4_0 (half the memory) once q8_0 stops fitting. The result is
kept per base model in `/etc/thoth/ollama/fits.json`, so switching models and
back reuses it without searching again.

Run it again with `thoth ollama fit` or the Hub's "Find the largest context"
button (Coordinator model card). It restarts Ollama several times, then
points the router and Claude Code at the new size. `thoth update` runs it once
for a model that has no recorded result.

Overflow: when one turn is too big for the local context (less than 4096
tokens of room left for the reply), the router sends that turn to the
coordinator's `escalate_to` alias (`sonnet`, your subscription) instead. Turns
that fit stay local.

Output limits: Ollama stops a reply where the coordinator's context fills up,
and Claude Code reports any reply that stops on a limit as "response exceeded
the N output token maximum" (N is Claude Code's own setting, not what was
used). So thoth keeps prompt plus reply inside the context:

- the router caps each coordinator reply at a quarter of the context, at most
  16384 tokens (`THOTH_OLLAMA_MAX_OUTPUT_TOKENS` in the router's environment);
- Claude Code assumes a window of the context minus that cap
  (`CLAUDE_CODE_MAX_CONTEXT_TOKENS`, 49152 for a 64K context) and compacts
  before it. The variable only applies to `thoth-coordinator`; sub-agents on
  Claude models keep their own windows and output limits;
- the coordinator keeps its base model's own sampling settings (greedy
  decoding makes thinking models loop).

The debug report lists replies that hit a limit under "Router requests that
failed or were cut off", with their token counts.

## Failover order, weights and token history

- Each alias tries its providers in order; the first answer wins. By default
  the order is tier (1 first), then weight (higher first), then the order
  providers were added. Change a provider's tier and weight in the Hub
  (Providers, Edit) or with
  `thoth provider set <name> --tier N --weight N`.
- An alias can have its own order: Hub (Routing, Edit on the alias)
  or `thoth routing order <alias> <p1,p2,...>`; `thoth routing reset <alias>`
  goes back to tier and weight; `thoth routing show` prints every chain.
  Stored in `/etc/thoth/routing.yaml`.
- Token history (Hub, Usage, Tokens): requests and tokens per provider,
  per sub-agent, per model or per alias, over 24 hours, 7 days or 30 days,
  from the router's ledger. Sub-agents are matched by the model alias they
  use, so two agents on the same alias share a row.

### Editing aliases

You can add, change and remove aliases with **Edit** and **New alias** on the Hub's Routing page, or with `thoth alias`:

```
thoth alias list
thoth alias set thoth-docs --description="Docs writer" --local-fallback --targets=claude=claude-sonnet-5-5,copilot-free=claude-sonnet-5.5
thoth alias set opus --targets=copilot-free=claude-opus-5.5,claude=claude-opus-5-5   # reorder or swap models
thoth alias remove thoth-docs
```

- `--targets` lists provider=model pairs in failover order. It also sets that alias's order.
- A provider can serve an alias only with one of its chosen models (`thoth provider models <name> --choose`).
- Changes live in `/etc/thoth/aliases.local.yaml`, on top of the shipped aliases, so updates still bring new ones.
- `thoth provider undo` reverts the last change.
- The default alias, and aliases that others escalate to, cannot be removed.

## Coordinator delegation and old tool output

- The coordinator is told to hand file changes to sub-agents; a small local
  model doesn't always listen. By default thoth refuses Edit, Write, Serena's
  editing tools and file-writing Bash commands (`sed -i`, `tee`, `> file`) in
  its main session and names the sub-agent to call. Change that under
  [Tool access](#tool-access-per-model-and-sub-agent).
- Once a coordinator prompt passes half its context, the router replaces all
  but the three newest tool results longer than 2000 characters with a short
  note, so old file reads stop filling the context.

## Tool access per model and sub-agent

Set in the Hub (Sub-agents page: **Edit** on a sub-agent, or on a model under Tool access) or with `thoth access`. A change applies to the next tool call, in running
sessions too, and the main session is told about it with the next prompt. It covers Claude Code only.

```
thoth access show
thoth access set coordinator files=allow              # the coordinator may edit files itself
thoth access set coordinator bash=deny --allow 'Bash(git status *)' --allow 'Bash(ls *)'
thoth access set lookup --deny 'Bash(git push *)'
thoth access test coordinator Bash 'git status'       # what would happen, without running it
thoth access reset coordinator                        # or no name: everything
```

- Areas: `files`, `bash`, `web`, `mcp`, `agents`. Modes: `auto` (runs without asking), `allow` (Claude Code's own
  permission prompts apply), `ask` (always asks), `deny` (refused), `default` (inherit).
- A sub-agent's setting wins over its model's, which wins over everyone's. When a call touches several areas (`echo x > f`
  is bash and files), the strictest one counts.
- Rules: `Tool` or `Tool(pattern)`, `*` matches anything. Never rules come first, then ask rules, then exceptions
  (`--allow`), then the areas. For Bash the pattern is checked against each command of the line, and an exception must
  cover all of them; it never lifts the `files` setting. File patterns match the full path: `Edit(*/migrations/*)`.
- The coordinator's row is for its main session. Sub-agents that inherit its model follow their own row. Other models can
  be patterns on the command line: `thoth access set 'model:claude-sonnet-*' web=ask`.
- A sub-agent's own definition (`tools`, `disallowedTools`; Hub, Edit) still applies: `allow` can't add back a tool it leaves out.
- Saved in `/etc/thoth/tool-access.json` (root writes, the `tool-access-guard.py` hook reads). The older
  `THOTH_COORDINATOR_MAY_EDIT=1` still works until something is saved here.
- This guides models, it is not a sandbox: a program started from Bash can still write files. The guards against pushing
  to `main`, force-pushes and committed secrets stay on whatever is set here.

## Request history, tool usage and stopping work

The Hub shows these under History and Usage:

- **Running now**: model calls in flight with the reply so far, each with a Stop button.
- **Sessions**: Claude Code's, read from the dev user's transcripts (`~/.claude/projects/`). Open one for its tree:
  prompts, replies, tool calls and outputs, and each sub-agent nested where it was called, with when it was called,
  when its result merged back, its models, tokens, tools and providers. Live sessions refresh every 3 seconds.
- **Tools** (under Usage): calls per tool or per MCP server (`mcp__<server>__<tool>`), with failures (known for Claude
  Code), average result size, clients and last use.
- **Requests**: every router request from any client, with the newest message, the reply (a few KB each) and the
  tools it called. Claude Code requests are grouped per prompt: the summary row is the main session's request, and
  unfolding it lists the requests that prompt made, sub-agents included (matched by session and prompt id; a
  sub-agent without a prompt id joins its session's latest prompt).

The router keeps its history in `/var/lib/thoth/router/requests.db`. Providers and tokens are matched to sessions and
sub-agents through Claude Code's `x-claude-code-session-id` and `x-claude-code-agent-id` headers.

## Request speed

```bash
thoth perf          # last 24 hours; also 1h or 7d
thoth perf 7d --json
```

It shows likely causes of slow local replies (costliest first, each with a fix), speed per Ollama setting and speed per
model. The same data is at `/hub/api/performance?range=24h`, in the debug report and in the `thoth_performance` MCP tool.

- **Local calls** come from Ollama's own journal, so apps that call port 11434 directly count too. Each call is split into
  waiting in line, loading the model, reading the prompt and writing the reply.
- **Other providers** are timed by the router. Their tokens per second count from the first token, so only streamed
  replies have them, and a provider that hides its thinking looks faster than it is.
- **Machine load** (GPU use, memory, temperature, clock and power, CPU, RAM, swap) is sampled every 2 seconds, only while a
  local request runs, and stored with the request.
- Local calls are only known as far back as the systemd journal reaches.

## Stopping requests and retention

Stopping:

- **Stop** on a running call ends that model call. The client gets "Stopped from the Thoth Hub" (status 499, which
  clients do not retry).
- **Stop this sub-agent** ends its running call, and the `hub-stop-guard` hook refuses its next tool call and tells it
  to report back.
- **Stop the session's turn** ends every running call of the session, and the hook ends the turn.
- A stop counts until the next prompt in that session. **Clear stop** lifts it sooner.
- Flags live in `/var/lib/thoth/claude-stop`.

Retention, hourly:

- Router history text is compressed after 7 days and deleted after 31 days.
- Claude Code transcripts untouched for 7 days are gzipped. The Hub still shows them, but `claude --resume` no longer
  lists them. They are deleted after 31 days (`cleanupPeriodDays: 31`).

## Choosing the coordinator model

`thoth ollama model` lists suggestions (smaller and larger than the default,
from `templates/ollama/suggestions.tsv`) and shows the current model;
`thoth ollama model <tag>` pulls another Ollama tag, re-runs the GPU fit check
and switches to it, or keeps the old model if the new one doesn't fit. Pick one
at install with `--ollama-model <tag>`, or in the Hub under Routing. The model
needs tool calling.

## Keeping the model loaded

The coordinator unloads from VRAM 30 minutes after its last request; the next
request waits a few seconds while it loads again. Change it with
`thoth ollama keep-alive 5m|15m|30m|60m|forever` (or `--keep-alive` at install).
`thoth ollama keep-alive` with no value shows the current setting.

## Credential alerts

`thoth-credcheck.timer` runs `thoth provider test --all` daily at 08:00 and at
boot. The router also flags 3 consecutive 401/403s from one provider, which
triggers an immediate check. Alerts go to the webhook on every state change
and once a day while a provider stays expiring or failing.

Generic webhooks receive JSON
`{event, provider, name, state, expires_at, last_error, reauth_cmd, hub_url}`
with an `x-thoth-signature: sha256=<hmac>` header when `--secret-file` is set.

## Updates and rollback

From the Hub (Settings, Updates):

- **Check for updates** runs `thoth update --check`.
- **Update now** runs `thoth update --yes` as the transient unit `thoth-hub-update`. Its log is in
  `/var/lib/thoth/hub/update.log`, and the Hub keeps showing it while the router and the Hub restart.

Hub sign-ins are kept in `/var/lib/thoth/hub/sessions.json` (root-only, SHA-256 digests of the cookies). They survive
restarts until they expire. Delete the file and restart `thoth-hub-agent` to sign everyone out.

Each release pins every component in `versions.lock`. `thoth update` installs
new versions beside the running ones, backs up each service's config and data
to `/var/lib/thoth/backups/update-<ts>/`, flips `current`, restarts and health
checks for 60 s. A failure rolls that service back, restores its data, and
stops before touching the next one. Results go to the hub and the webhook.

`thoth update --schedule weekly` adds a Sunday 04:00 check (add `--auto-apply`
to install automatically).

## Languages and their tools

The full profile installs a compiler or runtime, linter, formatter and test runner for C#, VB, F#,
JS/TS, Python, Go, Rust, Java, Kotlin, C/C++, PHP, Ruby, Lua, shell, PowerShell and SQL.
Sub-agents read the list from `~/.claude/rules/thoth-languages.md` (rewritten on every update).

- .NET is the `DOTNET_CHANNEL` line in `versions.lock` (an LTS), from apt: Ubuntu's own package, or
  Microsoft's repo on Debian. Tests for a project that targets an older .NET need that runtime too,
  or `DOTNET_ROLL_FORWARD=Major`.
- Serena downloads the language server itself the first time a language is used in a project.
- To add a language, put it in a file of your own, such as `~/.config/mise/conf.d/mine.toml`, and run
  `mise install`. thoth overwrites `~/.config/mise/config.toml`.
- code-server, CloudCLI and the MCP bridge don't read `~/.bashrc`; `dev_service_path` in
  `lib/common.sh` lists the tool folders they get.

## Known limits

- Gemini-FastAPI has no tagged releases; `versions.lock` follows `main` until a commit SHA is pinned.
- Default model names in `providers.d/` are only the preselection; `thoth provider add`
  asks the gateway what each account really serves.
- GitHub Copilot Free only offers automatic model selection (`fusion-standard`), so it
  serves the role aliases and never `opus`/`sonnet`/`haiku`.
- OneProvider balance is not read; its live test only proves the key works.
- VBA has no mature Linux language server; only syntax support is installed.
