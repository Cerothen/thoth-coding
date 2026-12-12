#!/usr/bin/env bash
# Language toolchains and CLI tools for the dev user (full profile only).

comp_toolchains_target() { printf '%s' "$THOTH_VERSION"; }

comp_toolchains_install() {
  ensure_apt_pkgs ripgrep fd-find yq shellcheck shfmt git-lfs httpie editorconfig \
    pkg-config libssl-dev unzip lsb-release apt-transport-https
  toolchains_install_gh
  toolchains_install_php
  local home
  home="$(user_home "$DEV_USER")"
  # mise and rustup install per user into ~/.local and ~/.cargo.
  run_as "$DEV_USER" bash -c 'command -v mise >/dev/null || curl -fsSL https://mise.run | sh'
  run_as "$DEV_USER" bash -c '[ -x ~/.cargo/bin/rustup ] || curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal --component clippy,rustfmt,rust-analyzer'
  run_step mkdir -p "$home/.config/mise"
  run_step cp "$THOTH_HOME/templates/mise.toml" "$home/.config/mise/config.toml"
  run_step chown -R "$DEV_USER:$DEV_USER" "$home/.config/mise"
  run_as "$DEV_USER" bash -lc '"$HOME/.local/bin/mise" install --yes'
}

toolchains_install_gh() {
  command -v gh >/dev/null && return 0
  run_step install -d -m 755 /etc/apt/keyrings
  download https://cli.github.com/packages/githubcli-archive-keyring.gpg /etc/apt/keyrings/githubcli-archive-keyring.gpg
  write_if_changed /etc/apt/sources.list.d/github-cli.list \
    "deb [arch=amd64 signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" || true
  _apt_updated=0
  ensure_apt_pkgs gh
}

# PHP from the Sury repo: building PHP through mise is slow and fragile.
toolchains_install_php() {
  command -v php >/dev/null && return 0
  # shellcheck disable=SC1091
  . /etc/os-release
  if [[ "$ID" == "debian" ]]; then
    download https://packages.sury.org/php/apt.gpg /etc/apt/keyrings/sury-php.gpg
    write_if_changed /etc/apt/sources.list.d/sury-php.list \
      "deb [signed-by=/etc/apt/keyrings/sury-php.gpg] https://packages.sury.org/php/ ${VERSION_CODENAME} main" || true
  else
    ensure_apt_pkgs software-properties-common
    run_step add-apt-repository -y ppa:ondrej/php
  fi
  _apt_updated=0
  ensure_apt_pkgs php8.4-cli php8.4-xml php8.4-mbstring php8.4-curl php8.4-sqlite3 php8.4-zip composer
}

comp_toolchains_configure() {
  local home profile_line='eval "$(~/.local/bin/mise activate bash)"'
  home="$(user_home "$DEV_USER")"
  is_dry_run && return 0
  grep -qxF "$profile_line" "$home/.bashrc" 2>/dev/null || echo "$profile_line" >> "$home/.bashrc"
}

comp_toolchains_verify() {
  command -v rg >/dev/null && runuser -u "$DEV_USER" -- test -x "$(user_home "$DEV_USER")/.local/bin/mise"
}
