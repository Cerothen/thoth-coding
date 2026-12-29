#!/usr/bin/env bash
# Open WebUI: chat, sub-agents, timers and automations, through the router.

comp_open_webui_target() { printf '%s' "$OPEN_WEBUI_VERSION"; }
comp_open_webui_unit() { printf 'thoth-open-webui'; }
comp_open_webui_data() { printf '%s\n' "$THOTH_VAR/open-webui"; }

comp_open_webui_install() {
  local version="$1" dir
  dir="$(version_dir open-webui "$version")"
  ensure_service_user thoth-openwebui "$THOTH_VAR/open-webui"
  if ! version_complete open-webui "$version"; then
    run_step mkdir -p "$dir"
    # Open WebUI supports Python >=3.11,<3.13 (see versions.lock).
    make_venv "$dir" "$OPEN_WEBUI_PYTHON"
    run_step uv pip install --python "$dir/venv/bin/python" "open-webui==${version}"
    mark_complete open-webui "$version"
  fi
  flip_current open-webui "$version"
}

comp_open_webui_configure() {
  run_step mkdir -p "$THOTH_VAR/open-webui"
  run_step chown -R thoth-openwebui:thoth-openwebui "$THOTH_VAR/open-webui"
  # Open WebUI copies its static files at every start; the default target is
  # inside the read-only install dir (ProtectSystem), so keep them with the data.
  write_if_changed "$THOTH_ETC/env/open-webui.env" "DATA_DIR=$THOTH_VAR/open-webui
STATIC_DIR=$THOTH_VAR/open-webui/static
WEBUI_SECRET_KEY=$(secret_get_or_create OPEN_WEBUI_SECRET)
ENABLE_OLLAMA_API=false
ENABLE_OPENAI_API=true
OPENAI_API_BASE_URL=http://127.0.0.1:4000/v1
OPENAI_API_KEY=$(router_key open-webui)
DEFAULT_MODELS=thoth-coordinator
ENABLE_SUBAGENTS=true
ENABLE_PERSISTENT_CONFIG=true
ANONYMIZED_TELEMETRY=false
DO_NOT_TRACK=true
SCARF_NO_ANALYTICS=true" 600 || true

  # OIDC sign-in, if the Hub has it (written by thoth-admin, also on render).
  run_step "$THOTH_ADMIN_BIN" render >/dev/null

  OPEN_WEBUI_BIN="$(current_link open-webui)/venv/bin/open-webui" BIND_ADDR="$(service_bind open-webui "$BIND_ADDR")" \
    install_unit thoth-open-webui.service OPEN_WEBUI_BIN BIND_ADDR
  enable_and_restart thoth-open-webui

  # The thoth MCP server and every Claude Code MCP server, as Open WebUI tool
  # servers (components/mcpo.sh). Open WebUI creates its settings rows on
  # first start, so wait for it before writing.
  if ! is_dry_run && wait_for_http "http://127.0.0.1:3000/health" 180; then
    "$THOTH_ADMIN_BIN" mcp-sync || log_warn "could not register the MCP servers in Open WebUI; retry: thoth mcp sync"
  fi
}

comp_open_webui_verify() {
  # First start runs DB migrations and can take a while.
  wait_for_http "http://127.0.0.1:3000/health" 180
}
