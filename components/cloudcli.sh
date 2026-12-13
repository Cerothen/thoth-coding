#!/usr/bin/env bash
# CloudCLI (claude-code-ui): resume Claude Code sessions from a phone.
# Runs as the dev user so it sees ~/.claude and inherits the router settings.

comp_cloudcli_target() { printf '%s' "$CLOUDCLI_VERSION"; }
comp_cloudcli_unit() { printf 'thoth-cloudcli'; }
comp_cloudcli_data() { printf '%s\n' "$(user_home "$DEV_USER")/.claude-code-ui"; }

comp_cloudcli_install() {
  local version="$1" dir
  dir="$(version_dir cloudcli "$version")"
  if ! version_complete cloudcli "$version"; then
    run_step mkdir -p "$dir"
    run_step npm install --prefix "$dir" --omit=dev --no-fund --no-audit "@cloudcli-ai/cloudcli@${version}"
    mark_complete cloudcli "$version"
  fi
  flip_current cloudcli "$version"
}

# The package has shipped its binary under more than one name.
cloudcli_bin() {
  local bin_dir candidate
  bin_dir="$(current_link cloudcli)/node_modules/.bin"
  for candidate in cloudcli claude-code-ui; do
    [[ -x "$bin_dir/$candidate" ]] && { printf '%s' "$bin_dir/$candidate"; return 0; }
  done
  printf '%s' "$bin_dir/claude-code-ui"
}

comp_cloudcli_configure() {
  # CloudCLI reads an optional .env next to its code and logs an error when
  # there is none; its settings come from the unit's environment instead.
  local dotenv
  dotenv="$(current_link cloudcli)/node_modules/@cloudcli-ai/cloudcli/.env"
  [[ -d "$(dirname "$dotenv")" && ! -e "$dotenv" ]] && run_step touch "$dotenv"
  write_if_changed "$THOTH_ETC/env/cloudcli.env" "SERVER_PORT=3001
PORT=3001
HOST=$(service_bind cloudcli "$BIND_ADDR")
PATH=$(user_home "$DEV_USER")/.local/bin:/usr/local/bin:/usr/bin:/bin" 600 || true
  DEV_USER="$DEV_USER" CLOUDCLI_BIN="$(cloudcli_bin)" \
    install_unit thoth-cloudcli.service DEV_USER CLOUDCLI_BIN
  enable_and_restart thoth-cloudcli
}

comp_cloudcli_verify() { wait_for_http "http://127.0.0.1:3001/" 60; }
