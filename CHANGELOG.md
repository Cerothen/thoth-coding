# Changelog

All user-facing changes are recorded here. Releases use `YY.MM.DDHHmm` (UTC) versions.

## [Unreleased]

### NEW

### IMPROVED

### FIXED

## [26.12.311846]

### NEW
- Hub: rebuilt as a new web app with a sidebar: Overview, History, Usage, Providers, Routing, Sub-agents, MCP servers, Services, Clients, Settings. It works on a phone too.
- Hub: Ctrl+K finds any page, setting, provider, alias, sub-agent, service or help article.
- Hub: built-in help. Every page and window has a Help button that opens its article.
- Hub: 16 themes, light or dark. The choice is kept on the server and is the same for everyone and every browser (Settings, Appearance).
- `thoth perf [1h|24h|7d]`: tokens per second and time to first word per model, and for the local model where the time goes (waiting in line, loading, reading prompts, writing replies), with likely causes and what to change. Calls from apps that use Ollama directly, without the router, are included.
- Hub: a Performance page with the same report, tokens per second in the list of requests, and speed and machine load in each request's window.
- Speed is compared per Ollama setting (model, context size, KV cache, CPU threads, layers on the GPU), so you can see whether a change helped.
- Every request now records its time to first token, cached prompt tokens and, for local requests, how many were ahead of it and the GPU, CPU, memory and temperature while it ran.
- The Thoth MCP server has a `thoth_performance` tool, so Claude can look into slow replies itself.

### IMPROVED
- Hub: Overview shows a card per service with its state, address and buttons. The Services page lists them in a table.
- Hub: a red number in the sidebar shows where something needs attention, and an error's full original text is one click away.
- Hub: tables sort and filter by column, and show as cards on a phone.
- Hub: terminal, logs, chats and the browser view open in a window over the page. The root terminal is now under Services, the debug report under Settings, Debug report.
- Installing with `--from-source` now builds the Hub's pages with npm. Releases bring them built.
- The debug report has a "Request speed" section.

### FIXED
- Hub: "Open" on a service card now goes to the HTTPS address, where your Hub sign-in is enough. It used to open the direct port, so code-server still asked for its password. The port is now listed as "Direct port".

## [26.12.290142]

### NEW
- Thoth has a logo: a round eye, a square eye and a smile, on the Hub's header, sign-in page, browser tab and home screen icon.
- `branding/` in the repo holds the logo files, app icon, five faces, colors, font and rules for using them.

### IMPROVED
- Hub: new brand colors for buttons, links and the active tab. Green, amber and red still only mean status.

## [26.12.290112]

### NEW
- Hub: sign in through an OpenID Connect provider (Authentik, Authelia, Keycloak, Google and others). Set it up in the Hub (Application, Hub sign-in with OIDC) or with `thoth hub oidc`. Only the users and groups you list get in, and the system password keeps working next to it.
- Hub: once you have signed in with OIDC, you can turn the system password sign-in off (same popup, or `thoth hub oidc --password-login off`).
- Open WebUI gets the same OIDC provider from the Hub's settings. It signs you in to the account that has your e-mail address and never creates one. The Hub lists both redirect URIs to register and says which is which.
- code-server (`/code/`) and SearXNG (`/searxng/`) on the HTTPS address now open with your Hub sign-in, by OIDC or password; code-server no longer asks for its own password there. Its direct port still does.
- The CLIProxyAPI management panel (`/proxyadmin`) and CloudCLI (`:3443`) on the HTTPS address open with your Hub sign-in too. The management key is never sent to the browser. If CloudCLI has no account yet, thoth creates one and keeps its password with the other secrets.

### FIXED
- The CLIProxyAPI management panel could not reach its API over the HTTPS address, because newer panels use `/v8/management`.

## [26.12.220705]

### NEW
- Hub: bulk editing. Tick several services, providers, aliases, sub-agents, tool-access rows, MCP servers, Thoth MCP clients, router keys or running calls, then edit, test, restart, stop or remove them together.
- Hub: a provider's tier, weight, plan, prices and prepaid balance are edited in one popup.
- Hub: duplicate an alias or a sub-agent.

### IMPROVED
- Hub: rows no longer hold dropdowns and input boxes. Each has one or two buttons and a **More** menu; editing happens in popups, and tables stack into cards on a phone.
- Hub: a sub-agent's model, prompt and tool access are edited together. The Provider priority table is gone; its settings are in the provider's Edit popup.

## [26.12.220325]

### NEW
- **Tool access** per model and sub-agent for Claude Code (Hub, Sub-agents tab, and `thoth access`): set file edits, bash, web, MCP and sub-agents to auto, allow, ask or deny for everyone, the local coordinator, any other model or one sub-agent, plus rules such as `Bash(git push *)`. Changes apply to the next tool call, without a restart. The coordinator still can't edit files until you allow it.
- .NET for C#, VB and F# in the full profile: the .NET 10 SDK, `dotnet-ef`, `csharpier`, `fantomas` and `reportgenerator`.
- Tools for more languages: C/C++ (clang, clangd, clang-tidy, cmake, ninja, gdb, cppcheck), Ruby (ruby-lsp, rubocop, rspec), Kotlin (compiler, ktlint), PowerShell 7, shell (bash-language-server, bats) and SQL (sqlfluff).
- code-server: extensions for C#, F#, PowerShell, C/C++, CMake, Ruby, Kotlin, shell and SQL.

