#!/usr/bin/env bash
# MCP bridge: lets Open WebUI use the MCP servers Claude Code has.
#
# The component and unit keep the name "mcpo" from the bridge it replaced;
# since 26.12.14 it runs mcp-proxy (github.com/sparfenyuk/mcp-proxy).
#
# Claude Code's list (~dev/.claude.json) is the one source of truth; the
# code-server extension and CloudCLI run the same claude, so they share it.
# Open WebUI only speaks MCP over Streamable HTTP, so `thoth-admin mcp-sync`:
#   - runs stdio (and SSE) servers in mcp-proxy, which serves each one as a
#     native MCP server at http://127.0.0.1:8811/servers/<name>/mcp. Native,
#     not OpenAPI: Open WebUI shows tool images (screenshots) to the user only
#     for MCP servers, and reads MCP connections live (no restarts);
#   - registers HTTP servers in Open WebUI directly.
# A path unit runs the sync whenever ~/.claude.json changes.

MCPO_PORT=8811

comp_mcpo_target() { printf '%s' "$MCP_PROXY_VERSION"; }
comp_mcpo_unit() { printf 'thoth-mcpo'; }
comp_mcpo_data() { printf '%s\n' "$THOTH_ETC/mcpo"; }

comp_mcpo_install() {
  local version="$1" dir
  dir="$(version_dir mcpo "$version")"
  if ! version_complete mcpo "$version"; then
    run_step mkdir -p "$dir"
    make_venv "$dir" "$MCPO_PYTHON"
    run_step uv pip install --python "$dir/venv/bin/python" "mcp-proxy==${version}"
    mark_complete mcpo "$version"
  fi
  flip_current mcpo "$version"
}

comp_mcpo_configure() {
  run_step mkdir -p "$THOTH_ETC/mcpo"
  run_step chown "root:$DEV_USER" "$THOTH_ETC/mcpo"
  run_step chmod 750 "$THOTH_ETC/mcpo"
  write_if_changed "$THOTH_ETC/env/mcpo.env" "MCPO_API_KEY=$(secret_get_or_create MCPO_API_KEY)
MCPO_PORT=$MCPO_PORT
MCPO_CONFIG=$THOTH_ETC/mcpo/config.json
PATH=$(user_home "$DEV_USER")/.local/bin:/usr/local/bin:/usr/bin:/bin" 600 || true

  DEV_USER="$DEV_USER" MCPO_PYTHON="$(current_link mcpo)/venv/bin/python" \
    MCPO_LAUNCHER="$(stable_thoth_home)/templates/mcpo/launch.py" \
    install_unit thoth-mcpo.service DEV_USER MCPO_PYTHON MCPO_LAUNCHER
  install_unit thoth-mcp-sync.service
  DEV_HOME="$(user_home "$DEV_USER")" install_unit thoth-mcp-sync.path DEV_HOME
  run_step systemctl enable thoth-mcpo >/dev/null 2>&1 || true
  # Restart, not just enable: a watch that hit its trigger limit stays failed,
  # and a changed unit file only takes effect on restart.
  run_step systemctl reset-failed thoth-mcp-sync.path >/dev/null 2>&1 || true
  run_step systemctl enable thoth-mcp-sync.path >/dev/null 2>&1 || true
  run_step systemctl restart thoth-mcp-sync.path >/dev/null 2>&1 || true
  # Writes the bridge config, (re)starts the bridge and registers everything in Open WebUI.
  run_step "$THOTH_ADMIN_BIN" mcp-sync --restart-bridge
}

# Healthy when the bridge answers, or when there is nothing to bridge yet.
comp_mcpo_verify() {
  if ! jq -e '(.mcpServers // {}) | length > 0' "$THOTH_ETC/mcpo/config.json" >/dev/null 2>&1; then
    return 0
  fi
  wait_for_http_any "http://127.0.0.1:$MCPO_PORT/status" 120
}
