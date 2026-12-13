#!/usr/bin/env bash
# Finds or provides a Python interpreter for a given minor version.
#
# Order, cheapest first:
#   1. an interpreter uv already knows (managed or system)
#   2. a uv-managed download (python-build-standalone)
#   3. the distro package (Debian backports / Ubuntu deadsnakes as needed)
#   4. building from python.org source into /opt/thoth/python-src/<version>

PYTHON_SRC_PREFIX="${PYTHON_SRC_PREFIX:-$THOTH_PREFIX/python-src}"

# Prints the interpreter path for "3.13"-style versions; dies if none works.
ensure_python() {
  local version="$1" path
  if is_dry_run; then
    printf '/usr/bin/python%s' "$version"
    return 0
  fi

  path="$(uv python find --managed-python "$version" 2>/dev/null || true)"
  [[ -z "$path" ]] && path="$(uv python find "$version" 2>/dev/null || true)"
  if [[ -n "$path" ]]; then
    printf '%s' "$path"
    return 0
  fi

  log_info "getting Python $version through uv"
  if uv python install "$version" >&2; then
    chmod -R a+rX "$UV_PYTHON_INSTALL_DIR" 2>/dev/null || true
    uv python find --managed-python "$version"
    return 0
  fi

  log_warn "uv could not download Python $version; trying the distro package"
  if python_from_apt "$version"; then
    printf '/usr/bin/python%s' "$version"
    return 0
  fi

  log_warn "no package for Python $version; building it from source (takes a few minutes)"
  python_from_source "$version"
}

python_from_apt() {
  local version="$1"
  # shellcheck disable=SC1091
  . /etc/os-release
  if [[ "$ID" == "ubuntu" ]] && ! apt_has_candidate "python${version}"; then
    ensure_apt_pkgs software-properties-common
    run_step add-apt-repository -y ppa:deadsnakes/ppa >&2 || return 1
    apt_update >&2
  fi
  ensure_optional_pkgs "python${version}" "python${version}-venv" >&2
  [[ -x "/usr/bin/python${version}" ]]
}

# Newest patch release of a minor version that has a source tarball.
latest_python_patch() {
  local version="$1" candidate
  curl -fsSL https://www.python.org/ftp/python/ \
    | grep -oE "href=\"${version//./\\.}\.[0-9]+/\"" | grep -oE "${version//./\\.}\.[0-9]+" | sort -Vru \
    | while read -r candidate; do
        if curl -fsI -o /dev/null "https://www.python.org/ftp/python/${candidate}/Python-${candidate}.tar.xz"; then
          printf '%s' "$candidate"
          return 0
        fi
      done
}

python_from_source() {
  local version="$1" full prefix build_dir
  prefix="$PYTHON_SRC_PREFIX/$version"
  if [[ -x "$prefix/bin/python$version" ]]; then
    printf '%s' "$prefix/bin/python$version"
    return 0
  fi
  ensure_apt_pkgs build-essential pkg-config libssl-dev zlib1g-dev libbz2-dev libreadline-dev \
    libsqlite3-dev libffi-dev liblzma-dev uuid-dev libncurses-dev libgdbm-dev >&2
  full="$(latest_python_patch "$version")"
  [[ -n "$full" ]] || die "could not find a Python $version source release" "check access to www.python.org"
  build_dir="$(mktemp -d)"
  download "https://www.python.org/ftp/python/${full}/Python-${full}.tar.xz" "$build_dir/python.tar.xz" >&2
  tar -xf "$build_dir/python.tar.xz" -C "$build_dir" --strip-components=1
  (
    cd "$build_dir"
    ./configure --prefix="$prefix" --with-ensurepip=install >&2
    make -j"$(nproc)" >&2
    make altinstall >&2
  ) || die "building Python $full from source failed" "see the compiler output above"
  rm -rf "$build_dir"
  printf '%s' "$prefix/bin/python$version"
}

# The minimum minor version a project declares (requires-python = ">=3.13"),
# or the default when it declares none or a lower one.
python_for_project() {
  local project_dir="$1" default="$2" declared
  declared="$(grep -E '^requires-python' "$project_dir/pyproject.toml" 2>/dev/null \
    | grep -oE '>= *3\.[0-9]+' | grep -oE '3\.[0-9]+' | head -1 || true)"
  if [[ -n "$declared" ]] && [[ "$(printf '%s\n%s\n' "$declared" "$default" | sort -V | tail -1)" == "$declared" ]]; then
    printf '%s' "$declared"
  else
    printf '%s' "$default"
  fi
}

# Creates (or reuses) <dir>/venv on the given Python minor version.
make_venv() {
  local dir="$1" version="${2:-$PYTHON_VERSION}" python
  python="$(ensure_python "$version")"
  run_step uv venv --allow-existing --python "$python" "$dir/venv"
}
