#!/usr/bin/env bash
# thoth-router: the front door for every client, plus the Thoth Hub page
# and the thoth-admin tool that renders every generated config.

ROUTER_URL="http://127.0.0.1:4000"
THOTH_ADMIN_BIN="/usr/local/lib/thoth/thoth-admin"

comp_router_target() { printf '%s' "$THOTH_VERSION"; }
comp_router_unit() { printf 'thoth-router'; }
comp_router_data() { printf '%s\n' "$THOTH_VAR/router" "$THOTH_ETC/routes.yaml" "$THOTH_ETC/providers.yaml"; }

comp_router_install() {
  local version="$1" dir
  dir="$(version_dir router "$version")"
  ensure_service_user thoth-router "$THOTH_VAR/router"
  run_step usermod -aG thoth thoth-router
  run_step mkdir -p "$dir"
  make_venv "$dir" "$PYTHON_VERSION"
  # Always reinstall the package: cheap, and picks up a changed checkout.
  run_step uv pip install --reinstall-package thoth-router --python "$dir/venv/bin/python" "$THOTH_HOME/router"
  mark_complete router "$version"
  flip_current router "$version"
  run_step mkdir -p "$(dirname "$THOTH_ADMIN_BIN")"
  run_step ln -sfn "$(current_link router)/venv/bin/thoth-admin" "$THOTH_ADMIN_BIN"
}

# Creates one router key per client; clients never share a key.
router_ensure_keys() {
  local keys_file="$THOTH_ETC/router-keys" client key content=""
  for client in claude-code open-webui cloudcli admin; do
    key="$(secret_get_or_create "ROUTER_KEY_${client//-/_}")"
    content+="${client} thk-${key}"$'\n'
  done
  write_if_changed "$keys_file" "${content%$'\n'}" 640 || true
  run_step chgrp thoth-router "$keys_file"
}

router_key() {
  printf 'thk-%s' "$(secret_get_or_create "ROUTER_KEY_${1//-/_}")"
}

comp_router_configure() {
  run_step mkdir -p "$THOTH_VAR/router" "$THOTH_VAR/hub"
  run_step chown thoth-router:thoth-router "$THOTH_VAR/router"
  router_ensure_keys

  write_if_changed "$THOTH_ETC/env/router.env" "THOTH_ETC=$THOTH_ETC
THOTH_VAR=$THOTH_VAR
THOTH_BIND=$BIND_ADDR
THOTH_ROUTES=$THOTH_ETC/routes.yaml
THOTH_KEYS_FILE=$THOTH_ETC/router-keys
THOTH_LEDGER=$THOTH_VAR/router/ledger.db
THOTH_STATE_FILE=$THOTH_STATE_FILE
OLLAMA_URL=http://127.0.0.1:11434
CLIPROXY_URL=http://127.0.0.1:8317
CLIPROXY_KEY=$(secret_get_or_create CLIPROXY_CLIENT_KEY)" 600 || true

  # First render: routes.yaml, CLIProxyAPI config and hub data.
  run_step "$THOTH_ADMIN_BIN" render

  ROUTER_BIN="$(current_link router)/venv/bin/uvicorn" BIND_ADDR="$BIND_ADDR" \
    install_unit thoth-router.service ROUTER_BIN BIND_ADDR
  enable_and_restart thoth-router

  # Daily credential check, plus an immediate one when the router flags
  # repeated 401/403s from a provider.
  local unit
  for unit in thoth-credcheck.service thoth-credcheck.timer thoth-authalert.service thoth-authalert.path; do
    install_unit "$unit"
  done
  run_step touch "$THOTH_VAR/router/auth-alert"
  run_step chown thoth-router:thoth-router "$THOTH_VAR/router/auth-alert"
  run_step systemctl enable --now thoth-credcheck.timer thoth-authalert.path
}

comp_router_verify() {
  wait_for_http "$ROUTER_URL/health" 30
}
