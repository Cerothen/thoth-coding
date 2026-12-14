#!/usr/bin/env bash
# SearXNG: a private metasearch engine on 127.0.0.1:8888, so every client has
# web search without API keys:
#   - Claude Code (and, through the MCP bridge, Open WebUI) through the
#     "searxng" MCP server (mcp-searxng, added by components/claude-code.sh);
#   - Open WebUI's own web search (`thoth-admin mcp-sync` points it here);
#   - people, at https://<host>/searxng/ (components/caddy.sh).
# Playwright cannot stand in for it: Google and Bing answer automated
# browsers with captchas.
#
# settings.yml is written once and then belongs to the user (engines, safe
# search...); the address, port and secret key come from the unit's
# environment, which overrides the file.

SEARXNG_PORT=8888
SEARXNG_SETTINGS="$THOTH_ETC/searxng/settings.yml"
# Defaults thoth shipped before (sha256 of the file text): a settings.yml
# still exactly like one of them was never edited, so it gets the new one.
SEARXNG_OLD_DEFAULTS=(
  e7bd2232d5dd0255fee36f29e971d5087814391a56b6e27f6b75aa6fee82eee2 # 26.12.141526
)

comp_searxng_target() {
  # Resolve a branch name to a commit so the version dir is reproducible.
  if [[ "$SEARXNG_REF" =~ ^[0-9a-f]{40}$ ]]; then
    printf '%s' "${SEARXNG_REF:0:12}"
  elif is_dry_run; then
    printf '%s' "$SEARXNG_REF"
  else
    git ls-remote "$SEARXNG_REPO" "$SEARXNG_REF" | head -1 | cut -c1-12
  fi
}
comp_searxng_unit() { printf 'thoth-searxng'; }
comp_searxng_data() { printf '%s\n' "$THOTH_ETC/searxng"; }

comp_searxng_install() {
  local version="$1" dir
  dir="$(version_dir searxng "$version")"
  ensure_service_user thoth-searxng "$THOTH_VAR/searxng"
  if ! version_complete searxng "$version"; then
    # A clone interrupted half way is not a usable repo: start over.
    if [[ -d "$dir" && ! -d "$dir/.git" ]]; then
      run_step rm -rf "$dir"
    fi
    if [[ -d "$dir/.git" ]]; then
      run_step git -C "$dir" fetch --quiet origin
    else
      # Full history is large; blobs for the pinned commit are fetched on checkout.
      run_step git clone --quiet --filter=blob:none "$SEARXNG_REPO" "$dir"
    fi
    run_step git -C "$dir" checkout --quiet --force "$version"
    make_venv "$dir" "$SEARXNG_PYTHON"
    # The same requirement files upstream's container installs from.
    run_step uv pip install --python "$dir/venv/bin/python" \
      --requirements "$dir/requirements.txt" --requirements "$dir/requirements-server.txt"
    # SearXNG reads its version from git at every start, which fails for a
    # service user in a root-owned checkout; freeze it once here instead.
    run_step bash -c 'cd "$1" && venv/bin/python -m searx.version freeze' _ "$dir"
    mark_complete searxng "$version"
  fi
  flip_current searxng "$version"
}

