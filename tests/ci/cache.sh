#!/usr/bin/env bash
# Moves CI caches between a runner-owned folder (what actions/cache saves) and
# the root-owned places the installer uses on the runner itself.
# Usage: tests/ci/cache.sh restore|save <cache-dir>
set -euo pipefail

action="$1"
cache_dir="$2"
# folder in the cache -> system path the installer reads and writes
declare -A places=(
  [uv]=/root/.cache/uv
  [npm]=/root/.npm
  [apt]=/var/cache/apt/archives
)

mkdir -p "$cache_dir/downloads"
for name in "${!places[@]}"; do
  system_path="${places[$name]}"
  case "$action" in
    restore)
      if [[ -d "$cache_dir/$name" ]]; then
        sudo mkdir -p "$system_path"
        sudo cp -a "$cache_dir/$name/." "$system_path/"
      fi
      ;;
    save)
      mkdir -p "$cache_dir/$name"
      sudo cp -a "$system_path/." "$cache_dir/$name/" 2>/dev/null || true
      ;;
  esac
done

# actions/cache runs as the runner user, so it must be able to read all of it.
if [[ "$action" == "save" ]]; then
  sudo rm -f "$cache_dir/apt/lock"
  sudo rm -rf "$cache_dir/apt/partial"
  sudo chown -R "$(id -u):$(id -g)" "$cache_dir"
fi
