#!/usr/bin/env bash
# Language toolchains and CLI tools for the dev user (full profile only).
# Every tool has a path that works on Debian 12/13 and Ubuntu 24.04/26.04:
# distro package first, then the vendor's repo or binary.

comp_toolchains_target() { printf '%s' "$THOTH_VERSION"; }

comp_toolchains_install() {
  ensure_apt_pkgs pkg-config libssl-dev unzip lsb-release ca-certificates gnupg
  ensure_optional_pkgs ripgrep fd-find yq shellcheck shfmt git-lfs httpie editorconfig
  toolchains_install_gh
  toolchains_install_php
  local home
  home="$(user_home "$DEV_USER")"
  # mise and rustup install per user into ~/.local and ~/.cargo; both skip
  # work already done, so re-runs resume.
  run_as "$DEV_USER" bash -c 'command -v mise >/dev/null || [ -x ~/.local/bin/mise ] || curl -fsSL https://mise.run | sh'
  run_as "$DEV_USER" bash -c '[ -x ~/.cargo/bin/rustup ] || curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal --component clippy,rustfmt,rust-analyzer'
  run_step mkdir -p "$home/.config/mise"
  run_step cp "$THOTH_HOME/templates/mise.toml" "$home/.config/mise/config.toml"
  run_step chown -R "$DEV_USER:$DEV_USER" "$home/.config/mise"
  # A tool that fails to install (upstream outage) must not stop the platform install.
  run_as "$DEV_USER" bash -lc '"$HOME/.local/bin/mise" install --yes' \
    || log_warn "[toolchains] some mise tools did not install; re-run thoth install to retry"
  toolchains_install_dev_tools
}

# Language servers, linters, formatters, debuggers and test runners per
# language. Each line is independent and skips work already done.
toolchains_install_dev_tools() {
  ensure_optional_pkgs luarocks liblua5.4-dev "php8.4-xdebug" "php8.4-intl"
  local -a steps=(
    # JavaScript / TypeScript
    '"$HOME"/.local/bin/mise exec node -- npm install -g --no-fund --no-audit typescript typescript-language-server eslint prettier vitest @biomejs/biome'
    # Python (also used by Serena)
    '"$HOME"/.local/bin/mise exec node -- npm install -g --no-fund --no-audit pyright'
    'uv tool install --upgrade ruff && uv tool install --upgrade pytest'
    # PHP
    '"$HOME"/.local/bin/mise exec node -- npm install -g --no-fund --no-audit intelephense'
    'command -v composer >/dev/null && composer global require --no-interaction --quiet phpunit/phpunit phpstan/phpstan friendsofphp/php-cs-fixer'
    # Go
    '"$HOME"/.local/bin/mise exec go -- go install golang.org/x/tools/gopls@latest'
    '"$HOME"/.local/bin/mise exec go -- go install github.com/go-delve/delve/cmd/dlv@latest'
    '"$HOME"/.local/bin/mise exec go -- go install honnef.co/go/tools/cmd/staticcheck@latest'
    '"$HOME"/.local/bin/mise exec go -- go install mvdan.cc/gofumpt@latest'
    '"$HOME"/.local/bin/mise exec go -- go install gotest.tools/gotestsum@latest'
    # Rust: nextest from its prebuilt binary (building it takes minutes)
    '[ -x ~/.cargo/bin/cargo-nextest ] || curl -fsSL https://get.nexte.st/latest/linux | tar -xzf - -C ~/.cargo/bin'
    # Lua
    'command -v luarocks >/dev/null && luarocks --local install busted && luarocks --local install luacheck'
  )
  local step
  for step in "${steps[@]}"; do
    run_as "$DEV_USER" bash -lc "$step" >/dev/null 2>&1 \
      || log_warn "[toolchains] skipped: ${step} (re-run thoth install to retry)"
  done
}

# ---------- fallbacks for tools a distro lacks ----------

