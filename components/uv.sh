#!/usr/bin/env bash
# uv manages every Python venv; its managed Pythons live under /opt so
# service users can read them.

export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-$THOTH_PREFIX/python}"

comp_uv_target() { printf '%s' "$UV_VERSION"; }

comp_uv_install() {
  local version="$1" dir tarball
  dir="$(version_dir uv "$version")"
  tarball="/tmp/uv-$version.tar.gz"
  run_step mkdir -p "$dir"
  download "https://github.com/astral-sh/uv/releases/download/${version}/uv-x86_64-unknown-linux-gnu.tar.gz" "$tarball"
  run_step tar -xzf "$tarball" -C "$dir" --strip-components=1
  flip_current uv "$version"
  run_step ln -sfn "$(current_link uv)/uv" /usr/local/bin/uv
}

comp_uv_configure() {
  run_step mkdir -p "$UV_PYTHON_INSTALL_DIR"
  run_step uv python install "$PYTHON_VERSION"
  run_step chmod -R a+rX "$UV_PYTHON_INSTALL_DIR"
}

comp_uv_verify() { uv --version >/dev/null; }

# Creates a venv at <dir>/venv with the pinned Python.
make_venv() {
  run_step uv venv --python "$PYTHON_VERSION" "$1/venv"
}