### IMPROVED
- The coordinator's file-edit block now also covers MCP editing tools (Serena, filesystem, Desktop Commander), which got around it.
- The coordinator and every sub-agent get a list of the build, test, lint and format tools per language, and how to use Serena in a mixed-language repository (`~/.claude/rules/thoth-languages.md`).

### FIXED
- Serena and the agents could not find most language tools (go, gopls, rust-analyzer, java, composer tools) when Claude Code ran in code-server or CloudCLI, or through the MCP bridge: those services only had the system folders on their PATH.

## [26.12.220242]

### NEW
- **Refresh models** button in the Hub (Providers and Sub-agents tabs) and `thoth provider refresh [name...] [--dry-run]`: asks every provider which models it serves now, adds newer versions of the ones in use, and moves router aliases, and so the sub-agents, to them. Models that cost extra are only listed.

### IMPROVED

### FIXED
- Gemini API: a failed model listing printed the API key as part of the URL.

## [26.12.141732]

### NEW

### IMPROVED
- Hub: every table shows 20 rows a page.
- Hub, History, All requests: requests are grouped under the prompt that started them (the main session's requests and every sub-agent request it spawned), with a summary row (requests, sub-agents, failures, tokens, tools). Click it to unfold.
- Router: a 400, 413 or 422 that is about the provider's own limits (prompt too long, context, unsupported feature) fails over to the next target, like a 429 does. Any other bad request goes straight back to the client.
- Debug report: failed router requests show the upstream's error message.
- Debug report: known harmless start-up lines (Caddy admin/TLS notes, code-server's vsda, Open WebUI's CORS and pydub notes, SearXNG asked without a proxy header) are no longer listed as problems.

### FIXED
- The MCP sync watch (`thoth-mcp-sync.path`) stopped for good after an update rewrote `~/.claude.json` a few times in a row (trigger limit 3 per 10 s). It now uses systemd's default limit and is restarted on every update.
- MCP bridge: a sync during an update restarted the bridge while it was still starting, which killed its start-up; the bridge now runs stateless, ending the ClosedResourceError tracebacks logged each time Open WebUI hung up.
- browser-view: x11vnc was restarted twice in a row on updates (Xvfb's restart already restarts it).
- SearXNG: Startpage is off (it fails on every search since Startpage changed its page), the Open Access DOI plugin is left out (it failed on every result), and `limiter.toml` trusts Caddy's forwarded address. A settings.yml you never edited is replaced with the new default; an edited one is kept.

## [26.12.141526]

### NEW
- Web search without API keys: a local SearXNG (`thoth-searxng`, 127.0.0.1:8888, `https://<host>/searxng/`).
  - Claude Code gets the `searxng` MCP server (search and page reading); the coordinator and researcher are told to use it instead of WebSearch or Playwright.
  - Open WebUI gets the same MCP server, and its own web search is pointed at SearXNG unless another engine is already set.
  - Hub card, `thoth expose searxng`, and `thoth update` installs it on existing hosts.

### IMPROVED

### FIXED

## [26.12.141510]

### NEW

### IMPROVED
- Open WebUI: thoth's MCP servers (thoth, Playwright and every bridged server) are on by default in every chat, through Open WebUI's global model defaults. A model with its own tool list keeps it.

### FIXED
- Open WebUI saw no MCP tools after the move to mcp-proxy: tools ticked on models or automations still pointed at the old bridge's ids. The sync now rewrites them to the MCP ids.

## [26.12.141447]

### NEW

### IMPROVED
- Debug report:
  - Caddy request errors are cut to one short line: level, message, method, path, status and error. Request headers, which held the forward_auth user's name and e-mail, are left out.
  - Log streams closed by the browser no longer show as warnings.
- A reply that stops at the client's own token limit (Open WebUI asks for 1000 tokens for titles and tags) is recorded as "client-limit". It no longer counts as a failure.

### FIXED
- Update from the Hub hung and the MCP bridge could not start ("Permission denied" on its launcher). The cause was that the Hub's jobs inherit the agent's UMask=0007, so "Check for updates" created the new release directory as 0770.
  - thoth now sets umask 022 itself.
  - It sets the release directory to 755, and repairs one fetched earlier.
- The bridge now fails at once when its process exits, instead of waiting out its start timeout.
- `mcp-sync` no longer blocks on a bridge that cannot start, so an update keeps going.

## [26.12.141426]

### NEW
- Alias editor in the Hub (Routing tab). You can:
  - add or remove an alias;
  - change its purpose, whether it uses cloud models, the local model or both, and where it escalates;
  - pick which provider and model serve it, in failover order (drag, or the ↑ ↓ arrows).
- `thoth alias list|set|remove` does the same from the command line. Changes are kept in `/etc/thoth/aliases.local.yaml` on top of the shipped aliases, and `thoth provider undo` reverts them.

### IMPROVED
- Hub tabs reordered: Overview, Services, Clients, Providers, Routing, Sub-agents, MCP, Usage, History, Application.
  - The Thoth MCP settings moved into the MCP tab.
  - The usage tables moved from Routing to a new Usage tab.
  - "Updates and alerts" is now Application.
  - Old links still open the right tab.
- The Open WebUI MCP bridge is now mcp-proxy instead of mcpo. Every stdio server reaches Open WebUI as a native MCP server, so adding or removing a server no longer restarts Open WebUI.

### FIXED
- Playwright screenshots now show in the Open WebUI chat. Before, they reached only the model, because Open WebUI shows tool images only from MCP servers, not from OpenAPI ones (mcpo).

## [26.12.141346]

### NEW
- Hub "Check for updates" and "Update now" buttons (Updates and alerts tab). The update runs as its own systemd unit, so restarting the router and the Hub does not cut it off, and the window shows its log through the restarts.

### IMPROVED
- Hub sign-ins last through restarts of the Hub and the LXC, until they expire (`session_hours`, 12 by default) or you sign out. Only digests of the cookies are saved, root-only.

### FIXED

## [26.12.141321]

### NEW
- Hub History tab: every Claude Code session as a tree (prompts, replies, tool calls with their output, and each sub-agent's own thread from when it was called to when its result merged back), with models, tokens and the providers that answered. Live sessions update every 3 seconds.
- Request history for every router client (Open WebUI, Claude Code, CloudCLI…): the newest message, the reply, route, tokens and the tools each request called.
- Stop buttons: a running model call, one sub-agent (it is told to report back), or a whole Claude Code turn (new `hub-stop-guard` hook).
- Tool and MCP usage in the Hub: calls per tool or per MCP server, failures, result size, clients and last use, over 24 hours, 7 or 30 days.
- History retention: text older than 7 days is compressed (router history and Claude Code transcripts), everything older than 31 days is deleted.

### IMPROVED

### FIXED

## [26.12.141303]

### NEW

### IMPROVED

### FIXED

- Playwright screenshots asked for in Open WebUI now show in the chat. Playwright only returns the image when no file name is given, so the Open WebUI bridge runs it through a small relay that drops the file name.

## [26.12.141251]

### NEW

- Failover order per alias: Hub (Routing and usage, Failover order) or `thoth routing order|reset|show`. Provider tier and weight are editable in the Hub too.
- Token history in the Hub: requests and tokens per provider, per sub-agent, per model or per alias, over 24 hours, 7 days or 30 days, with a trend line.
- The router trims old tool output (all but the newest three long results) once a coordinator prompt passes half its context, so big file reads stop filling it.

### IMPROVED

### FIXED

- The coordinator could edit files itself instead of calling sub-agents. A hook now refuses file edits and file-writing commands in the main coordinator session and points it at `single-file-coder` or `multi-file-architect`; sub-agents edit as before.

## [26.12.140424]

### NEW

- Context fit search: `thoth ollama fit` and the Hub's "Find the largest context" button try larger and larger coordinator contexts (up to 256K, within the model's own limit) until one no longer stays on the GPU. The result is kept per model and reused when you switch back; the router, Claude Code (CLI, VS Code extension, CloudCLI) and Open WebUI follow it. `thoth update` runs the search once for installs that stopped at 64K.
- Overflow: a turn too big for the local context goes to the subscription model (the coordinator's `sonnet` escalation) instead of being cut off; every other turn stays local.

### IMPROVED

### FIXED

## [26.12.140348]

### NEW

### IMPROVED

- The router records replies that stop on an output or context limit (`cut-off`), and the debug report lists them with their token counts.

### FIXED

- "Response exceeded the N output token maximum" in long Claude Code sessions: Claude Code assumed a far larger window for the coordinator than its Ollama context, never compacted, and Ollama stopped replies where the context filled up. Claude Code now compacts at the coordinator's real context minus room for one reply, and the router caps coordinator replies to fit.
- Removed the 32000 output-token cap that 26.12.140249 set for Claude Code; sub-agents get their normal output limits back.

## [26.12.140249]

### NEW

- Debug report time range: pick the last 15 minutes, hour, 6 hours, 24 hours, 7 days or since the last clear. The default is the last 15 minutes or since the last clear, whichever is shorter; the log download uses the same range.

### IMPROVED

- Debug report leaves out the tracebacks and signal exits that services log while systemd stops them (mcpo, x11vnc), and says how many lines it left out.

### FIXED

- Claude Code could fail with "response exceeded the 128000 output token maximum" when the local coordinator looped. The coordinator no longer forces greedy decoding (temperature 0 makes thinking models such as Qwen repeat themselves), the router caps Ollama replies at 16384 tokens, and Claude Code's output limit is 32000.
- Hub VNC relay no longer logs a WebSocketDisconnect traceback when the browser tab closes first.
- x11vnc's exit code 2 on a normal stop no longer marks the service failed.

## [26.12.140048]

### NEW

### IMPROVED

- `playwright-insecure` (and Playwright preset instances that accept untrusted certificates) no longer ask before opening a site given by IP address; a hostname still asks first.

### FIXED

## [26.12.140044]

### NEW

- `playwright-insecure` MCP server for sites with self-signed or private-CA certificates: Claude Code always asks before it opens a site with it (ask rules, also in auto and bypass mode); the normal `playwright` server keeps checking certificates. The Playwright preset has an "Accept untrusted certificates" option that sets up the same asking.

### IMPROVED

### FIXED

## [26.12.140023]

### NEW

### IMPROVED

### FIXED

- Gemini browser sign-in no longer hits Google's "This browser or app may not be secure": the sign-in and the daily refresh now use a plain Chromium with no automation, and Playwright only reads the cookies from the profile after it closes. The Hub popup has an "I'm signed in" button and points to Re-auth (paste a Cookie header) as the fallback.

## [26.12.140009]

### NEW

- The Hub's browser windows (Sign in with browser, Playwright browser) have a hidden text box that types its contents into the browser as key presses, for credentials that are hard to type. It is cleared after sending and nothing is logged or stored.

### IMPROVED

### FIXED

## [26.12.132353]

### NEW

### IMPROVED

- "Sign in with browser" errors say whether the browser view's install failed, was never run, or its virtual screen is down, with the fix.

### FIXED

- `thoth install --components <x>` no longer stops Ollama unless Ollama is part of the run, and an install that stops it always starts it again, even when a later step fails.
- The browser view's Chromium download failed with EACCES (npx ran as the dev user inside /root); commands run as another user now start in that user's home.
- Xvfb crashed at start (segfault) in LXCs with the NVIDIA userspace driver: it now runs without GLX, which Chromium does not need. x11vnc waits for Xvfb's socket instead of failing.

## [26.12.132337]

### NEW

- Gemini Web browser sign-in: sign in to Google once in a browser thoth keeps (Hub: Sign in with browser, shown on the virtual screen; CLI: `thoth provider browser-login <name>`). When Google refuses the cookies, thoth takes fresh ones from that browser by itself, at most once a day per provider (`thoth provider cookie-refresh`, Hub: Refresh cookies).

### IMPROVED

### FIXED

## [26.12.132308]

### NEW

### IMPROVED

- The Hub warns when Ollama runs the model on the CPU although a GPU is present, with a Restart button.

### FIXED

- After a reboot Ollama could start before the GPU was ready and stay on the CPU: it now waits up to 90 s for `nvidia-smi` and `/dev/nvidia-uvm` first.
- Open WebUI no longer logs read-only file system errors at start: its static files go to `/var/lib/thoth/open-webui/static`.
- Gemini-FastAPI no longer crash-loops (and ends up failed) when Google refuses its cookies: it stays up, and the provider shows as failing with a `thoth provider reauth` hint in the Hub, `thoth provider test` and debug reports instead of "ok".
- Serena uses its `claude-code` context instead of the deprecated `ide-assistant` (existing servers are updated).
- CloudCLI no longer logs a missing `.env` error at every start.

## [26.12.132242]

### NEW

- Every Claude Code MCP server is also in Open WebUI, kept in sync automatically: stdio and SSE servers through a new mcpo bridge (`thoth-mcpo`, loopback, keyed), HTTP servers natively. `thoth mcp sync` runs it by hand; the Hub's MCP tab shows how each server reaches Open WebUI. Existing hosts: `thoth install --components mcpo`.

### IMPROVED

### FIXED

## [26.12.132222]

### NEW

- Caddy HTTPS front door on port 443 with a self-signed certificate (port 80 redirects): Open WebUI at `/`, Thoth Hub at `/hub/`, router API at `/v1` and `/mcp`, code-server at `/code/`, CLIProxyAPI at `/proxy/` with its management panel at `/proxyadmin`, CloudCLI at `:3443` (`/cloudcli` redirects; it has no sub-path support). Direct ports stay. `thoth https [renew]`, certificate download on the Hub's Caddy card. Existing hosts: `thoth install --components caddy`.
- The thoth MCP server is registered in Open WebUI as a tool server (admins), next to Claude Code, the code-server extension and CloudCLI, which already share Claude Code's MCP list.
- `thoth update` installs components that a release adds.

### IMPROVED

- Hub cards show the HTTPS (Caddy) addresses next to the direct port links; Quick links open the HTTPS ones.
- code-server serves plain HTTP again by default; `thoth code-server tls on` still turns its own HTTPS on.
- Pre-flight checks only the ports of the components being installed.

### FIXED

## [26.12.131956]

### NEW

### IMPROVED

- Hub chats with providers and sub-agents render Markdown in replies (headings, lists, code blocks, tables, quotes, links), live while the reply streams. Replies are escaped first, so they can't inject HTML; only http(s) links become links.

### FIXED

## [26.12.131946]

### NEW

### IMPROVED

### FIXED

- Ollama ran 32 CPU threads on an LXC allowed 8 (it counts the host's cores): the coordinator's Modelfile now sets `num_thread` from the CPUs the container may use (cpuset and cgroup quota), and updates rebuild it when that changes.

## [26.12.131944]

### NEW

- Thoth MCP tab shows whether Claude Code has the `thoth` server (with the current key) and has a Register now button; `thoth doctor` reports it too.

### IMPROVED

### FIXED

- The `thoth` MCP server (and the baseline servers: Context7, Playwright, Chrome DevTools, Serena) never reached the dev user's Claude Code: the installer ran `claude` as the dev user but with root's HOME, so the entries went to `/root/.claude.json`. It now runs with the dev user's own HOME, and the baseline is re-added once.
- Serena, Fetch, Git and other `uvx` MCP servers failed with `Executable not found in $PATH: "uvx"`: only `uv` was linked into `/usr/local/bin`. `uvx` is linked too (also on update).

## [26.12.131931]

### NEW

### IMPROVED

### FIXED

- `thoth update` only re-ran the setup of components whose version changed, so settings that a release changes for an unchanged component never arrived (code-server stayed on HTTP while the Hub already expected HTTPS and showed it red; also Claude Code's auto-mode settings, the code-server extension settings and the thoth MCP registration). Every installed component now gets the new release's settings on update; a problem there is reported without a rollback.

## [26.12.131922]

### NEW

- code-server serves HTTPS by default with a self-signed certificate made for this machine's names and addresses (`/etc/thoth/code-server/tls.crt`, 10 years, remade if the addresses change). The Hub's code-server card links `https://` and offers the certificate for download, to import as trusted on each device. `thoth code-server tls [on|off|renew]` switches it, e.g. `off` for a reverse proxy that talks plain HTTP to its upstream.

### IMPROVED

### FIXED

## [26.12.131842]

### NEW

- Thoth MCP server, registered for Claude Code as `thoth` (router `/mcp`, the client's router key as its identity). Tools: `thoth_status`, `thoth_providers`, `thoth_usage`, `thoth_routing`, `thoth_subagents`, `thoth_mcp_servers`, plus changes (enable/disable or re-tier a provider, point an alias at another model, change a sub-agent's model, toggle an MCP server) where allowed.
- Hub tab "Thoth MCP": access per information area (status, providers, usage, routing, sub-agents, MCP) for everyone and per router client: off, read or write. Read-only for all by default.

### IMPROVED

### FIXED

## [26.12.131838]

### NEW

- Choose the coordinator model: `thoth ollama model` (suggestions, smaller and larger than the default), `thoth ollama model <tag>` (pulls it, re-runs the GPU fit check, keeps the old one if it doesn't fit), `--ollama-model <tag>` at install, and a chooser on the Hub's Routing tab.
- CLIProxyAPI card links its management web panel (`:8317/management.html`).

### IMPROVED

- Usage cards show when usage was last checked and keep the last values (also across page reloads) until a refresh succeeds.
- code-server: the Claude Code extension runs the installed `claude` (same router, sub-agents and MCP servers as the terminal), skips the claude.ai sign-in, and is enabled in every workspace (workspace trust off). VS Code's built-in Copilot and AI chat features are turned off.

### FIXED

- Hub usage cards flickered away and the "Usage, last 24 h" table stayed empty: both used the same element id and overwrote each other.
- CLIProxyAPI management panel login answered "remote management disabled" from another machine: remote management is now on when the service listens on all interfaces (the management key still guards it).
- Claude Code auto mode said it "can't check the action": behind the router it asked the API for a safety verdict that Ollama and CLIProxyAPI never return. It now runs its own check through the router (sonnet alias, Ollama as the last resort).
- Claude Code panel in code-server was blank when opened over plain HTTP (`crypto.randomUUID` only exists on HTTPS); a small polyfill is added to the extension's panel after each install or update.

## [26.12.131731]

### NEW

- Model picker (CLI and Hub) shows what this account can really use. For Copilot it reads the account's plan and GitHub's per-model rules once, when you add the provider or pick models (never on a timer): models outside your plan are greyed out and can't be picked (with the plan they need), and models that spend premium requests are marked `$` with their multiplier and are never ticked by default.

### IMPROVED

- Copilot: the plan is detected from the account and corrected if you chose a different one; the default ticks follow what that plan includes instead of a fixed list.

### FIXED


## [26.12.131726]

### NEW

- `thoth provider models <name> --choose --pick a,b` sets the models without a prompt.

### IMPROVED

- A failed Copilot login now explains GitHub's "upstream HTTP 403": start Copilot Free (or check your plan) at github.com/settings/copilot with the same account that entered the code, ask an org admin if an organization manages your Copilot, then retry.

### FIXED

- Hub "Models" button no longer hangs and gets killed waiting at a terminal prompt: it detects the provider's models and shows checkboxes (ticked with what is used now), and Save applies them.

## [26.12.131715]

### NEW

- Hub usage cards on the Providers tab: Claude's 5-hour and weekly windows and ChatGPT's short and weekly windows (percent left, reset time), Codex credits, metered cost this month and in 24 h, and an estimated prepaid balance. Everything is read on this machine: limits come from the rate-limit headers of your own recent requests (kept by CLIProxyAPI), costs from the router's token count.
- `thoth provider set <name> --price-in X --price-out Y` (USD per 1M tokens) and `--prepaid Z` for metered and prepaid accounts.

### IMPROVED

- Credential checks behave like a person, not a bot: the daily run sends no test prompt to a subscription login that real traffic proved in the last 24 h, otherwise at most one every 3 days; checks after auth failures wait an hour between tries; the daily timer starts at a random minute within 45 min. Manual tests still run on request.

### FIXED


## [26.12.131707]

### NEW

- MCP catalog of 36 opt-in integrations in the Hub's MCP tab and `thoth mcp`: Filesystem, Git, Fetch, Memory, Desktop Commander, Playwright, Chrome DevTools, GitHub, GitLab, Gitea, Forgejo, Context7, Serena, Google Workspace, BigQuery, gcloud, Microsoft admin (Entra/Intune), Azure, AWS Labs servers, Cloudflare, Kubernetes, Docker, Terraform, PostgreSQL/MySQL/SQLite (MCP Toolbox), Supabase, Atlassian, Linear, Figma, Notion, Slack, Sentry, Datadog, Grafana and Stripe. Each shows its risk level, security concerns, the access it needs and step-by-step credential setup.
- Safe defaults per integration: read-only modes (GitHub, Linear, Supabase, Azure, AWS API, Grafana, Kubernetes), Docker through a GET-only socket proxy, Fetch keeps its internal-address guard, live Stripe keys refused, read-only Slack scopes, SELECT-only database users in the setup steps; critical integrations need an explicit confirmation.
- Custom MCP servers from the Hub and `thoth mcp add-custom`: a command, an npm (npx) or PyPI (uvx) package, or a remote HTTP/SSE URL, with arguments, environment, headers and an optional pre-registered OAuth client.
- OAuth sign-in for remote MCP servers: Sign in on the MCP row (or `thoth mcp login <name>`) runs Claude Code's login in a Hub terminal where the localhost callback address can be pasted back.

### IMPROVED

- MCP secrets (tokens, OAuth client secrets) reach Claude Code through private files instead of command lines.

### FIXED


## [26.12.131653]

### NEW

- GitHub Copilot provider (`thoth provider add copilot`), Free and paid plans (Pro, Pro+, Max, Business), through CLIProxyAPI's own Copilot device login. Models come from the account's catalog; it sits in tier 2 so it backs up direct Claude and ChatGPT subscriptions, and Free (automatic model selection only) serves just the role aliases. New `copilot` router alias.

### IMPROVED

- CLIProxyAPI 8.1.24 (Copilot support, atomic auth-file writes, config reload across atomic renames).

### FIXED

- Grok login used a flag CLIProxyAPI does not have; it now uses `-xai-login` with current Grok model names.

## [26.12.131647]

### NEW

- Debug popup: "Copy and clear recorded reports" copies the report and starts the next one from now, so reports never overlap.

### IMPROVED

- Provider templates offer role aliases as ordered candidate lists; a model you chose that matches no candidate no longer takes an alias it does not fit (ChatGPT no longer claims `opus`/`sonnet`, Claude's `thoth-specialist` no longer falls to Haiku).
- With equal tier and weight, the provider added first keeps an alias.

### FIXED

- `thoth provider add` no longer crashes when a login leaves an empty or non-JSON auth file; such files are ignored and the credential check reports them with the reauth command.
- The model picker accepts `*` as its prompt suggests.
- CLIProxyAPI no longer warns that it cannot create its `static` directory.
- The debug report no longer flags the credential check's status table (`LAST ERROR` header) and normal start/finish lines as errors.

## [26.12.131639]

### NEW

- Hub tabs: Overview (default), Providers, Services, Routing and usage, Sub-agents, MCP, Clients, Updates and alerts. The tab is kept in the address (#providers etc.), and tabs with problems show a count.
- Overview dashboard: services, providers, 24 h requests and errors, GPU memory, sub-agents, MCP health and release at a glance, a "Needs attention" list with one-click fixes, and links to every service.
- Hub Sub-agents tab: list Claude Code's sub-agents with the model alias each uses and where that alias routes now; edit description, model, tool limits and prompt; add, remove, reset to thoth's version; and chat with an agent (its prompt and model, through the router as Claude Code would).
- Two more sub-agents, covering the rest of the original set: `triage` (fast read-only parsing on `haiku`) and `specialist` (hardest problems on `thoth-specialist`, only after an approved escalation).

### IMPROVED

- thoth updates no longer overwrite sub-agents edited in the Hub, or bring back ones removed there.

### FIXED

- The `lookup` sub-agent's description was not valid YAML, so Claude Code could skip it.

## [26.12.131628]

### FIXED

- Streamed replies from cloud providers arrived as unreadable bytes: CLIProxyAPI gzips its event streams, and the router and the Hub chat passed the compressed bytes on without saying so. They now decode them. This affected every streamed request the router sent to CLIProxyAPI (Claude Code sub-agents, Open WebUI) and showed in Hub Chat as "the model sent an empty reply".
- Hub Chat also accepts a reply that arrives as one JSON message or only as reasoning text.

## [26.12.131615]

### NEW

- Hub: a Chat button on each enabled provider opens a chat with that provider's models, picked from a list, with replies streamed through CLIProxyAPI. Nothing is saved; "New chat" starts over.

## [26.12.131541]

### NEW

- Debug popup: "Download full logs" saves every service's log (since the last reset, or the last 15 minutes) as a redacted text file, and rewrites the report to point to that file instead of carrying log excerpts.

## [26.12.131539]

### IMPROVED

- Debug reports now pull the problems out of each service's log as whole blocks with two lines of context on each side: tracebacks, ERROR/FATAL/FAILURE/panic lines, OS errors (OSError, Errno, permission denied, read-only file system, connection refused and similar) and processes that exited or crashed. Identical blocks are shown once with a count and their latest occurrence, so a crash loop is one entry. Warnings follow in their own, smaller section.

## [26.12.131534]

### IMPROVED

- CI loads Gemini-FastAPI the way its service does (its user, working directory and rendered settings) on every distro, and checks its restart limit is installed.

### FIXED

- Gemini-FastAPI no longer fails at start with `Read-only file system: 'data'`: its conversation store and media now live in `/var/lib/thoth/gemini-fastapi`.
- The Gemini-FastAPI restart limit now also reaches installs updated from an older release.

## [26.12.131527]

### IMPROVED

- The provider test for Gemini Web waits for Gemini-FastAPI to finish starting, and when it is down shows the error it logged (for example Google refusing the cookies) with the reauth command.
- Debug reports include a service's last log lines whenever it logged warnings or restarted, also while it is running.
- Gemini-FastAPI stops retrying after 5 failed starts in 5 minutes instead of restarting forever; saving new cookies clears the limit.

### FIXED

- Gemini-FastAPI no longer crash-loops on cookies saved in the old two-cookie form: they are left out until re-imported with `thoth provider reauth`.
- Cookie values are redacted one by one in debug reports, not only as a whole header.

## [26.12.131508]

### IMPROVED

- Gemini Web now signs in with the whole Cookie header of a signed-in gemini.google.com request (pasted, or a file holding the header or a browser cookie export), because Google no longer accepts `__Secure-1PSID` and `__Secure-1PSIDTS` alone. Cookies saved the old way are flagged with a `thoth provider reauth` hint.
- Gemini-FastAPI is pinned to a tested commit instead of following `main`, so upstream config changes can no longer break an install or update.
- Disabling a provider warns about aliases left without a target instead of refusing; enabling it again restores them.
- `/etc/thoth/hub.yaml` is written with its defaults, so the Hub access settings can be read and edited.

### FIXED

- Gemini-FastAPI no longer crash-loops with `secure_1psid: Extra inputs are not permitted` after its config schema changed upstream.

## [26.12.131352]

### FIXED

- `thoth update` from an older release no longer fails with `service_bind: command not found` and rolls back: new component scripts now load the new release's helper libraries.

## [26.12.130714]

### NEW
- `thoth provider add` detects which models the provider serves and lets you pick (plan models preselected; unattended runs take the preselection). Router aliases move to the closest chosen model.
- `thoth provider models <name> --choose` to re-detect and re-pick, and `thoth provider set <name> --offer alias=model` to point one alias.
- Thoth Hub sign-in: system password through PAM (`root` by default) or a trusted reverse proxy's forward_auth user/group header. Configure with `thoth hub login-users|forward-auth|show`.
- Hub service popups: status, config and secrets (masked until revealed), a live log, and start/stop/restart buttons. Each card keeps its commands in an ⓘ cheatsheet.
- Add, test, re-auth, pick models for, disable/enable and remove providers from the Hub, with a live terminal window for prompts, clickable sign-in links and a box for pasting the OAuth callback address.
- OAuth logins accept the pasted `http://localhost:<port>/...` callback address at the prompt, so no SSH tunnel is needed.
- Hub Debug button: a redacted, paste-ready report of every service's errors (right-click or long-press clears the recorded errors).
- Optional root terminal (xterm.js) in the Hub, off by default: `thoth hub terminal on`.
- Hub key manager: list, reveal, copy, create and remove router keys per client ("Manage keys"). Keys you add survive re-installs.
- Hub MCP panel: Claude Code's MCP servers with health checks, live logs per server, enable/disable/remove, a Configure dialog (env vars, headers, args; secrets stay masked) and an Add dialog with presets for GitHub, Gitea, Forgejo/Codeberg and Context7, or any custom command or URL. Tokens never appear on a command line.
- Watch the Playwright browser live from the Hub (noVNC): the new `browser-view` component runs it headed on a virtual screen, relayed through the Hub for signed-in users only.
- Dev tooling per language: TypeScript/ESLint/Prettier/Vitest/Biome, Bun, pyright/ruff/pytest, intelephense/PHPUnit/PHPStan/php-cs-fixer/Xdebug, gopls/delve/staticcheck/gofumpt/gotestsum, cargo-nextest, busted/luacheck, Maven and Gradle. Plus the `chrome-devtools` MCP server.
- Switch any service between loopback and all interfaces: `thoth expose <service> all|local|default`, or the Network section of its Hub popup. `thoth expose` lists what each service listens on.

### IMPROVED
- Cookie prompts for Gemini Web show how many characters were received (input stays hidden) and insist on `__Secure-1PSID`.
- `openai-compatible` providers need only `--base-url`; their models are detected.

### FIXED
- `thoth provider add` no longer fails its test when the plan's default model names don't exist upstream, and the test waits for the gateway to reload its config.
- Provider changes now reach CLIProxyAPI: it is restarted when its generated config changes, because it never noticed the atomically replaced file. Repeated changes no longer trip systemd's restart limit.
- The Hub no longer errors when `nvidia-smi` prints unexpected output.
- CloudCLI installs again: its npm package was renamed to `@cloudcli-ai/cloudcli` and the old name now fails to start; thoth installs the new package (1.37.13).

## [26.12.130526]

### NEW

### IMPROVED

### FIXED
- The pre-flight disk check counts space thoth already uses (from an earlier or interrupted run) as available, so re-runs no longer fail on free space.
- The pre-flight port check accepts ports held by thoth's own processes in any state (restarting, failed, or left over from an interrupted run) and only fails for other programs.

## [26.12.130450]

### NEW
- Ollama keep-alive choice: `--keep-alive 5m|15m|30m|60m|forever` at install (asked interactively), and `thoth ollama keep-alive <choice>` to change it later. Default is 30m.

### IMPROVED
- The coordinator model now unloads from VRAM 30 minutes after its last request instead of staying loaded forever.

### FIXED
- Re-running the installer no longer fails pre-flight when Ollama is already running: an existing `ollama.service`, a hand-started `ollama serve` or leftover llama-server runner is stopped (and the upstream service disabled) so thoth-ollama can take the GPU and port 11434.

## [26.12.130400]

### NEW
- `--no-system-upgrade` install option (system packages are upgraded by default).

### IMPROVED
- The installer can be re-run at any point to resume: interrupted dpkg runs are repaired, downloads and unpacks are atomic, and finished components and the Ollama fit check are skipped.
- Python is chosen per component and provided by uv, the distro (Debian backports, Ubuntu deadsnakes), or a source build as a last resort.
- Missing apt packages enable Ubuntu universe or Debian backports, and dev tools fall back to official binaries or vendor repos; PHP uses the distro package when it has 8.4.
- CI installs on Debian 13, Debian 12 and Ubuntu 24.04, interrupting and resuming each run.

### FIXED
- Install failure on Debian 13: Gemini-FastAPI now requires Python 3.13 but was built with 3.12.

## [26.12.122203]

### NEW
- Project rules (`CLAUDE.md`) and MIT license.
- Claude Code settings that disable AI attribution and deny reading `.env*` and `secrets/**`.
- Test CI workflow for `dev` and `main` (skips docs-only changes).
- CalVer release workflow that publishes GitHub Releases from `main`.
- Versioned git hooks that block commits to `main`, blocked author names, and AI co-author trailers.
- `install.sh` bootstrap (`curl | bash`): downloads a pinned release, checks its SHA-256 and runs `thoth install`.
- `thoth install` with pre-flight checks (GPU via `nvidia-smi`, OS, RAM, disk, ports, network), profiles, dry run, repair and idempotent re-runs.
- Native systemd installs, one user per service, versions side by side with a `current` symlink.
- Ollama coordinator (`qwen3.5:9b`) with an automatic context fit check (64K down to 32K, kept 100% on GPU).
- CLIProxyAPI gateway with a generated config, and Gemini-FastAPI for Gemini Web (Plus) behind it.
- thoth-router: Anthropic and OpenAI endpoints, alias chains by tier, 429 cooldowns, failover, privacy filter for OneProvider, coordinator escalation after repeated tool failures, and a request ledger.
- Thoth Hub landing page with service health, credential status summary, routing, usage and setup info.
- Claude Code wired to the router with capability sub-agents, a guard hook, MCP baseline and a `claude-direct` fallback.
- code-server with the Claude Code extension pinned to the coordinator, Open WebUI with sub-agents, and CloudCLI.
- `thoth provider` catalog/add/remove/enable/disable/set/reauth/test/models/undo for plans and subscriptions.
- Daily credential checks with webhook alerts (generic HMAC-signed JSON, Discord, Slack, ntfy).
- `thoth update` with check, dry run, per-service auto-rollback and an optional weekly schedule; `thoth rollback`.
- Release tarballs with SHA256SUMS, and CI that runs shellcheck, bats, pytest and a real no-GPU install.

### IMPROVED

### FIXED