searxng_default_settings() {
  cat <<'EOF'
# SearXNG settings, written once by thoth: edit freely, thoth keeps your changes.
# Address, port and secret key come from /etc/thoth/env/searxng.env.
# All options: https://docs.searxng.org/admin/settings/
use_default_settings: true

general:
  instance_name: "thoth search"
  # Wikipedia, Wikidata and OpenStreetMap need a contact URL for their APIs
  # (your site or a mailto: link); add one here and set their "inactive"
  # below to false.
  contact_url: false

search:
  safe_search: 0
  autocomplete: ""
  # json: the API Open WebUI and the MCP server use.
  formats:
    - html
    - json

server:
  # Only this machine (and Caddy) reaches it; no bot limiter needed.
  limiter: false
  image_proxy: false
  public_instance: false

engines:
  - {name: duckduckgo, disabled: false}
  - {name: brave, disabled: false}
  - {name: bing, disabled: false}
  - {name: google, disabled: false}
  - {name: qwant, disabled: false}
  # Startpage changed its page and the engine fails on every search (2026-12).
  - {name: startpage, disabled: true}
  - {name: mojeek, disabled: false, inactive: false}
  - {name: wikipedia, inactive: true}
  - {name: wikidata, inactive: true}
  - {name: openstreetmap, inactive: true}
  # Tor-only engines: they fail to load without a Tor proxy.
  - {name: ahmia, inactive: true}
  - {name: torch, inactive: true}

# Listing plugins replaces SearXNG's list. Left out: oa_doi_rewrite (on
# whenever a DOI resolver is set, and it fails on every result in this
# version) and tor_check.
plugins:
  searx.plugins.calculator.SXNGPlugin: {active: true}
  searx.plugins.infinite_scroll.SXNGPlugin: {active: false}
  searx.plugins.hash_plugin.SXNGPlugin: {active: true}
  searx.plugins.self_info.SXNGPlugin: {active: true}
  searx.plugins.unit_converter.SXNGPlugin: {active: true}
  searx.plugins.ahmia_filter.SXNGPlugin: {active: true}
  searx.plugins.hostnames.SXNGPlugin: {active: true}
  searx.plugins.time_zone.SXNGPlugin: {active: true}
  searx.plugins.tracker_url_remover.SXNGPlugin: {active: true}
EOF
}

# Bot detection reads this even with the limiter off; Caddy is the only proxy
# in front, so trust the X-Forwarded-For it sends.
searxng_limiter_settings() {
  cat <<'EOF'
# Written by thoth. SearXNG's bot detection: https://docs.searxng.org/admin/searx.limiter.html
[botdetection]
trusted_proxies = ['127.0.0.0/8', '::1']
EOF
}

# True when settings.yml is missing or still one of thoth's earlier defaults.
searxng_settings_untouched() {
  [[ -f "$SEARXNG_SETTINGS" ]] || return 0
  local sum old
  sum="$(printf '%s' "$(cat "$SEARXNG_SETTINGS")" | sha256sum | cut -d' ' -f1)"
  for old in "${SEARXNG_OLD_DEFAULTS[@]}"; do
    [[ "$sum" == "$old" ]] && return 0
  done
  return 1
}

comp_searxng_configure() {
  run_step mkdir -p "$THOTH_ETC/searxng" "$THOTH_VAR/searxng"
  if searxng_settings_untouched; then
    write_if_changed "$SEARXNG_SETTINGS" "$(searxng_default_settings)" 640 || true
  fi
  write_if_changed "$THOTH_ETC/searxng/limiter.toml" "$(searxng_limiter_settings)" 640 || true
  run_step chown -R root:thoth-searxng "$THOTH_ETC/searxng"
  run_step chmod 750 "$THOTH_ETC/searxng"
  run_step chown thoth-searxng:thoth-searxng "$THOTH_VAR/searxng"

  # Loopback unless `thoth expose searxng all`: it has no sign-in of its own.
  local bind
  bind="$(service_bind searxng 127.0.0.1)"
  write_if_changed "$THOTH_ETC/env/searxng.env" "SEARXNG_SETTINGS_PATH=$SEARXNG_SETTINGS
SEARXNG_SECRET=$(secret_get_or_create SEARXNG_SECRET)
SEARXNG_BIND_ADDRESS=$bind
SEARXNG_PORT=$SEARXNG_PORT
GRANIAN_INTERFACE=wsgi
GRANIAN_HOST=$bind
GRANIAN_PORT=$SEARXNG_PORT
GRANIAN_WEBSOCKETS=false
GRANIAN_BLOCKING_THREADS=4" 600 || true

  SEARXNG_DIR="$(current_link searxng)" install_unit thoth-searxng.service SEARXNG_DIR
  enable_and_restart thoth-searxng
  # Installed after Open WebUI (e.g. by an update): point its web search here
  # now. On a fresh install Open WebUI's own configure does it.
  if [[ -n "$(state_get open-webui version)" ]] && ! is_dry_run; then
    "$THOTH_ADMIN_BIN" mcp-sync || log_warn "[searxng] Open WebUI web search not set; retry: thoth mcp sync"
  fi
}

comp_searxng_verify() {
  wait_for_http "http://127.0.0.1:$SEARXNG_PORT/healthz" 60
}
