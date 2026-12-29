<picture>
  <source media="(prefers-color-scheme: dark)" srcset="branding/logo-on-dark.svg">
  <img src="branding/logo-on-light.svg" alt="Thoth" height="72">
</picture>

# thoth-coding

A self-hosted AI coding platform for one Proxmox LXC with an RTX 3060 (12 GB).
A local Ollama model coordinates; your paid and free subscriptions do the heavy
lifting as sub-agents through one gateway.

| Service | Port | What it does |
| --- | --- | --- |
| thoth-router + Thoth Hub | 4000 (LAN) | Front door for every client; landing page with health, credentials and commands |
| code-server | 8080 (LAN) | VS Code in the browser, Claude Code extension pinned to the router |
| Open WebUI | 3000 (LAN) | Chat with sub-agents, timers and automations |
| CloudCLI | 3001 (LAN) | Claude Code sessions from a phone |
| CLIProxyAPI | 8317 (local) | Single gateway to Claude, ChatGPT, Grok, GitHub Copilot, Antigravity, Gemini Web, OneProvider, API keys |
| Gemini-FastAPI | 8000 (local) | Gemini Web (Plus) on cookies, behind CLIProxyAPI |
| SearXNG | 8888 (local) | Private web search for Claude Code (MCP) and Open WebUI, no API keys |
| Ollama | 11434 (local) | `thoth-coordinator` (qwen3.5:9b), pinned in VRAM |

Everything installs natively (no Docker) as systemd services, one system user
per service, versions side by side under `/opt/thoth/<service>/<version>`.
Caddy serves every web UI over HTTPS on port 443 (self-signed; port 80 redirects): `/` Open WebUI, `/hub/`, `/code/`, `/proxyadmin`, `/searxng/`, CloudCLI on `:3443`. Each service also keeps its own port. See docs/operations.md.
Nothing ever runs on the Proxmox host.

## Install

Inside the LXC, as root:

```bash
curl -fsSL https://raw.githubusercontent.com/Cerothen/thoth-coding/main/install.sh | bash -s -- --unattended
```

Useful options: `--profile minimal|full`, `--components a,b`, `--skip c`,
`--bind <LAN IP>`, `--dev-user <name>` (default `coder`), `--dry-run`,
`--repair`, `--version <tag>`, `--install-nvidia-userspace`.
Re-running is safe at any point, including after a failure or a reboot mid-install:
it repairs interrupted apt runs, skips finished components, and reconfigures
without losing keys or logins. Missing dependencies are resolved automatically
(Ubuntu universe, Debian backports, vendor repos, uv-managed Python, and a
Python source build as a last resort).

Pre-flight stops early, with a fix hint, if `nvidia-smi` can't see the GPU,
the OS isn't Debian 12/13 or Ubuntu 24.04/26.04, there's less than 16 GB RAM
or 60 GB free disk, a port is taken, or the network is down.

## After install

```bash
thoth provider catalog                       # what you can add
thoth provider add claude                    # OAuth login, then wired in everywhere
thoth provider add copilot --plan free       # GitHub device login (github.com/login/device); plans: free, pro, pro-plus, max, business
thoth provider add oneprovider --api-key-file ~/op.key
thoth provider add gemini-web --cookie-file ~/gemini-cookie.txt   # the "cookie" request header of a signed-in gemini.google.com tab
thoth provider browser-login gemini-web    # or: sign in once in a browser thoth keeps (Hub: Sign in with browser); refreshed automatically
thoth notify set --url https://ntfy.sh/my-topic --format ntfy
thoth doctor
```

The base install runs on Ollama alone. Every provider change regenerates the
CLIProxyAPI config, the router's alias chains and the hub, and can be undone
with `thoth provider undo`.

## How Claude Code is wired

`~/.claude/settings.json` points `ANTHROPIC_BASE_URL` at the router with the
main model `thoth-coordinator` (Ollama, Anthropic API, no translation).
Sub-agents in `~/.claude/agents/` ask for capability aliases
(`thoth-single-file`, `thoth-multi-file`, `thoth-research`, `thoth-review`,
`thoth-local`); the router sends each to the first healthy provider by tier.
After two identical tool failures in a row, the coordinator's turn is retried
on `sonnet`. `claude-direct` starts Claude Code with your native login and no
router.

## Updates

```bash
thoth update --check       # installed vs the latest release's versions.lock
thoth update --dry-run     # exact steps and downtime
thoth update --yes         # apply; a failed health check rolls that service back
thoth rollback open-webui  # manual rollback
```

More: [docs/operations.md](docs/operations.md), [providers.d/README.md](providers.d/README.md).
