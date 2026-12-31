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
  router_build_hub
  make_venv "$dir" "$PYTHON_VERSION"
  # Always reinstall the package: cheap, and picks up a changed checkout.
  run_step uv pip install --reinstall-package thoth-router --python "$dir/venv/bin/python" "$THOTH_HOME/router"
  router_fetch_xterm "$dir/static"
  router_fetch_novnc "$dir/static"
  mark_complete router "$version"
  flip_current router "$version"
  run_step mkdir -p "$(dirname "$THOTH_ADMIN_BIN")"
  run_step ln -sfn "$(current_link router)/venv/bin/thoth-admin" "$THOTH_ADMIN_BIN"
}

# The Hub's pages. A release brings them built and leaves their source out; a
# checkout (--from-source) builds them, again only when something changed.
router_build_hub() {
  local web="$THOTH_HOME/router/web" built="$THOTH_HOME/router/thoth_router/static/app/index.html"
  [[ -d "$web" ]] || return 0
  if [[ -f "$built" && -z "$(find "$web" "$THOTH_HOME/branding/fonts" -name node_modules -prune -o -type f -newer "$built" -print -quit)" ]]; then
    return 0
  fi
  local had_modules=0
  [[ -d "$web/node_modules" ]] && had_modules=1
  run_step npm ci --prefix "$web" --no-fund --no-audit
  run_step npm run build --prefix "$web"
  # Some 300 MB that only the build needs; a developer's own stay.
  [[ "$had_modules" == 1 ]] || run_step rm -rf "$web/node_modules"
}

# xterm.js for the Hub's optional root terminal. Served by the router, so the
# Hub works without internet access from the browser.
router_fetch_xterm() {
  local static="$1" downloads="$THOTH_VAR/downloads" tmp
  [[ -f "$static/xterm.js" && -f "$static/addon-fit.js" && -f "$static/xterm.css" ]] && return 0
  run_step mkdir -p "$static" "$downloads"
  download "https://registry.npmjs.org/@xterm/xterm/-/xterm-${XTERM_VERSION}.tgz" \
    "$downloads/xterm-${XTERM_VERSION}.tgz" "$XTERM_SHA256"
  download "https://registry.npmjs.org/@xterm/addon-fit/-/addon-fit-${XTERM_FIT_VERSION}.tgz" \
    "$downloads/addon-fit-${XTERM_FIT_VERSION}.tgz" "$XTERM_FIT_SHA256"
  is_dry_run && return 0
  tmp="$(mktemp -d)"
  tar -xzf "$downloads/xterm-${XTERM_VERSION}.tgz" -C "$tmp" package/lib/xterm.js package/css/xterm.css
  mv "$tmp/package/lib/xterm.js" "$tmp/package/css/xterm.css" "$tmp/"
  tar -xzf "$downloads/addon-fit-${XTERM_FIT_VERSION}.tgz" -C "$tmp" package/lib/addon-fit.js
  install -m 644 "$tmp/xterm.js" "$tmp/xterm.css" "$tmp/package/lib/addon-fit.js" "$static/"
  rm -rf "$tmp"
}

# noVNC's browser client, for watching the Playwright browser from the Hub.
router_fetch_novnc() {
  local static="$1" archive="$THOTH_VAR/downloads/novnc-${NOVNC_VERSION}.tgz" tmp
  [[ -f "$static/novnc/core/rfb.js" ]] && return 0
  run_step mkdir -p "$static" "$THOTH_VAR/downloads"
  download "https://registry.npmjs.org/@novnc/novnc/-/novnc-${NOVNC_VERSION}.tgz" "$archive" "$NOVNC_SHA256"
  is_dry_run && return 0
  tmp="$(mktemp -d)"
  tar -xzf "$archive" -C "$tmp" package/core package/vendor
  rm -rf "$static/novnc"
  mv "$tmp/package" "$static/novnc"
  chmod -R a+rX "$static/novnc"
  rm -rf "$tmp"
}

# The Hub's privileged half: sign-in through PAM, service control, provider
# jobs. Root, but reachable only through a Unix socket in thoth-router's group.
router_install_hub_agent() {
  run_step install -m 644 "$THOTH_HOME/templates/pam-thoth-hub" /etc/pam.d/thoth-hub
  write_if_changed "$THOTH_ETC/env/hub-agent.env" "THOTH_ETC=$THOTH_ETC
THOTH_VAR=$THOTH_VAR
THOTH_HOME=$THOTH_HOME
THOTH_CLI=/usr/local/bin/thoth
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" 600 || true
  AGENT_BIN="$(current_link router)/venv/bin/uvicorn" install_unit thoth-hub-agent.service AGENT_BIN
  enable_and_restart thoth-hub-agent
}

# Creates one router key per client; clients never share a key. Keys added
# later with `thoth key add` (or the Hub) are kept.
ROUTER_BUILTIN_CLIENTS=(claude-code open-webui cloudcli admin)
router_ensure_keys() {
  local keys_file="$THOTH_ETC/router-keys" client key content="" line
  for client in "${ROUTER_BUILTIN_CLIENTS[@]}"; do
    key="$(secret_get_or_create "ROUTER_KEY_${client//-/_}")"
    content+="${client} thk-${key}"$'\n'
  done
  if [[ -f "$keys_file" ]]; then
    while read -r client key; do
      [[ -z "$client" || " ${ROUTER_BUILTIN_CLIENTS[*]} " == *" $client "* ]] && continue
      line="$client $key"
      content+="$line"$'\n'
    done < "$keys_file"
  fi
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
CLIPROXY_KEY=$(secret_get_or_create CLIPROXY_CLIENT_KEY)
THOTH_HUB_AGENT_SOCKET=/run/thoth-hub/agent.sock
THOTH_HUB_STATIC=$(current_link router)/static
THOTH_OLLAMA_CONTEXT=$(coordinator_context)
THOTH_OLLAMA_MAX_OUTPUT_TOKENS=$(coordinator_output_cap)" 600 || true

  # Router is updated by every release, so this also brings new unit drop-ins
  # to components whose version did not change (older updaters lack the call).
  install_unit_dropins

  # First render: routes.yaml, CLIProxyAPI config and hub data.
  run_step "$THOTH_ADMIN_BIN" render

  ROUTER_BIN="$(current_link router)/venv/bin/uvicorn" BIND_ADDR="$(service_bind router "$BIND_ADDR")" \
    install_unit thoth-router.service ROUTER_BIN BIND_ADDR
  enable_and_restart thoth-router
  router_install_hub_agent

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
  # The Hub's sign-in page only renders once the agent answers on its socket.
  wait_for_http "$ROUTER_URL/" 30
}
