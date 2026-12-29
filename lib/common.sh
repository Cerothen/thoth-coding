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
_apt_recovered=0
_extra_repos_enabled=0

# A previous run interrupted mid-install can leave dpkg half-configured;
# repair that first so every re-run can resume.
apt_recover() {
  [[ "$_apt_recovered" -eq 1 ]] && return 0
  _apt_recovered=1
  run_step env DEBIAN_FRONTEND=noninteractive dpkg --configure -a
  run_step env DEBIAN_FRONTEND=noninteractive apt-get -f install -y
}

apt_update() {
  local attempt
  for attempt in 1 2 3; do
    if run_step apt-get update -y; then
      _apt_updated=1
      return 0
    fi
    log_warn "apt-get update failed (attempt $attempt/3); retrying"
    sleep $((attempt * 5))
  done
  die "apt-get update keeps failing" "check /etc/apt/sources.list* and DNS inside the LXC"
}

apt_has_candidate() {
  local candidate
  candidate="$(apt-cache policy "$1" 2>/dev/null | awk '/Candidate:/ {print $2}')"
  [[ -n "$candidate" && "$candidate" != "(none)" ]]
}

# Ubuntu LXC templates often ship without "universe"; Debian packages that
# are too old or missing often live in backports.
enable_extra_repos() {
  [[ "$_extra_repos_enabled" -eq 1 ]] && return 0
  _extra_repos_enabled=1
  # shellcheck disable=SC1091
  . /etc/os-release
  if [[ "$ID" == "ubuntu" ]]; then
    log_info "enabling the Ubuntu universe component"
    if ! dpkg -s software-properties-common >/dev/null 2>&1; then
      run_step env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends software-properties-common
    fi
    run_step add-apt-repository -y universe
  elif [[ "$ID" == "debian" && -n "${VERSION_CODENAME:-}" ]]; then
    log_info "enabling ${VERSION_CODENAME}-backports"
    write_if_changed "/etc/apt/sources.list.d/thoth-backports.list" \
      "deb http://deb.debian.org/debian ${VERSION_CODENAME}-backports main" 644 || true
  fi
  apt_update
}

