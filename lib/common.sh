#!/usr/bin/env bash
# Shared helpers for the thoth installer and CLI.
# Sourced by bin/thoth; safe to source more than once.

if [[ -n "${_THOTH_COMMON_LOADED:-}" ]]; then
  return 0
fi
_THOTH_COMMON_LOADED=1

# Paths can be overridden so tests run without root.
THOTH_PREFIX="${THOTH_PREFIX:-/opt/thoth}"
THOTH_ETC="${THOTH_ETC:-/etc/thoth}"
THOTH_VAR="${THOTH_VAR:-/var/lib/thoth}"
THOTH_LOG_DIR="${THOTH_LOG_DIR:-/var/log/thoth}"
THOTH_SYSTEMD_DIR="${THOTH_SYSTEMD_DIR:-/etc/systemd/system}"
THOTH_STATE_FILE="${THOTH_STATE_FILE:-$THOTH_ETC/state.json}"
THOTH_SECRETS_FILE="${THOTH_SECRETS_FILE:-$THOTH_ETC/secrets.env}"

THOTH_DRY_RUN="${THOTH_DRY_RUN:-0}"
THOTH_UNATTENDED="${THOTH_UNATTENDED:-0}"

# ---------- logging ----------

_color() { [[ -t 2 ]] && printf '\033[%sm' "$1" || true; }
log_info() { printf '%s[thoth]%s %s\n' "$(_color '1;34')" "$(_color 0)" "$*" >&2; }
log_ok()   { printf '%s[ ok  ]%s %s\n' "$(_color '1;32')" "$(_color 0)" "$*" >&2; }
log_warn() { printf '%s[warn ]%s %s\n' "$(_color '1;33')" "$(_color 0)" "$*" >&2; }
log_err()  { printf '%s[error]%s %s\n' "$(_color '1;31')" "$(_color 0)" "$*" >&2; }

die() {
  log_err "$1"
  if [[ -n "${2:-}" ]]; then
    log_err "fix: $2"
  fi
  exit 1
}

# Runs a command, or only prints it in dry-run mode.
run_step() {
  if [[ "$THOTH_DRY_RUN" == "1" ]]; then
    printf '[dry-run] %s\n' "$*" >&2
    return 0
  fi
  "$@"
}

is_dry_run() { [[ "$THOTH_DRY_RUN" == "1" ]]; }

require_root() {
  if [[ "$(id -u)" -ne 0 ]] && ! is_dry_run; then
    die "this command must run as root inside the LXC" "re-run with sudo"
  fi
}

# ---------- packages and users ----------

