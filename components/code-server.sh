#!/usr/bin/env bash
# code-server: VS Code in the browser, running as the dev user.

comp_code_server_target() { printf '%s' "$CODE_SERVER_VERSION"; }
comp_code_server_unit() { printf 'thoth-code-server'; }
comp_code_server_data() { printf '%s\n' "$(user_home "$DEV_USER")/.local/share/code-server/User"; }

comp_code_server_install() {
  local version="$1"
  install_archive code-server "$version" \
    "https://github.com/coder/code-server/releases/download/v${version}/code-server-${version}-linux-amd64.tar.gz" \
    --strip-components=1
  flip_current code-server "$version"
  run_step ln -sfn "$(current_link code-server)/bin/code-server" /usr/local/bin/code-server
}

# Extensions from Open VSX. Language extensions only in the full profile.
CODE_SERVER_EXTENSIONS_CORE=(anthropic.claude-code eamodio.gitlens editorconfig.editorconfig)
CODE_SERVER_EXTENSIONS_FULL=(
  bmewburn.vscode-intelephense-client dbaeumer.vscode-eslint esbenp.prettier-vscode
  redhat.java vscjava.vscode-java-debug rust-lang.rust-analyzer vadimcn.vscode-lldb
  golang.go sumneko.lua johnnymorganz.stylua timonwong.shellcheck
)

comp_code_server_configure() {
  local home config_dir settings password
  home="$(user_home "$DEV_USER")"
  config_dir="$home/.config/code-server"
  settings="$home/.local/share/code-server/User/settings.json"
  password="$(secret_get_or_create CODE_SERVER_PASSWORD)"

  write_if_changed "$config_dir/config.yaml" "bind-addr: $(service_bind code-server "$BIND_ADDR"):8080
auth: password
password: ${password}
cert: false" 600 || true

  # Pin the Claude Code extension to the router so its model dropdown
  # cannot silently bypass the coordinator. It runs the installed claude
  # (the same binary, settings.json, sub-agents and MCP servers as the
  # terminal) instead of the copy bundled in the extension, and skips the
  # claude.ai sign-in screen because the router is the provider.
  local router_settings
  router_settings="$(jq -n --arg key "$(router_key claude-code)" --arg claude /usr/local/bin/thoth-claude-for-vscode '{
    "claudeCode.selectedModel": "thoth-coordinator",
    "claudeCode.claudeProcessWrapper": $claude,
    "claudeCode.disableLoginPrompt": true,
    "claudeCode.environmentVariables": [
      {"name": "ANTHROPIC_BASE_URL", "value": "http://127.0.0.1:4000"},
      {"name": "ANTHROPIC_AUTH_TOKEN", "value": $key}
    ],
    "security.workspace.trust.enabled": false,
    "chat.disableAIFeatures": true,
    "github.copilot.enable": {"*": false},
    "github.copilot.chat.enabled": false,
    "chat.commandCenter.enabled": false,
    "telemetry.telemetryLevel": "off",
    "workbench.startupEditor": "none"
  }')"
  if ! is_dry_run; then
    mkdir -p "$(dirname "$settings")"
    [[ -f "$settings" ]] || echo '{}' > "$settings"
    local merged
    merged="$(jq -s '.[0] * .[1]' "$settings" <(echo "$router_settings"))"
    write_if_changed "$settings" "$merged" 600 || true
    chown -R "$DEV_USER:$DEV_USER" "$home/.config" "$home/.local"
  fi

  local ext extensions=("${CODE_SERVER_EXTENSIONS_CORE[@]}")
  [[ "$THOTH_PROFILE" == "full" ]] && extensions+=("${CODE_SERVER_EXTENSIONS_FULL[@]}")
  for ext in "${extensions[@]}"; do
    run_as "$DEV_USER" code-server --install-extension "$ext" >/dev/null 2>&1 \
      || log_warn "[code-server] extension $ext not installed (missing on Open VSX?)"
  done

  # The extension calls its process wrapper with the bundled binary's path
  # first when it ships one; drop that path and run the installed claude.
  # shellcheck disable=SC2016  # expanded by the wrapper at run time
  write_if_changed /usr/local/bin/thoth-claude-for-vscode '#!/bin/sh
# Claude Code VS Code extension -> the installed claude (router, sub-agents, MCP).
case "$1" in */claude|*/claude-*) [ -x "$1" ] && shift ;; esac
exec "$HOME/.local/bin/claude" "$@"' 755 || true
  code_server_patch_claude_webview "$home"

  DEV_USER="$DEV_USER" CODE_SERVER_BIN="$(current_link code-server)/bin/code-server" \
    install_unit thoth-code-server.service DEV_USER CODE_SERVER_BIN
  enable_and_restart thoth-code-server
}

# The Claude Code chat panel calls crypto.randomUUID(), which browsers only
# offer on HTTPS or localhost; opened as http://<lan-ip>:8080 the panel stays
# blank. A one-line polyfill (built on getRandomValues, which works on plain
# HTTP) goes in front of the webview bundle. Re-applied after every extension
# update; a marker keeps it from being added twice. Opening code-server through
# an HTTPS reverse proxy needs none of this.
code_server_patch_claude_webview() {
  local home="$1" bundle marker="/* thoth: randomUUID polyfill */"
  local polyfill="$marker"'if(globalThis.crypto&&!crypto.randomUUID){crypto.randomUUID=function(){var b=crypto.getRandomValues(new Uint8Array(16));b[6]=b[6]&15|64;b[8]=b[8]&63|128;var h=Array.from(b,function(x){return(x+256).toString(16).slice(1)}).join("");return h.slice(0,8)+"-"+h.slice(8,12)+"-"+h.slice(12,16)+"-"+h.slice(16,20)+"-"+h.slice(20)}}'
  is_dry_run && return 0
  for bundle in "$home"/.local/share/code-server/extensions/anthropic.claude-code-*/webview/index.js; do
    [[ -f "$bundle" ]] || continue
    head -c 200 "$bundle" | grep -qF "$marker" && continue
    { printf '%s\n' "$polyfill"; cat "$bundle"; } > "$bundle.thoth-tmp" && mv "$bundle.thoth-tmp" "$bundle"
    chown "$DEV_USER:$DEV_USER" "$bundle"
    log_info "[code-server] Claude Code panel patched to work over plain HTTP"
  done
}

comp_code_server_verify() {
  wait_for_http "http://127.0.0.1:8080/healthz" 30 || wait_for_http "http://${BIND_ADDR/0.0.0.0/127.0.0.1}:8080/healthz" 10
}
