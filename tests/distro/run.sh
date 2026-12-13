#!/usr/bin/env bash
# Boots a systemd container for one distro, runs the real installer inside it,
# interrupts it part way, resumes it, and checks the services.
# Usage: tests/distro/run.sh debian:13 [components]
set -euo pipefail

base="$1"
components="${2:-base,uv,node,ollama,router,cliproxyapi,gemini-fastapi,code-server,browser-view,claude-code,open-webui,cloudcli,toolchains}"
repo="$(cd "$(dirname "$0")/../.." && pwd)"
name="thoth-${base//[:.]/-}"
image="thoth-test:${base//[:.]/-}"

docker build -q --build-arg BASE="$base" -t "$image" "$repo/tests/distro" >/dev/null
docker rm -f "$name" >/dev/null 2>&1 || true
# THOTH_CI_CACHE (optional): a host folder that keeps downloads, uv and npm
# caches and apt packages between CI runs. apt packages are per distro.
cache_mounts=()
in_box_env=(-e THOTH_VERSIONS_OVERRIDE="${THOTH_VERSIONS_OVERRIDE:-}")
if [[ -n "${THOTH_CI_CACHE:-}" ]]; then
  mkdir -p "$THOTH_CI_CACHE"/{downloads,uv,npm} "$THOTH_CI_CACHE/apt-${base//[:.]/-}"
  cache_mounts=(
    -v "$THOTH_CI_CACHE/downloads:/var/cache/thoth-downloads"
    -v "$THOTH_CI_CACHE/uv:/root/.cache/uv"
    -v "$THOTH_CI_CACHE/npm:/root/.npm"
    -v "$THOTH_CI_CACHE/apt-${base//[:.]/-}:/var/cache/apt/archives"
  )
  in_box_env+=(-e THOTH_DOWNLOAD_CACHE=/var/cache/thoth-downloads -e UV_LINK_MODE=copy)
fi

docker run -d --name "$name" --privileged --cgroupns=host "${cache_mounts[@]}" \
  -v /sys/fs/cgroup:/sys/fs/cgroup:rw --tmpfs /run --tmpfs /run/lock --tmpfs /tmp:exec "$image" >/dev/null
docker cp "$repo" "$name:/src"
in_box() { docker exec "${in_box_env[@]}" "$name" "$@"; }

# Wait for systemd to finish booting.
for _ in $(seq 1 30); do
  state="$(in_box systemctl is-system-running 2>/dev/null || true)"
  [[ "$state" == "running" || "$state" == "degraded" ]] && break
  sleep 1
done

install_args=(--profile full --components "$components" --no-gpu --skip-preflight --unattended --bind 127.0.0.1)

echo "::group::first run, interrupted after 150 s"
in_box timeout -s KILL 150 bash /src/install.sh --from-source /src "${install_args[@]}" || echo "interrupted as planned (exit $?)"
echo "::endgroup::"

echo "::group::resume"
in_box bash /src/install.sh --from-source /src "${install_args[@]}"
echo "::endgroup::"

echo "::group::checks"
in_box thoth doctor
key="$(in_box awk '$1=="admin" {print $2}' /etc/thoth/router-keys)"
in_box curl -fsS http://127.0.0.1:4000/ | grep -q "Thoth Hub"
in_box curl -fsS -H "authorization: Bearer $key" http://127.0.0.1:4000/v1/chat/completions \
  -d '{"model":"thoth-coordinator","max_tokens":8,"messages":[{"role":"user","content":"hi"}]}' | grep -q choices
if [[ ",$components," == *",gemini-fastapi,"* ]]; then
  in_box /opt/thoth/gemini-fastapi/current/.venv/bin/python -c 'import sys; assert sys.version_info >= (3, 13), sys.version; print(sys.version)'
fi
if [[ ",$components," == *",gemini-fastapi,"* ]]; then
  # No cookies in CI, so the service stays off; still load the app the way the
  # unit runs it (its user, its working directory, the rendered env) to catch
  # start-up errors such as writes into the read-only install dir.
  in_box bash -c 'cd /opt/thoth/gemini-fastapi/current && set -a && . /etc/thoth/env/gemini-fastapi.env && set +a \
    && runuser -u thoth-gemini -- .venv/bin/python -c "import app.main; print(\"gemini-fastapi imports ok\")"'
  in_box systemctl cat thoth-gemini-fastapi | grep -q StartLimitBurst
fi
if [[ ",$components," == *",open-webui,"* ]]; then
  in_box curl -fsS http://127.0.0.1:3000/health
fi
echo "::endgroup::"

echo "::group::second run, with pre-flight, while every service is still running"
# Real pre-flight on a re-run: ports are held by thoth, Ollama is loaded and
# the disk holds thoth's earlier downloads. Limits are lowered for the runner.
preflight_args=()
for arg in "${install_args[@]}"; do
  [[ "$arg" == "--skip-preflight" ]] || preflight_args+=("$arg")
done
docker exec "${in_box_env[@]}" \
  -e PREFLIGHT_MIN_DISK_GB=1 -e PREFLIGHT_MIN_RAM_GB=1 "$name" thoth install "${preflight_args[@]}"
echo "::endgroup::"
