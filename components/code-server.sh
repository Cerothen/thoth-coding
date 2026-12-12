#!/usr/bin/env bash
# code-server: VS Code in the browser, running as the dev user.

comp_code_server_target() { printf '%s' "$CODE_SERVER_VERSION"; }
comp_code_server_unit() { printf 'thoth-code-server'; }
comp_code_server_data() { printf '%s\n' "$(user_home "$DEV_USER")/.local/share/code-server/User"; }

comp_code_server_install() {
  local version="$1" dir tarball
  dir="$(version_dir code-server "$version")"
  tarball="/tmp/code-server-$version.tar.gz"
  run_step mkdir -p "$dir"
  download "https://github.com/coder/code-server/releases/download/v${version}/code-server-${version}-linux-amd64.tar.gz" "$tarball"
  run_step tar -xzf "$tarball" -C "$dir" --strip-components=1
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

  write_if_changed "$config_dir/config.yaml" "bind-addr: ${BIND_ADDR}:8080
auth: password
password: ${password}
cert: false" 600 || true

  # Pin the Claude Code extension to the router so its model dropdown
  # cannot silently bypass the coordinator.
  local router_settings
  router_settings="$(jq -n --arg key "$(router_key claude-code)" '{
    "claudeCode.selectedModel": "thoth-coordinator",
    "claudeCode.environmentVariables": [
      {"name": "ANTHROPIC_BASE_URL", "value": "http://127.0.0.1:4000"},
      {"name": "ANTHROPIC_AUTH_TOKEN", "value": $key}
    ],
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

  DEV_USER="$DEV_USER" CODE_SERVER_BIN="$(current_link code-server)/bin/code-server" \
    install_unit thoth-code-server.service DEV_USER CODE_SERVER_BIN
  enable_and_restart thoth-code-server
}

comp_code_server_verify() {
  wait_for_http "http://127.0.0.1:8080/healthz" 30 || wait_for_http "http://${BIND_ADDR/0.0.0.0/127.0.0.1}:8080/healthz" 10
}