# Installs packages; one that apt can't provide goes to fallback_pkg_<name>
# (dashes become underscores) if defined. Required packages die without one.
_install_pkgs() {
  local required="$1"
  shift
  local missing=() pkg failed=()
  for pkg in "$@"; do
    dpkg -s "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
  done
  [[ ${#missing[@]} -eq 0 ]] && return 0

  apt_recover
  [[ "$_apt_updated" -eq 0 ]] && apt_update
  local unavailable=()
  for pkg in "${missing[@]}"; do
    apt_has_candidate "$pkg" || unavailable+=("$pkg")
  done
  if [[ ${#unavailable[@]} -gt 0 ]] && ! is_dry_run; then
    enable_extra_repos
  fi

  log_info "installing apt packages: ${missing[*]}"
  if run_step env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${missing[@]}"; then
    return 0
  fi
  # The batch failed: install one by one so one bad package can't block the rest.
  for pkg in "${missing[@]}"; do
    dpkg -s "$pkg" >/dev/null 2>&1 && continue
    run_step env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "$pkg" || failed+=("$pkg")
  done
  for pkg in "${failed[@]}"; do
    local fallback="fallback_pkg_${pkg//-/_}"
    if declare -F "$fallback" >/dev/null && "$fallback"; then
      log_ok "installed $pkg another way"
    elif [[ "$required" == "1" ]]; then
      die "could not install required package $pkg" "run: apt-get install $pkg, read its error, then re-run thoth install"
    else
      log_warn "optional package $pkg is unavailable on this OS; skipped"
    fi
  done
}

ensure_apt_pkgs() { _install_pkgs 1 "$@"; }
ensure_optional_pkgs() { _install_pkgs 0 "$@"; }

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
  # From the user's home: tools such as npx fail with EACCES when the
  # working directory is one the user cannot enter (root's /root).
  (
    cd "$(user_home "$user")" 2>/dev/null || cd /
    run_step runuser -u "$user" -- "$@"
  )
}

# PATH for services that start Claude Code, MCP servers or VS Code as the dev
# user. Services never read ~/.bashrc, so without the per-language folders
# Serena finds no gopls, rust-analyzer or dotnet tools. They come last: thoth's
# own pinned node, npx and python must win over the mise shims.
dev_service_path() {
  local home
  home="$(user_home "$DEV_USER")"
  printf '%s' "$home/.local/bin:/usr/local/bin:/usr/bin:/bin" \
    ":$home/.cargo/bin:$home/go/bin:$home/.dotnet/tools" \
    ":$home/.config/composer/vendor/bin:$home/.luarocks/bin" \
    ":$home/.local/share/mise/shims"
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

# secret_get <name>: prints a stored secret, or nothing.
secret_get() {
  [[ -f "$THOTH_SECRETS_FILE" ]] || return 0
  grep -E "^$1=" "$THOTH_SECRETS_FILE" | head -1 | cut -d= -f2- || true
}

# secret_set <name> <value>: stores or replaces a secret.
secret_set() {
  local name="$1" value="$2" tmp
  is_dry_run && return 0
  mkdir -p "$(dirname "$THOTH_SECRETS_FILE")"
  tmp="$(mktemp "$THOTH_SECRETS_FILE.XXXXXX")"   # mktemp makes it mode 600
  if [[ -f "$THOTH_SECRETS_FILE" ]]; then
    grep -vE "^${name}=" "$THOTH_SECRETS_FILE" > "$tmp" || true
  fi
  printf '%s=%s\n' "$name" "$value" >> "$tmp"
  mv "$tmp" "$THOTH_SECRETS_FILE"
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

# The address a service listens on. `thoth expose <svc> all|local` stores an
# override in state; without one the component's default applies.
service_bind() {
  local component="$1" default="$2"
  case "$(state_get "$component" listen)" in
    all) printf '0.0.0.0' ;;
    local) printf '127.0.0.1' ;;
    *) printf '%s' "$default" ;;
  esac
}

# state_set <component> <field> <value>
# The coordinator's context window (tokens), as the Ollama fit check proved it.
coordinator_context() {
  local saved
  saved="$(state_get ollama context)"
  saved="${saved%%/*}"
  if [[ "$saved" =~ ^[0-9]+$ ]]; then
    printf '%s' "$saved"
  else
    printf '65536'
  fi
}

# Most output tokens one coordinator reply may use: a quarter of its context,
# at most 16384. The router enforces it, so a looping model stops early.
coordinator_output_cap() {
  local ctx cap
  ctx="$(coordinator_context)"
  cap=$((ctx / 4))
  (( cap > 16384 )) && cap=16384
  printf '%s' "$cap"
}

# The window Claude Code should assume for the coordinator: the context minus
# room for one reply. Ollama stops a reply where the context fills up, and
# Claude Code reports that as "response exceeded the output token maximum";
# compacting before this point keeps prompt plus reply inside the context.
coordinator_claude_window() {
  printf '%s' $(( $(coordinator_context) - $(coordinator_output_cap) ))
}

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

# The release's files at a path that survives updates (the app `current`
# link when installed), for units that run scripts from templates/.
stable_thoth_home() {
  if [[ -L "$(current_link app)" ]]; then
    current_link app
  else
    printf '%s' "$THOTH_HOME"
  fi
}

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

# Downloads to a .part file and renames it when complete, so an interrupted
# run never leaves a truncated file that looks finished.
download() {
  download_soft "$@" || die "download failed: $1" "check outbound HTTPS from the LXC, then re-run to resume"
}

# Like download, but returns 1 on failure so the caller can try another source.
download_soft() {
  local url="$1" dest="$2" sha256="${3:-}"
  if is_dry_run; then
    printf '[dry-run] download %s -> %s\n' "$url" "$dest" >&2
    return 0
  fi
  local cached=""
  if [[ -n "${THOTH_DOWNLOAD_CACHE:-}" ]]; then
    # Opt-in (CI uses it): keeps a copy of every download, keyed by URL.
    cached="$THOTH_DOWNLOAD_CACHE/$(printf '%s' "$url" | sha256sum | cut -c1-32)-$(basename "$url")"
  fi
  if [[ -n "$cached" && -f "$cached" ]]; then
    cp -f "$cached" "$dest.part"
  else
    curl -fsSL --retry 5 --retry-delay 3 --retry-all-errors -o "$dest.part" "$url" || { rm -f "$dest.part"; return 1; }
  fi
  if [[ -n "$sha256" ]]; then
    echo "$sha256  $dest.part" | sha256sum -c --quiet - || { rm -f "$dest.part" "$cached"; die "checksum mismatch for $url"; }
  fi
  if [[ -n "$cached" && ! -f "$cached" ]]; then
    mkdir -p "$THOTH_DOWNLOAD_CACHE" && cp -f "$dest.part" "$cached" || true
  fi
  mv -f "$dest.part" "$dest"
}

# A version dir counts as installed only once this marker exists, so a run
# that stopped half way through an install redoes it cleanly.
version_complete() { [[ -f "$(version_dir "$1" "$2")/.thoth-complete" ]]; }
mark_complete() { run_step touch "$(version_dir "$1" "$2")/.thoth-complete"; }

# Downloads and unpacks a release archive into its version dir, atomically.
# Extra arguments go to tar (e.g. --strip-components=1).
install_archive() {
  install_archive_soft "$@" || die "download failed: $3" "check outbound HTTPS from the LXC, then re-run to resume"
}

# Returns 1 instead of dying when the download fails.
install_archive_soft() {
  local svc="$1" version="$2" url="$3"
  shift 3
  local dir archive staging
  dir="$(version_dir "$svc" "$version")"
  if version_complete "$svc" "$version"; then
    log_info "[$svc] $version already unpacked; reusing it"
    return 0
  fi
  archive="$THOTH_VAR/downloads/$(basename "$url")"
  staging="$dir.partial"
  run_step mkdir -p "$THOTH_VAR/downloads"
  if [[ ! -f "$archive" ]]; then
    download_soft "$url" "$archive" || return 1
  fi
  run_step rm -rf "$staging" "$dir"
  run_step mkdir -p "$staging"
  run_step tar -xf "$archive" -C "$staging" "$@"
  run_step mv -T "$staging" "$dir"
  mark_complete "$svc" "$version"
  run_step rm -f "$archive"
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

# Installs the static drop-ins in templates/systemd/<unit>.d/ for every unit
# that is installed. Run on install and on every update, so drop-in changes
# reach components whose version did not change.
install_unit_dropins() {
  local dir unit changed=0
  for dir in "$THOTH_HOME"/templates/systemd/*.d; do
    [[ -d "$dir" ]] || continue
    unit="$(basename "$dir" .d)"
    [[ -f "$THOTH_SYSTEMD_DIR/$unit" ]] || continue
    run_step mkdir -p "$THOTH_SYSTEMD_DIR/$unit.d"
    local file
    for file in "$dir"/*.conf; do
      if ! cmp -s "$file" "$THOTH_SYSTEMD_DIR/$unit.d/$(basename "$file")"; then
        run_step install -m 644 "$file" "$THOTH_SYSTEMD_DIR/$unit.d/"
        changed=1
      fi
    done
  done
  if [[ $changed -eq 1 ]]; then
    run_step systemctl daemon-reload
  fi
}

enable_and_restart() {
  run_step systemctl enable "$1" >/dev/null 2>&1 || true
  run_step systemctl restart "$1"
}

# Polls a URL until it answers or the timeout (seconds) passes.
wait_for_http() {
  local url="$1" timeout="${2:-60}" waited=0
  is_dry_run && return 0
  # -k: local health checks only; code-server's certificate is self-signed.
  until curl -fsk -o /dev/null --max-time 3 "$url"; do
    if [[ $waited -ge $timeout ]]; then
      return 1
    fi
    sleep 2
    waited=$((waited + 2))
  done
  return 0
}

# Like wait_for_http, but any HTTP answer counts (a 401 from a keyed service
# still proves it is up).
wait_for_http_any() {
  local url="$1" timeout="${2:-60}" waited=0 code
  is_dry_run && return 0
  while true; do
    code="$(curl -sk -o /dev/null -w '%{http_code}' --max-time 3 "$url" || true)"
    [[ -n "$code" && "$code" != "000" ]] && return 0
    [[ $waited -ge $timeout ]] && return 1
    sleep 2
    waited=$((waited + 2))
  done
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

# ---------- self-signed certificates (Caddy, optionally code-server) ----------

# The names and addresses browsers may use for this LXC; a certificate must
# list the one in the address bar or the browser rejects it even once trusted.
host_cert_names() {
  local names=("DNS:localhost" "IP:127.0.0.1") host fqdn ip
  host="$(hostname 2>/dev/null)"
  [[ -n "$host" ]] && names+=("DNS:$host")
  fqdn="$(hostname -f 2>/dev/null)"
  [[ -n "$fqdn" && "$fqdn" != "$host" ]] && names+=("DNS:$fqdn")
  for ip in $(hostname -I 2>/dev/null); do
    [[ "$ip" == *:* ]] && continue  # IPv4 only; IPv6 needs brackets in URLs anyway
    names+=("IP:$ip")
  done
  local IFS=,
  printf '%s' "${names[*]}"
}

# ensure_self_signed_cert <dir> <group> <common name>: <dir>/tls.crt and
# tls.key for this machine (10 years), readable by <group>. Made again only
# when the names or addresses change, so a device that trusts it keeps doing so.
ensure_self_signed_cert() {
  local dir="$1" group="$2" cn="$3" names
  names="$(host_cert_names)"
  is_dry_run && { log_info "[dry-run] self-signed certificate in $dir for $names"; return 0; }
  command -v openssl >/dev/null || ensure_apt_pkgs openssl
  mkdir -p "$dir"
  if [[ -f "$dir/tls.crt" && -f "$dir/tls.key" && "$(cat "$dir/names" 2>/dev/null)" == "$names" ]]; then
    return 0
  fi
  log_info "creating a self-signed certificate for $names"
  # CA:TRUE lets the same file be imported as a trusted root on phones and
  # desktops; serverAuth keeps browsers happy with it as a server certificate.
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -sha256 \
    -subj "/CN=$cn" \
    -addext "subjectAltName=$names" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign" \
    -addext "extendedKeyUsage=serverAuth" \
    -keyout "$dir/tls.key" -out "$dir/tls.crt" >/dev/null 2>&1 \
    || die "could not create a certificate in $dir" "is openssl installed? apt-get install openssl"
  printf '%s' "$names" > "$dir/names"
  chown root:"$group" "$dir/tls.key" "$dir/tls.crt"
  chmod 640 "$dir/tls.key"
  chmod 644 "$dir/tls.crt"
}
