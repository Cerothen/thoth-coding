#!/usr/bin/env bash
# Claude Code CLI for the dev user, pointed at thoth-router so the local
# coordinator leads and cloud models act as sub-agents.

comp_claude_code_target() { printf '%s' "$CLAUDE_CODE_VERSION"; }
comp_claude_code_data() { printf '%s\n' "$(user_home "$DEV_USER")/.claude/settings.json"; }

comp_claude_code_install() {
  local version="$1"
  # The native installer manages its own versions under ~/.local/share/claude.
  run_as "$DEV_USER" bash -c "curl -fsSL https://claude.ai/install.sh | bash -s '$version'"
  state_set claude-code version "$version"
}

# Auto mode: behind a gateway Claude Code asks the API to review each tool call
# (a `safeguards` request field answered with `safeguard_results`). Ollama and
# CLIProxyAPI never answer it, so every action came back "can't check". With
# CLAUDE_CODE_AUTO_MODE_SERVER=0 Claude Code runs its own classifier request
# instead, through the router: claude-sonnet-* maps to the sonnet alias (cloud
# first, Ollama as the last resort).
claude_router_settings() {
  # CLAUDE_CODE_MAX_CONTEXT_TOKENS applies only to model IDs Claude Code does
  # not know (thoth-coordinator); sub-agents on Claude models keep their own.
  jq -n --arg key "$(router_key claude-code)" --arg window "$(coordinator_claude_window)" '{
    model: "thoth-coordinator",
    env: {
      ANTHROPIC_BASE_URL: "http://127.0.0.1:4000",
      ANTHROPIC_AUTH_TOKEN: $key,
      ANTHROPIC_MODEL: "thoth-coordinator",
      ANTHROPIC_DEFAULT_OPUS_MODEL: "opus",
      ANTHROPIC_DEFAULT_SONNET_MODEL: "sonnet",
      ANTHROPIC_DEFAULT_HAIKU_MODEL: "haiku",
      CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1",
      ENABLE_TOOL_SEARCH: "true",
      CLAUDE_CODE_AUTO_MODE_SERVER: "0",
      CLAUDE_CODE_AUTO_MODE_MODEL: "claude-sonnet-5-5",
      CLAUDE_CODE_MAX_CONTEXT_TOKENS: $window
    },
    cleanupPeriodDays: 31,
    hooks: {
      SessionStart: [{
        hooks: [{type: "command", command: "~/.claude/hooks/tool-access-guard.py"}]
      }],
      SubagentStart: [{
        hooks: [{type: "command", command: "~/.claude/hooks/tool-access-guard.py"}]
      }],
      UserPromptSubmit: [{
        hooks: [{type: "command", command: "~/.claude/hooks/hub-stop-guard.sh"},
                {type: "command", command: "~/.claude/hooks/tool-access-guard.py"}]
      }],
      PreToolUse: [{
        matcher: "*",
        hooks: [{type: "command", command: "~/.claude/hooks/hub-stop-guard.sh"}]
      }, {
        matcher: "Bash",
        hooks: [{type: "command", command: "~/.claude/hooks/pre-tool-use-guard.sh"}]
      }, {
        matcher: "mcp__.*__browser_(navigate|tabs)",
        hooks: [{type: "command", command: "~/.claude/hooks/untrusted-browser-guard.sh"}]
      }, {
        matcher: "*",
        hooks: [{type: "command", command: "~/.claude/hooks/tool-access-guard.py"}]
      }]
    }
  }'
}

