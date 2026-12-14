#!/usr/bin/env bash
# Component registry and the check -> install -> configure -> verify driver.
#
# Each components/<name>.sh defines, with dashes in <name> turned into
# underscores:
#   comp_<name>_target    prints the version versions.lock asks for
#   comp_<name>_install   installs that version beside any running one (arg: version)
#   comp_<name>_configure renders configs; idempotent, safe on every run
#   comp_<name>_verify    returns 0 when the component is healthy
# and optionally:
#   comp_<name>_unit      prints its systemd unit
#   comp_<name>_data      prints paths to back up before an update

# Install order matters: the router venv provides thoth-admin, which renders
# the CLIProxyAPI and Gemini-FastAPI configs.
# caddy comes last: its routes follow the components installed before it.
COMPONENT_ORDER=(base uv node ollama router cliproxyapi gemini-fastapi searxng code-server browser-view claude-code mcpo open-webui cloudcli toolchains caddy)
PROFILE_MINIMAL=(base uv node ollama router cliproxyapi searxng code-server claude-code caddy)
# Components a release added: `thoth update` installs them on hosts that
# predate them instead of waiting for `thoth install --components <name>`.
# shellcheck disable=SC2034  # read by lib/update.sh
ADDED_BY_UPDATE=(caddy mcpo searxng)
PROFILE_FULL=("${COMPONENT_ORDER[@]}")

# Listening ports and the unit allowed to hold each (checked in pre-flight).
# shellcheck disable=SC2034  # read by lib/preflight.sh
THOTH_PORTS=(
  "11434:thoth-ollama"
  "4000:thoth-router"
  "8317:thoth-cliproxyapi"
  "8000:thoth-gemini-fastapi"
  "8888:thoth-searxng"
  "8080:thoth-code-server"
  "3000:thoth-open-webui"
  "3001:thoth-cloudcli"
  "8811:thoth-mcpo"
  "5900:thoth-x11vnc"
  "80:thoth-caddy"
  "443:thoth-caddy"
  "3443:thoth-caddy"
)

# Load this release's helper libraries. `thoth update` runs the old release's
# CLI, which sources only the new components.sh before calling the new
# component scripts; without this they would call helpers the old release
# lacks (e.g. service_bind). Re-sourcing is safe: defaults use ${VAR:-...}.
load_helper_libs() {
  local lib
  unset _THOTH_COMMON_LOADED
  for lib in common python preflight; do
    # shellcheck disable=SC1090
    source "$THOTH_HOME/lib/$lib.sh"
  done
}

load_components() {
  local file
  load_helper_libs
  for file in "$THOTH_HOME"/components/*.sh; do
    # shellcheck disable=SC1090
    source "$file"
  done
}

fn_name() { printf 'comp_%s_%s' "${1//-/_}" "$2"; }

has_fn() { declare -F "$(fn_name "$1" "$2")" >/dev/null; }

call_fn() {
  local name="$1" fn="$2"
  shift 2
  "$(fn_name "$name" "$fn")" "$@"
}

# Resolves --profile, --components and --skip into an ordered list.
resolve_components() {
  local profile="$1" only="$2" skip="$3" name
  local -a wanted=()
  if [[ -n "$only" ]]; then
    IFS=',' read -r -a wanted <<< "$only"
  elif [[ "$profile" == "minimal" ]]; then
    wanted=("${PROFILE_MINIMAL[@]}")
  else
    wanted=("${PROFILE_FULL[@]}")
  fi
  for name in "${COMPONENT_ORDER[@]}"; do
    [[ " ${wanted[*]} " == *" $name "* ]] || continue
    [[ ",$skip," == *",$name,"* ]] && continue
    printf '%s\n' "$name"
  done
}

# Brings one component to its target version and config.
component_apply() {
  local name="$1" force="${2:-0}" target current
  target="$(call_fn "$name" target)"
  current="$(state_get "$name" version)"

  log_info "[$name] target ${target:-n/a}, installed ${current:-none}"
  if [[ "$force" == "1" || "$current" != "$target" ]]; then
    call_fn "$name" install "$target"
    state_set "$name" version "$target"
  fi

  call_fn "$name" configure

  if is_dry_run; then
    return 0
  fi
  if call_fn "$name" verify; then
    state_set "$name" verified_at "$(date -u +%FT%TZ)"
    log_ok "[$name] healthy"
  else
    die "[$name] failed its health check" "see: journalctl -u thoth-$name -n 100"
  fi
}

install_components() {
  local force="$1"
  shift
  local name
  for name in "$@"; do
    has_fn "$name" target || die "unknown component: $name"
    component_apply "$name" "$force"
  done
  # Caddy routes only to installed components; refresh it when others changed.
  if [[ " $* " != *" caddy "* ]] && declare -F caddy_refresh >/dev/null; then
    caddy_refresh
  fi
}
