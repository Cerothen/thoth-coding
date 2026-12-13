#!/usr/bin/env bash
# uv manages every Python venv; its managed Pythons live under /opt so
# service users can read them.

export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-$THOTH_PREFIX/python}"

comp_uv_target() { printf '%s' "$UV_VERSION"; }

comp_uv_install() {
  local version="$1"
  if ! install_archive_soft uv "$version" \
    "https://github.com/astral-sh/uv/releases/download/${version}/uv-x86_64-unknown-linux-gnu.tar.gz" \
    --strip-components=1; then
    # Fallback: astral's own installer, pinned to the same version.
    log_warn "[uv] release download failed; using the astral.sh installer"
    local dir
    dir="$(version_dir uv "$version")"
    run_step mkdir -p "$dir"
    run_step env UV_INSTALL_DIR="$dir" UV_NO_MODIFY_PATH=1 sh -c "curl -fsSL https://astral.sh/uv/${version}/install.sh | sh"
    mark_complete uv "$version"
  fi
  flip_current uv "$version"
  uv_link_binaries
}

# uv and uvx on every user's PATH: MCP servers such as Serena and Fetch are
# started as `uvx ...` by Claude Code running as the dev user.
uv_link_binaries() {
  local bin
  for bin in uv uvx; do
    run_step ln -sfn "$(current_link uv)/$bin" "/usr/local/bin/$bin"
  done
}

comp_uv_configure() {
  uv_link_binaries
  run_step mkdir -p "$UV_PYTHON_INSTALL_DIR"
  # Pythons are fetched per component as needed (see lib/python.sh).
  ensure_python "$PYTHON_VERSION" >/dev/null
}

comp_uv_verify() { uv --version >/dev/null && uvx --version >/dev/null; }
