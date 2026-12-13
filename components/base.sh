#!/usr/bin/env bash
# System packages, directories, the dev user and the thoth group.

comp_base_target() { printf '%s' "$THOTH_VERSION"; }

comp_base_install() {
  apt_recover
  apt_update
  if [[ "${THOTH_UPGRADE_SYSTEM:-1}" == "1" ]]; then
    log_info "upgrading system packages (skip with --no-system-upgrade)"
    run_step env DEBIAN_FRONTEND=noninteractive apt-get -y -o Dpkg::Options::=--force-confdef \
      -o Dpkg::Options::=--force-confold upgrade
  fi
  ensure_apt_pkgs ca-certificates curl jq git tar xz-utils zstd unzip sqlite3 \
    tmux iproute2 build-essential python3 gnupg lsof procps openssl
  run_step mkdir -p "$THOTH_PREFIX" "$THOTH_ETC/env" "$THOTH_ETC/credentials" "$THOTH_VAR" "$THOTH_LOG_DIR"
  run_step chmod 700 "$THOTH_ETC/credentials" "$THOTH_ETC/env"
  run_step getent group thoth >/dev/null || run_step groupadd --system thoth

  if ! id "$DEV_USER" >/dev/null 2>&1; then
    log_info "creating dev user $DEV_USER (owns workspaces, code-server and Claude Code)"
    run_step useradd --create-home --shell /bin/bash "$DEV_USER"
  fi
  run_step mkdir -p "$(user_home "$DEV_USER")/workspace"
}

comp_base_configure() {
  state_init
  state_set app version "$THOTH_VERSION"
  # The admin tool and services read the bind address and dev user from here.
  # The hub URL in webhook alerts uses the bind address, or the first LAN IP.
  local hub_host="$BIND_ADDR"
  if [[ "$hub_host" == "0.0.0.0" ]]; then
    hub_host="$(hostname -I 2>/dev/null | awk '{print $1}')"
  fi
  write_if_changed "$THOTH_ETC/thoth.env" "THOTH_BIND=$BIND_ADDR
THOTH_DEV_USER=$DEV_USER
THOTH_HUB_HOST=${hub_host:-localhost}" 644 || true
}

comp_base_verify() { command -v jq >/dev/null && [[ -d "$THOTH_ETC" ]]; }
