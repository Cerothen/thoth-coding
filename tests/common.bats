#!/usr/bin/env bats
# Unit tests for lib/common.sh and lib/components.sh.

load helpers

setup() {
  setup_thoth_env
  source "$THOTH_HOME/lib/common.sh"
  source "$THOTH_HOME/lib/components.sh"
}

teardown() { teardown_thoth_env; }

@test "secrets are generated once, stored mode 600, and stable" {
  first="$(secret_get_or_create TEST_KEY)"
  second="$(secret_get_or_create TEST_KEY)"
  [ "$first" = "$second" ]
  [ "${#first}" -eq 64 ]
  [ "$(stat -c %a "$THOTH_SECRETS_FILE")" = "600" ]
}

@test "state_set and state_get round-trip" {
  state_set ollama version 0.40.21
  state_set ollama context "65536/q8_0"
  [ "$(state_get ollama version)" = "0.40.21" ]
  [ "$(state_get ollama context)" = "65536/q8_0" ]
  [ -z "$(state_get missing version)" ]
}

@test "service_bind follows thoth expose overrides, else the default" {
  [ "$(service_bind ollama 127.0.0.1)" = "127.0.0.1" ]
  state_set ollama listen all
  [ "$(service_bind ollama 127.0.0.1)" = "0.0.0.0" ]
  state_set router listen local
  [ "$(service_bind router 0.0.0.0)" = "127.0.0.1" ]
  state_set router listen ""
  [ "$(service_bind router 10.0.0.5)" = "10.0.0.5" ]
}

@test "flip_current points at the new version and remembers the old one" {
  mkdir -p "$THOTH_PREFIX/svc/1.0" "$THOTH_PREFIX/svc/2.0"
  flip_current svc 1.0
  flip_current svc 2.0
  [ "$(current_version svc)" = "2.0" ]
  [ "$(state_get svc previous_version)" = "1.0" ]
}

@test "render_template replaces only the named placeholders" {
  printf 'a={{ONE}} b={{TWO}} c={{UNSET}} d=${keep}\n' > "$TEST_ROOT/t"
  ONE=1 TWO=2 render_template "$TEST_ROOT/t" "$TEST_ROOT/out" ONE TWO
  [ "$(cat "$TEST_ROOT/out")" = 'a=1 b=2 c={{UNSET}} d=${keep}' ]
}

@test "write_if_changed reports changes and keeps a backup" {
  write_if_changed "$TEST_ROOT/f" "one"
  run write_if_changed "$TEST_ROOT/f" "one"
  [ "$status" -eq 1 ]
  write_if_changed "$TEST_ROOT/f" "two"
  [ "$(cat "$TEST_ROOT/f")" = "two" ]
  ls "$TEST_ROOT"/f.bak.* >/dev/null
}

@test "load_versions exports every pin" {
  load_versions "$THOTH_HOME/versions.lock"
  [ -n "$OLLAMA_VERSION" ]
  [ -n "$CLIPROXYAPI_VERSION" ]
  [ "$OLLAMA_COORDINATOR_BASE" = "qwen3.5:9b" ]
}

@test "dry run prints commands instead of running them" {
  THOTH_DRY_RUN=1
  run run_step touch "$TEST_ROOT/should-not-exist"
  [ "$status" -eq 0 ]
  [ ! -e "$TEST_ROOT/should-not-exist" ]
}

@test "profiles resolve in install order and honour --skip" {
  run resolve_components minimal "" ""
  [ "${lines[0]}" = "base" ]
  [[ "$output" != *"open-webui"* ]]
  run resolve_components full "" "toolchains,cloudcli"
  [[ "$output" == *"open-webui"* ]]
  [[ "$output" != *"toolchains"* ]]
  run resolve_components full "router,base" ""
  [ "${lines[0]}" = "base" ]
  [ "${lines[1]}" = "router" ]
}

@test "every component defines the four required functions" {
  export THOTH_VERSION=test
  load_components
  for name in "${COMPONENT_ORDER[@]}"; do
    for fn in target install configure verify; do
      has_fn "$name" "$fn" || { echo "missing comp_${name//-/_}_$fn"; return 1; }
    done
  done
}