# Installs one binary from a release archive into /usr/local/bin.
install_release_binary() {
  local url="$1" binary="$2" tmp
  tmp="$(mktemp -d)"
  download_soft "$url" "$tmp/archive" || { rm -rf "$tmp"; return 1; }
  case "$url" in
    *.tar.gz) tar -xzf "$tmp/archive" -C "$tmp" ;;
    *) cp "$tmp/archive" "$tmp/$binary" ;;
  esac
  install -m 755 "$(find "$tmp" -type f -name "$binary" | head -1)" "/usr/local/bin/$binary"
  rm -rf "$tmp"
}

fallback_pkg_ripgrep() {
  install_release_binary "https://github.com/BurntSushi/ripgrep/releases/download/${RIPGREP_VERSION}/ripgrep-${RIPGREP_VERSION}-x86_64-unknown-linux-musl.tar.gz" rg
}
fallback_pkg_fd_find() {
  install_release_binary "https://github.com/sharkdp/fd/releases/download/v${FD_VERSION}/fd-v${FD_VERSION}-x86_64-unknown-linux-musl.tar.gz" fd
}
fallback_pkg_shfmt() {
  install_release_binary "https://github.com/mvdan/sh/releases/download/v${SHFMT_VERSION}/shfmt_v${SHFMT_VERSION}_linux_amd64" shfmt
}
fallback_pkg_yq() {
  install_release_binary "https://github.com/mikefarah/yq/releases/download/v${YQ_VERSION}/yq_linux_amd64" yq
}

toolchains_install_gh() {
  command -v gh >/dev/null && return 0
  run_step install -d -m 755 /etc/apt/keyrings
  download https://cli.github.com/packages/githubcli-archive-keyring.gpg /etc/apt/keyrings/githubcli-archive-keyring.gpg
  write_if_changed /etc/apt/sources.list.d/github-cli.list \
    "deb [arch=amd64 signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" || true
  apt_update
  ensure_apt_pkgs gh
}

# PHP 8.4: the distro has it on Debian 13 and newer Ubuntu; otherwise the
# Sury repo (Debian) or ondrej PPA (Ubuntu). Building PHP is not worth it.
toolchains_install_php() {
  command -v php >/dev/null && return 0
  if ! apt_has_candidate php8.4-cli; then
    # shellcheck disable=SC1091
    . /etc/os-release
    run_step install -d -m 755 /etc/apt/keyrings
    if [[ "$ID" == "debian" ]]; then
      download https://packages.sury.org/php/apt.gpg /etc/apt/keyrings/sury-php.gpg
      write_if_changed /etc/apt/sources.list.d/sury-php.list \
        "deb [signed-by=/etc/apt/keyrings/sury-php.gpg] https://packages.sury.org/php/ ${VERSION_CODENAME} main" || true
    else
      ensure_apt_pkgs software-properties-common
      run_step add-apt-repository -y ppa:ondrej/php
    fi
    apt_update
  fi
  ensure_apt_pkgs php8.4-cli php8.4-xml php8.4-mbstring php8.4-curl php8.4-sqlite3 php8.4-zip
  ensure_optional_pkgs composer
}

fallback_pkg_composer() {
  local tmp
  tmp="$(mktemp -d)"
  download_soft https://getcomposer.org/installer "$tmp/installer.php" || return 1
  php "$tmp/installer.php" --install-dir=/usr/local/bin --filename=composer --quiet
  rm -rf "$tmp"
}

comp_toolchains_configure() {
  local home line
  home="$(user_home "$DEV_USER")"
  is_dry_run && return 0
  # mise, then the per-language user bin folders (go install, composer, luarocks, cargo, uv tools).
  local -a profile_lines=(
    'eval "$(~/.local/bin/mise activate bash)"'
    'export PATH="$HOME/go/bin:$HOME/.config/composer/vendor/bin:$HOME/.luarocks/bin:$HOME/.cargo/bin:$HOME/.local/bin:$PATH"'
  )
  for line in "${profile_lines[@]}"; do
    grep -qxF "$line" "$home/.bashrc" 2>/dev/null || echo "$line" >> "$home/.bashrc"
  done
}

comp_toolchains_verify() {
  command -v rg >/dev/null && runuser -u "$DEV_USER" -- test -x "$(user_home "$DEV_USER")/.local/bin/mise"
}
