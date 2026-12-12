#!/usr/bin/env bash
# Node.js runtime for CloudCLI and npx-based MCP servers.

comp_node_target() { printf '%s' "$NODE_VERSION"; }

comp_node_install() {
  local version="$1" dir tarball
  dir="$(version_dir node "$version")"
  tarball="/tmp/node-$version.tar.xz"
  run_step mkdir -p "$dir"
  download "https://nodejs.org/dist/v${version}/node-v${version}-linux-x64.tar.xz" "$tarball"
  run_step tar -xJf "$tarball" -C "$dir" --strip-components=1
  flip_current node "$version"
  local bin
  for bin in node npm npx; do
    run_step ln -sfn "$(current_link node)/bin/$bin" "/usr/local/bin/$bin"
  done
}

comp_node_configure() { :; }

comp_node_verify() { node --version >/dev/null; }