@test "wait_for_http returns success once the URL answers after a delay" {
  port=$((20000 + RANDOM % 20000))
  ( sleep 3; exec python3 -m http.server "$port" --bind 127.0.0.1 --directory "$TEST_ROOT" ) >/dev/null 2>&1 &
  server_pid=$!
  run wait_for_http "http://127.0.0.1:$port/" 20
  kill "$server_pid" 2>/dev/null || true
  pkill -f "http.server $port" 2>/dev/null || true
  [ "$status" -eq 0 ]
}

@test "wait_for_http gives up after the timeout" {
  run wait_for_http "http://127.0.0.1:1/" 2
  [ "$status" -eq 1 ]
}

@test "python_for_project honours a newer declared minimum" {
  source "$THOTH_HOME/lib/python.sh"
  mkdir -p "$TEST_ROOT/proj"
  printf '[project]\nrequires-python = ">=3.13"\n' > "$TEST_ROOT/proj/pyproject.toml"
  [ "$(python_for_project "$TEST_ROOT/proj" 3.12)" = "3.13" ]
  [ "$(python_for_project "$TEST_ROOT/proj" 3.14)" = "3.14" ]
  printf '[project]\nname = "x"\n' > "$TEST_ROOT/proj/pyproject.toml"
  [ "$(python_for_project "$TEST_ROOT/proj" 3.12)" = "3.12" ]
}

@test "install_archive is atomic and resumes after an interrupted run" {
  mkdir -p "$TEST_ROOT/src/pkg-1.0/bin"
  echo hi > "$TEST_ROOT/src/pkg-1.0/bin/tool"
  tar -czf "$TEST_ROOT/pkg.tar.gz" -C "$TEST_ROOT/src" pkg-1.0
  # Leftovers from a run that died mid-extract.
  mkdir -p "$THOTH_PREFIX/pkg/1.0.partial" "$THOTH_PREFIX/pkg/1.0"
  install_archive pkg 1.0 "file://$TEST_ROOT/pkg.tar.gz" --strip-components=1
  [ -f "$THOTH_PREFIX/pkg/1.0/bin/tool" ]
  [ -f "$THOTH_PREFIX/pkg/1.0/.thoth-complete" ]
  [ ! -e "$THOTH_PREFIX/pkg/1.0.partial" ]
  # A second run reuses it without downloading.
  rm "$TEST_ROOT/pkg.tar.gz"
  run install_archive pkg 1.0 "file://$TEST_ROOT/pkg.tar.gz"
  [ "$status" -eq 0 ]
  [[ "$output" == *"reusing"* ]]
}

@test "a failed download leaves no partial file behind" {
  run download_soft "file://$TEST_ROOT/missing" "$TEST_ROOT/out"
  [ "$status" -ne 0 ]
  [ ! -e "$TEST_ROOT/out" ]
  [ ! -e "$TEST_ROOT/out.part" ]
}

@test "load_components brings in this release's helpers even after an older common.sh" {
  # An older release's CLI has already sourced its own common.sh (guard set)
  # without newer helpers; the update then sources the new components.sh.
  unset -f service_bind
  _THOTH_COMMON_LOADED=1
  load_components
  declare -F service_bind
  [ "$(service_bind ollama 127.0.0.1)" = "127.0.0.1" ]
}

@test "downloads are served from THOTH_DOWNLOAD_CACHE when set" {
  export THOTH_DOWNLOAD_CACHE="$BATS_TEST_TMPDIR/dl-cache"
  url="https://example.invalid/tool-1.0.tar.gz"
  mkdir -p "$THOTH_DOWNLOAD_CACHE"
  echo cached > "$THOTH_DOWNLOAD_CACHE/$(printf '%s' "$url" | sha256sum | cut -c1-32)-tool-1.0.tar.gz"
  # The host does not resolve, so only the cache can satisfy this.
  download_soft "$url" "$BATS_TEST_TMPDIR/out"
  [ "$(cat "$BATS_TEST_TMPDIR/out")" = "cached" ]
}

@test "unit drop-ins are installed only for units that exist" {
  mkdir -p "$THOTH_SYSTEMD_DIR"
  touch "$THOTH_SYSTEMD_DIR/thoth-gemini-fastapi.service"
  systemctl() { :; }
  install_unit_dropins
  grep -q StartLimitBurst "$THOTH_SYSTEMD_DIR/thoth-gemini-fastapi.service.d/10-start-limit.conf"
  rm -rf "$THOTH_SYSTEMD_DIR/thoth-gemini-fastapi.service" "$THOTH_SYSTEMD_DIR/thoth-gemini-fastapi.service.d"
  install_unit_dropins
  [ ! -d "$THOTH_SYSTEMD_DIR/thoth-gemini-fastapi.service.d" ]
}

