#!/usr/bin/env bash
# thoth bootstrap: curl -fsSL https://raw.githubusercontent.com/Cerothen/thoth-coding/main/install.sh | sudo bash -s -- [options]
#
# Downloads a pinned release, checks its SHA-256, unpacks it to
# /opt/thoth/app/<version>, links /usr/local/bin/thoth, then runs
# `thoth install` with every option passed through.
# Options for this script itself: --version <tag>, --from-source <dir>.
set -euo pipefail
# Installed files must be readable by the service users, whatever the caller's umask.
umask 022

REPO="${THOTH_REPO:-Cerothen/thoth-coding}"
APP_DIR="/opt/thoth/app"
version=""
from_source=""
pass_through=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version) version="$2"; shift 2 ;;
    --from-source) from_source="$2"; shift 2 ;;
    --update) pass_through+=(__update__); shift ;;
    --uninstall) pass_through+=(__uninstall__); shift ;;
    *) pass_through+=("$1"); shift ;;
  esac
done

fail() { echo "thoth bootstrap: $*" >&2; exit 1; }

[[ "$(id -u)" -eq 0 ]] || fail "run as root inside the LXC (pipe to 'sudo bash')"
for tool in curl tar sha256sum; do
  command -v "$tool" >/dev/null || fail "$tool is required"
done

if [[ -n "$from_source" ]]; then
  # Development and CI: use a checkout instead of a release.
  version="$(cat "$from_source/VERSION" 2>/dev/null || echo dev)"
  mkdir -p "$APP_DIR"
  rm -rf "${APP_DIR:?}/$version"
  cp -a "$from_source" "$APP_DIR/$version"
else
  if [[ -z "$version" ]]; then
    version="$(curl -fsSL "https://api.github.com/repos/$REPO/releases/latest" | grep -m1 '"tag_name"' | cut -d'"' -f4)"
    [[ -n "$version" ]] || fail "could not find the latest release of $REPO"
  fi
  if [[ ! -f "$APP_DIR/$version/versions.lock" ]]; then
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    base="https://github.com/$REPO/releases/download/$version"
    echo "thoth bootstrap: downloading release $version"
    curl -fsSL -o "$tmp/thoth-$version.tar.gz" "$base/thoth-$version.tar.gz"
    curl -fsSL -o "$tmp/SHA256SUMS" "$base/SHA256SUMS"
    (cd "$tmp" && grep " thoth-$version.tar.gz\$" SHA256SUMS | sha256sum -c --quiet -) || fail "checksum mismatch"
    mkdir -p "$APP_DIR/$version"
    tar -xzf "$tmp/thoth-$version.tar.gz" -C "$APP_DIR/$version" --strip-components=1
  fi
fi

ln -sfn "$APP_DIR/$version" "$APP_DIR/current"
ln -sfn "$APP_DIR/current/bin/thoth" /usr/local/bin/thoth
chmod +x "$APP_DIR/$version/bin/thoth"
echo "thoth bootstrap: thoth $version ready at /usr/local/bin/thoth"

# Translate the bootstrap's --update / --uninstall into thoth subcommands.
if [[ " ${pass_through[*]-} " == *" __update__ "* ]]; then
  exec thoth update --yes
elif [[ " ${pass_through[*]-} " == *" __uninstall__ "* ]]; then
  exec thoth uninstall
fi
exec thoth install "${pass_through[@]}"