_apt_updated=0
ensure_apt_pkgs() {
  local missing=() pkg
  for pkg in "$@"; do
    dpkg -s "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
  done
  [[ ${#missing[@]} -eq 0 ]] && return 0
  if [[ "$_apt_updated" -eq 0 ]]; then
    run_step apt-get update -y
    _apt_updated=1
  fi
  log_info "installing apt packages: ${missing[*]}"
  run_step env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${missing[@]}"
}

# One locked-down system user per service.
ensure_service_user() {
  local user="$1" home="$2"
  if id "$user" >/dev/null 2>&1; then
    return 0
  fi
  run_step useradd --system --home-dir "$home" --create-home --shell /usr/sbin/nologin "$user"
}

# Runs a command as another user with a clean login-like environment.
run_as() {
  local user="$1"
  shift
  run_step runuser -u "$user" -- "$@"
}

# Falls back to /home/<user> so dry runs work before the user exists.
user_home() {
  local entry
  entry="$(getent passwd "$1" || true)"
  if [[ -n "$entry" ]]; then
    cut -d: -f6 <<< "$entry"
  else
    printf '/home/%s' "$1"
  fi
}

# ---------- secrets ----------

# Returns a secret, generating and storing it on first use.
# Secrets live only in $THOTH_SECRETS_FILE (mode 600) and are never logged.
secret_get_or_create() {
  local name="$1" value=""
  if [[ -f "$THOTH_SECRETS_FILE" ]]; then
    value="$(grep -E "^${name}=" "$THOTH_SECRETS_FILE" | head -1 | cut -d= -f2- || true)"
  fi
  if [[ -z "$value" ]]; then
    value="$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
    if ! is_dry_run; then
      mkdir -p "$(dirname "$THOTH_SECRETS_FILE")"
      ( umask 077; printf '%s=%s\n' "$name" "$value" >> "$THOTH_SECRETS_FILE" )
    fi
  fi
  printf '%s' "$value"
}

# ---------- state file ----------

state_init() {
  is_dry_run && return 0
  mkdir -p "$(dirname "$THOTH_STATE_FILE")"
  [[ -f "$THOTH_STATE_FILE" ]] || printf '{"components":{}}\n' > "$THOTH_STATE_FILE"
}

# state_get <component> <field>  -> prints value or empty
state_get() {
  [[ -f "$THOTH_STATE_FILE" ]] || return 0
  jq -r --arg c "$1" --arg f "$2" '.components[$c][$f] // empty' "$THOTH_STATE_FILE"
}

# state_set <component> <field> <value>
state_set() {
  is_dry_run && return 0
  state_init
  local tmp
  tmp="$(mktemp)"
  jq --arg c "$1" --arg f "$2" --arg v "$3" \
    '.components[$c][$f] = $v | .updated_at = (now | todate)' \
    "$THOTH_STATE_FILE" > "$tmp"
  mv "$tmp" "$THOTH_STATE_FILE"
  chmod 644 "$THOTH_STATE_FILE"
}

# ---------- versioned installs ----------
# Every service lives in $THOTH_PREFIX/<svc>/<version> with a `current`
# symlink, so rollback is one symlink flip and a restart.

version_dir() { printf '%s/%s/%s' "$THOTH_PREFIX" "$1" "$2"; }
current_link() { printf '%s/%s/current' "$THOTH_PREFIX" "$1"; }

current_version() {
  local link
  link="$(current_link "$1")"
  [[ -L "$link" ]] && basename "$(readlink "$link")"
}

# Points `current` at a version and remembers the one it replaced.
flip_current() {
  local svc="$1" version="$2" previous
  previous="$(current_version "$svc" || true)"
  run_step ln -sfn "$(version_dir "$svc" "$version")" "$(current_link "$svc").new"
  run_step mv -T "$(current_link "$svc").new" "$(current_link "$svc")"
  if [[ -n "$previous" && "$previous" != "$version" ]]; then
    state_set "$svc" previous_version "$previous"
  fi
  state_set "$svc" version "$version"
}

# Downloads a file and, when a SHA-256 is given, verifies it.
download() {
  local url="$1" dest="$2" sha256="${3:-}"
  run_step curl -fsSL --retry 3 --retry-delay 2 -o "$dest" "$url"
  if [[ -n "$sha256" ]] && ! is_dry_run; then
    echo "$sha256  $dest" | sha256sum -c --quiet - || die "checksum mismatch for $url"
  fi
}

# ---------- templates and services ----------

# Renders a template by replacing {{NAME}} with the value of $NAME.
# Only variables named on the command line are substituted, so stray
# braces in configs stay untouched.
render_template() {
  local src="$1" dest="$2"
  shift 2
  local content var
  content="$(cat "$src")"
  for var in "$@"; do
    content="${content//\{\{$var\}\}/${!var}}"
  done
  if is_dry_run; then
    printf '[dry-run] render %s -> %s\n' "$src" "$dest" >&2
    return 0
  fi
  mkdir -p "$(dirname "$dest")"
  printf '%s\n' "$content" > "$dest"
}

# Writes a file only when its content changed; returns 0 if it changed.
write_if_changed() {
  local dest="$1" content="$2" mode="${3:-644}"
  if [[ -f "$dest" ]] && [[ "$(cat "$dest")" == "$content" ]]; then
    return 1
  fi
  if is_dry_run; then
    printf '[dry-run] write %s\n' "$dest" >&2
    return 0
  fi
  mkdir -p "$(dirname "$dest")"
  [[ -f "$dest" ]] && cp -a "$dest" "$dest.bak.$(date +%Y%m%d%H%M%S)"
  ( umask 077; printf '%s\n' "$content" > "$dest" )
  chmod "$mode" "$dest"
  return 0
}

install_unit() {
  local name="$1"
  shift
  render_template "$THOTH_HOME/templates/systemd/$name" "$THOTH_SYSTEMD_DIR/$name" "$@"
  run_step systemctl daemon-reload
}

enable_and_restart() {
  run_step systemctl enable "$1" >/dev/null 2>&1 || true
  run_step systemctl restart "$1"
}

# Polls a URL until it answers or the timeout (seconds) passes.
wait_for_http() {
  local url="$1" timeout="${2:-60}" waited=0
  is_dry_run && return 0
  until curl -fs -o /dev/null --max-time 3 "$url"; do
    if [[ $waited -ge $timeout ]]; then
      return 1
    fi
    sleep 2
    waited=$((waited + 2))
  done
  return 0
}

port_in_use() {
  ss -ltnH "sport = :$1" 2>/dev/null | grep -q .
}

# ---------- versions.lock ----------

load_versions() {
  local file="${1:-$THOTH_HOME/versions.lock}" key value
  [[ -f "$file" ]] || die "versions.lock not found at $file"
  while IFS='=' read -r key value; do
    [[ -z "$key" || "$key" == \#* ]] && continue
    printf -v "$key" '%s' "$value"
    export "${key?}"
  done < "$file"

  # CI and experiments: THOTH_VERSIONS_OVERRIDE="KEY=value,KEY2=value2".
  local pair
  if [[ -n "${THOTH_VERSIONS_OVERRIDE:-}" ]]; then
    IFS=',' read -r -a pairs <<< "$THOTH_VERSIONS_OVERRIDE"
    for pair in "${pairs[@]}"; do
      printf -v "${pair%%=*}" '%s' "${pair#*=}"
      export "${pair%%=*}"
    done
  fi
}