@test "sub-agent sync keeps edited and removed agents, updates untouched ones" {
  load_components
  dir="$BATS_TEST_TMPDIR/agents"
  claude_sync_agents "$dir"
  [ -f "$dir/lookup.md" ] && [ -f "$dir/triage.md" ]
  echo "edited" >> "$dir/lookup.md"
  rm "$dir/triage.md"; echo triage > "$dir/.thoth-removed"
  echo "stale" > "$dir/reviewer.md"; cp "$dir/reviewer.md" "$dir/.thoth-shipped/reviewer.md"
  claude_sync_agents "$dir"
  tail -1 "$dir/lookup.md" | grep -q edited
  [ ! -f "$dir/triage.md" ]
  cmp -s "$dir/reviewer.md" "$THOTH_HOME/templates/claude/agents/reviewer.md"
}

@test "caddy routes follow the installed components" {
  source "$THOTH_HOME/components/caddy.sh"
  installed="router code-server cliproxyapi"
  state_get() { [[ "$2" == version && " $installed " == *" $1 "* ]] && echo 1; return 0; }
  run caddy_render_config
  [ "$status" -eq 0 ]
  [[ "$output" == *"handle_path /hub/*"* ]]
  [[ "$output" == *"handle /code/*"*"uri /gate"*"strip_prefix /code"* ]]   # the Hub is asked first
  [[ "$output" != *"code-server-session"* ]]                                # no saved session yet
  [[ "$output" == *"path /v8/management/*"* ]]
  [[ "$output" == *"handle /proxyadmin*"*"uri /gate"*"rewrite * /handoff/cliproxyapi"* ]]
  [[ "$output" != *"header_up Authorization"* ]]                            # no management key stored yet
  [[ "$output" == *"redir * /hub/ 302"* ]]        # no Open WebUI: the root goes to the Hub
  [[ "$output" != *":3443"* ]]                     # no CloudCLI, no CloudCLI port
  [[ "$output" != *"/searxng"* ]]
  # The panel's placeholder is swapped for the real key only behind the Hub check.
  secret_get() { [[ "$1" == CLIPROXY_MANAGEMENT_KEY ]] && echo real-key; return 0; }
  run caddy_render_config
  [[ "$output" == *"handle @panel_v8"*"uri /gate"*'header_up Authorization "Bearer real-key"'*"handle @keyed_v8"* ]]
  grep -q "PANEL_PLACEHOLDER_KEY = \"$CADDY_PANEL_PLACEHOLDER\"" "$THOTH_HOME/router/thoth_router/handoff.py"
  installed="router open-webui cloudcli searxng"
  run caddy_render_config
  [[ "$output" == *"reverse_proxy 127.0.0.1:3000"* ]]
  [[ "$output" == *"uri /gate"*"header_up X-Script-Name /searxng"* ]]
  [[ "$output" == *"https://:3443"*"uri /gate?app=cloudcli"*"rewrite * /handoff/cloudcli"* ]]
  [[ "$output" != *"/code/"* ]]
}

@test "secrets are replaced in place and stay private" {
  THOTH_SECRETS_FILE="$BATS_TEST_TMPDIR/secrets.env"
  secret_set A one
  secret_set B 'x=%24y'
  secret_set A two
  [ "$(secret_get A)" = two ]
  [ "$(secret_get B)" = 'x=%24y' ]
  [ -z "$(secret_get MISSING)" ]
  [ "$(wc -l < "$THOTH_SECRETS_FILE")" -eq 2 ]
  [ "$(stat -c %a "$THOTH_SECRETS_FILE")" = 600 ]
}

@test "services get the language tool folders, after thoth's own binaries" {
  DEV_USER=coder run dev_service_path
  [ "$status" -eq 0 ]
  [[ "$output" == *"/usr/local/bin:"*"/.dotnet/tools"* ]]
  [[ "$output" == *"/usr/local/bin:"*"/mise/shims" ]]
}

@test "versions.lock pins the .NET and PowerShell lines" {
  source "$THOTH_HOME/components/toolchains.sh"
  load_versions
  [ -n "$DOTNET_CHANNEL" ]
  [ -n "$POWERSHELL_VERSION" ]
}