# Installs the shipped sub-agents without undoing changes made in the Hub:
#  - an agent edited since thoth shipped it is left as it is;
#  - an agent removed in the Hub (listed in .thoth-removed) is not put back.
# .thoth-shipped/ keeps the copy thoth last installed, to tell the two apart.
claude_sync_agents() {
  local agents_dir="$1" shipped_dir="$1/.thoth-shipped" template name dest
  run_step mkdir -p "$shipped_dir"
  for template in "$THOTH_HOME"/templates/claude/agents/*.md; do
    name="$(basename "$template")"
    dest="$agents_dir/$name"
    if grep -qx "${name%.md}" "$agents_dir/.thoth-removed" 2>/dev/null; then
      continue
    fi
    if [[ -f "$dest" && -f "$shipped_dir/$name" ]] && ! cmp -s "$dest" "$shipped_dir/$name"; then
      log_info "[claude-code] keeping your edited sub-agent ${name%.md}"
      continue
    fi
    run_step cp "$template" "$dest"
    run_step cp "$template" "$shipped_dir/$name"
  done
}

comp_claude_code_configure() {
  local home claude_dir settings
  home="$(user_home "$DEV_USER")"
  claude_dir="$home/.claude"
  settings="$claude_dir/settings.json"

  run_step mkdir -p "$claude_dir/agents" "$claude_dir/hooks"
  local hook
  for hook in pre-tool-use-guard.sh untrusted-browser-guard.sh hub-stop-guard.sh tool-access-guard.py; do
    run_step cp "$THOTH_HOME/templates/claude/$hook" "$claude_dir/hooks/"
    run_step chmod 755 "$claude_dir/hooks/$hook"
  done
  # Replaced by tool-access-guard.py.
  run_step rm -f "$claude_dir/hooks/coordinator-delegate-guard.sh"
  claude_sync_agents "$claude_dir/agents"
  # Keep a CLAUDE.md the user already edited.
  [[ -f "$claude_dir/CLAUDE.md" ]] || run_step cp "$THOTH_HOME/templates/claude/CLAUDE.md" "$claude_dir/CLAUDE.md"

  if ! is_dry_run; then
    [[ -f "$settings" ]] || echo '{}' > "$settings"
    # Our keys win; anything else the user set is kept.
    # 26.12.140249 set a 32000 output cap that made things worse: drop ours, keep a user's own value.
    write_if_changed "$settings" "$(jq -s '.[0] * .[1]
      | if .env.CLAUDE_CODE_MAX_OUTPUT_TOKENS == "32000" then del(.env.CLAUDE_CODE_MAX_OUTPUT_TOKENS) else . end' \
      "$settings" <(claude_router_settings))" 600 || true
  fi

  # claude-direct: native login, no router. A separate config dir keeps the
  # router env vars in settings.json out of that profile.
  write_if_changed /usr/local/bin/claude-direct '#!/usr/bin/env bash
# Claude Code with native login and no router (fallback when Ollama or the router is down).
export CLAUDE_CONFIG_DIR="$HOME/.claude-direct"
unset ANTHROPIC_BASE_URL ANTHROPIC_AUTH_TOKEN ANTHROPIC_MODEL
exec "$HOME/.local/bin/claude" "$@"' 755 || true

  claude_install_mcp_baseline
  run_step chown -R "$DEV_USER:$DEV_USER" "$claude_dir"
}

# Runs the dev user's claude with the dev user's own HOME. Plain `runuser -u`
# keeps root's HOME, so claude read and wrote /root/.claude.json and the MCP
# servers never reached the dev user's config.
claude_as_dev() {
  local home
  home="$(user_home "$DEV_USER")"
  run_step runuser -u "$DEV_USER" -- env -i LANG=C.UTF-8 HOME="$home" USER="$DEV_USER" \
    PATH="$home/.local/bin:/usr/local/bin:/usr/bin:/bin" \
    bash -c 'cd "$HOME" && exec "$HOME/.local/bin/claude" "$@"' claude "$@"
}

# MCP baseline: loaded lazily (ENABLE_TOOL_SEARCH), so idle servers cost no context.
claude_install_mcp_baseline() {
  local claude_bin
  claude_bin="$(user_home "$DEV_USER")/.local/bin/claude"
  is_dry_run || [[ -x "$claude_bin" ]] || return 0
  # With browser-view installed, Playwright's browser runs headed on the
  # virtual screen so the Hub can show it; otherwise headless.
  local browser_args="--browser chromium --no-sandbox --headless" display_env=""
  if [[ -n "$(state_get browser-view version)" ]]; then
    browser_args="--browser chromium --no-sandbox"
    display_env="-e DISPLAY=:99"
  fi
  local playwright_mcp="npx -y @playwright/mcp@${PLAYWRIGHT_MCP_VERSION}"
  # playwright-insecure accepts untrusted (self-signed) certificates. Its own
  # fresh profile keeps it off the main browser's sign-ins, and ask rules make
  # Claude Code ask before it opens a site (see claude_ask_before_untrusted).
  local -a servers=(
    "context7 -- npx -y @upstash/context7-mcp"
    "playwright $display_env -- $playwright_mcp $browser_args"
    "playwright-insecure $display_env -- $playwright_mcp $browser_args --isolated --ignore-https-errors"
    "chrome-devtools -- npx -y chrome-devtools-mcp@latest --headless --isolated"
    "serena -- uvx --from git+https://github.com/oraios/serena serena start-mcp-server --context claude-code"
  )
  # Web search through the local SearXNG (components/searxng.sh); needs no key.
  if [[ -n "$(state_get searxng version)" ]]; then
    servers+=("searxng -e SEARXNG_URL=http://127.0.0.1:8888 -- npx -y mcp-searxng@${MCP_SEARXNG_VERSION}")
  fi
  # Bump when the baseline changes: servers thoth added earlier are re-added.
  local baseline_rev=5 refresh=0
  [[ "$(state_get claude-code mcp_baseline)" == "$baseline_rev" ]] || refresh=1
  local entry name
  for entry in "${servers[@]}"; do
    name="${entry%% *}"
    # Servers the user disabled in the Hub stay disabled.
    if [[ -f "$THOTH_ETC/mcp-disabled.json" ]] && jq -e --arg n "$name" 'has($n)' "$THOTH_ETC/mcp-disabled.json" >/dev/null 2>&1; then
      continue
    fi
    if ! is_dry_run && claude_as_dev mcp get "$name" >/dev/null 2>&1; then
      [[ "$refresh" == "1" ]] || continue
      claude_as_dev mcp remove "$name" --scope user >/dev/null 2>&1 || true
    fi
    # shellcheck disable=SC2086
    claude_as_dev mcp add --scope user $entry >/dev/null 2>&1 \
      || log_warn "[claude-code] MCP server $name not added"
  done
  claude_install_thoth_mcp "$claude_bin" "$refresh"
  claude_ask_before_untrusted playwright-insecure
  state_set claude-code mcp_baseline "$baseline_rev"
  claude_migrate_mcp_args
}

# A browser that accepts untrusted certificates can open any site, so Claude
# Code asks before it does. Navigations go through the untrusted-browser-guard
# hook (asks for hostnames, allows IP addresses); these ask rules cover the
# tools that run page JavaScript, which can go anywhere. Ask rules prompt in
# every permission mode. Keep in sync with UNTRUSTED_ASK_TOOLS in
# router/thoth_router/agent/mcp.py.
claude_ask_before_untrusted() {
  local name="$1" settings rules dropped
  settings="$(user_home "$DEV_USER")/.claude/settings.json"
  is_dry_run && return 0
  [[ -f "$settings" ]] || return 0
  rules="$(jq -n --arg n "$name" '["browser_evaluate", "browser_run_code"] | map("mcp__\($n)__\(.)")')"
  # 26.12.140044 asked for every navigation; the hook decides those now.
  dropped="$(jq -n --arg n "$name" '["browser_navigate", "browser_tabs"] | map("mcp__\($n)__\(.)")')"
  write_if_changed "$settings" "$(jq --argjson rules "$rules" --argjson dropped "$dropped" \
    '.permissions.ask = (((.permissions.ask // []) - $dropped + $rules) | unique)' "$settings")" 600 || true
}

# Serena renamed its 'ide-assistant' context to 'claude-code' and warns on
# every start; update servers added before thoth switched (baseline or preset).
claude_migrate_mcp_args() {
  local config
  config="$(user_home "$DEV_USER")/.claude.json"
  is_dry_run && return 0
  [[ -f "$config" ]] || return 0
  local filter='(.mcpServers // {}) | [.[] | (.args // []) | join(" ") | select(test("--context ide-assistant"))] | length > 0'
  jq -e "$filter" "$config" >/dev/null 2>&1 || return 0
  local tmp="$config.thoth-tmp"
  jq '.mcpServers |= with_entries(if (.value.args | type) == "array"
        then .value.args |= map(if . == "ide-assistant" then "claude-code" else . end) else . end)' \
    "$config" > "$tmp" || { rm -f "$tmp"; return 0; }
  chown --reference="$config" "$tmp"
  chmod --reference="$config" "$tmp"
  mv -f "$tmp" "$config"
  log_info "[claude-code] Serena now uses its 'claude-code' context"
}

# The thoth MCP server (router /mcp): facts about this install for Claude Code.
# The claude-code router key names the client, so the Hub's Thoth MCP tab
# decides what it may read or change. Re-added when the key changes.
claude_install_thoth_mcp() {
  local claude_bin="$1" refresh="$2" key current
  if [[ -f "$THOTH_ETC/mcp-disabled.json" ]] && jq -e 'has("thoth")' "$THOTH_ETC/mcp-disabled.json" >/dev/null 2>&1; then
    return 0
  fi
  if is_dry_run; then
    log_info "[dry-run] claude mcp add --transport http thoth http://127.0.0.1:4000/mcp (router key header)"
    return 0
  fi
  key="$(router_key claude-code)"
  current="$(jq -r '.mcpServers.thoth.headers.Authorization // empty' "$(user_home "$DEV_USER")/.claude.json" 2>/dev/null)"
  [[ "$refresh" == "1" || "$current" != "Bearer $key" ]] || return 0
  claude_as_dev mcp remove thoth --scope user >/dev/null 2>&1 || true
  local output
  output="$(claude_as_dev mcp add --scope user --transport http thoth \
    http://127.0.0.1:4000/mcp --header "Authorization: Bearer $key" 2>&1)" && return 0
  log_warn "[claude-code] thoth MCP server not added: ${output//$key/<key>}"
}

comp_claude_code_verify() {
  runuser -u "$DEV_USER" -- "$(user_home "$DEV_USER")/.local/bin/claude" --version >/dev/null
}
