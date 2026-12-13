#!/usr/bin/env bash
# Pre-flight checks. Each check fails fast with a fix hint.
# Everything here runs inside the LXC; nothing touches the Proxmox host.

PREFLIGHT_MIN_RAM_GB="${PREFLIGHT_MIN_RAM_GB:-16}"
PREFLIGHT_MIN_DISK_GB="${PREFLIGHT_MIN_DISK_GB:-60}"
PREFLIGHT_MIN_VRAM_MB="${PREFLIGHT_MIN_VRAM_MB:-11000}"

preflight_gpu() {
  if [[ "${THOTH_NO_GPU:-0}" == "1" ]]; then
    log_warn "GPU checks skipped (--no-gpu); Ollama will run on CPU"
    return 0
  fi

  local node_count
  node_count="$(compgen -G '/dev/nvidia[0-9]*' | wc -l)"
  [[ "$node_count" -gt 0 ]] || die "no /dev/nvidia* device nodes in this container" \
    "on the Proxmox host, add the nvidia device entries to the LXC config and restart it"

  command -v nvidia-smi >/dev/null 2>&1 || die "nvidia-smi not found inside the LXC" \
    "install the NVIDIA userspace driver matching the host module, or re-run with --install-nvidia-userspace"

  local smi_output
  if ! smi_output="$(nvidia-smi --query-gpu=name,memory.free,driver_version --format=csv,noheader,nounits 2>&1)"; then
    # The usual cause is a userspace/kernel module version mismatch.
    local host_module
    host_module="$(cat /proc/driver/nvidia/version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+(\.[0-9]+)?' | head -1)"
    die "nvidia-smi failed: $smi_output" \
      "install NVIDIA userspace ${host_module:-<host version>} in the LXC (no kernel module), or use --install-nvidia-userspace"
  fi

  local gpu_name free_mb driver
  IFS=',' read -r gpu_name free_mb driver <<< "$(head -1 <<< "$smi_output")"
  free_mb="${free_mb// /}"
  log_info "GPU: ${gpu_name# } (driver ${driver# }, ${free_mb} MiB free)"
  if [[ "$free_mb" -lt "$PREFLIGHT_MIN_VRAM_MB" ]]; then
    die "only ${free_mb} MiB VRAM free; the coordinator needs ~${PREFLIGHT_MIN_VRAM_MB} MiB" \
      "stop other GPU users (nvidia-smi lists them) and re-run"
  fi
}

# Installs only the userspace driver inside the LXC, matched to the host module.
install_nvidia_userspace() {
  local version
  version="$(grep -oE '[0-9]+\.[0-9]+(\.[0-9]+)?' /proc/driver/nvidia/version 2>/dev/null | head -1)"
  [[ -n "$version" ]] || die "cannot read the host NVIDIA module version from /proc/driver/nvidia/version"
  local installer="/tmp/NVIDIA-Linux-x86_64-${version}.run"
  download "https://us.download.nvidia.com/XFree86/Linux-x86_64/${version}/NVIDIA-Linux-x86_64-${version}.run" "$installer"
  run_step sh "$installer" --silent --no-kernel-module --no-questions --ui=none
}

preflight_os() {
  [[ "$(uname -m)" == "x86_64" ]] || die "unsupported architecture $(uname -m)" "thoth supports x86_64 only"
  [[ -d /run/systemd/system ]] || die "systemd is not running" "use a systemd-based LXC template"

  # shellcheck disable=SC1091
  . /etc/os-release
  case "${ID}:${VERSION_ID}" in
    debian:12|debian:13|ubuntu:24.04|ubuntu:26.04) ;;
    *) die "unsupported OS ${PRETTY_NAME:-unknown}" "use Debian 12/13 or Ubuntu 24.04/26.04" ;;
  esac

  local virt
  virt="$(systemd-detect-virt 2>/dev/null || echo none)"
  log_info "OS: ${PRETTY_NAME}, virtualisation: ${virt}"
  if [[ "$virt" != "lxc" ]]; then
    log_warn "expected an LXC guest but found '${virt}'; continuing"
  fi
}

# Space thoth itself already uses (earlier or interrupted runs) on the
# filesystem being checked. It counts toward the requirement: a re-run must
# not fail because of what the first run downloaded.
thoth_used_kb() {
  local target_dev="$1" dev_home path total=0 used
  dev_home="$(user_home "${DEV_USER:-coder}")"
  local -a paths=(
    "$THOTH_PREFIX" "$THOTH_VAR" "$THOTH_LOG_DIR" "$THOTH_ETC" /root/.cache/uv
    "$dev_home/.local/share/mise" "$dev_home/.local/share/claude" "$dev_home/.local/share/code-server"
    "$dev_home/.cargo" "$dev_home/.rustup" "$dev_home/.cache"
  )
  for path in "${paths[@]}"; do
    [[ -d "$path" ]] || continue
    [[ "$(stat -c %d "$path")" == "$target_dev" ]] || continue
    used="$(du -skx "$path" 2>/dev/null | awk '{print $1}')"
    total=$((total + ${used:-0}))
  done
  printf '%s' "$total"
}

preflight_resources() {
  local ram_gb check_dir free_kb own_kb free_gb own_gb need_kb
  ram_gb=$(( $(awk '/MemTotal/ {print $2}' /proc/meminfo) / 1024 / 1024 ))
  mkdir -p "$THOTH_PREFIX" 2>/dev/null || true
  check_dir="$(dirname "$THOTH_PREFIX")"
  free_kb="$(df -Pk "$check_dir" | awk 'NR==2 {print $4}')"
  own_kb="$(thoth_used_kb "$(stat -c %d "$check_dir")")"
  free_gb=$((free_kb / 1024 / 1024))
  own_gb=$((own_kb / 1024 / 1024))
  log_info "RAM ${ram_gb} GB, free disk ${free_gb} GB (+${own_gb} GB already used by thoth)"
  [[ "$ram_gb" -ge $((PREFLIGHT_MIN_RAM_GB - 1)) ]] || die "need ${PREFLIGHT_MIN_RAM_GB} GB RAM, found ${ram_gb} GB" \
    "raise the LXC memory limit on the Proxmox host"
  need_kb=$((PREFLIGHT_MIN_DISK_GB * 1024 * 1024))
  if [[ $((free_kb + own_kb)) -lt "$need_kb" ]]; then
    die "need ${PREFLIGHT_MIN_DISK_GB} GB for thoth, found ${free_gb} GB free plus ${own_gb} GB thoth already uses" \
      "grow the LXC root disk on the Proxmox host"
  fi
}

# PIDs listening on a TCP port.
port_pids() {
  ss -ltnpH "sport = :$1" 2>/dev/null | grep -oE 'pid=[0-9]+' | cut -d= -f2 | sort -u
}

# True when a process belongs to thoth: it runs in any thoth-* systemd unit
# (whatever that unit's state: running, restarting or failed) or from a
# binary under $THOTH_PREFIX, e.g. left over from an interrupted run.
pid_is_thoth() {
  local pid="$1" exe
  grep -q 'thoth-' "/proc/$pid/cgroup" 2>/dev/null && return 0
  exe="$(readlink -f "/proc/$pid/exe" 2>/dev/null || true)"
  [[ -n "$exe" && "$exe" == "$THOTH_PREFIX"/* ]]
}

# Ports are fine when free or held by thoth itself (re-runs restart it).
# True when the unit holding a port belongs to a component being installed
# (or already installed), so `--skip caddy` leaves ports 80/443 alone.
port_component_selected() {
  local component="${1#thoth-}"
  [[ "$component" == "x11vnc" ]] && component="browser-view"
  [[ " $THOTH_SELECTED " == *" $component "* ]] && return 0
  [[ -n "$(state_get "$component" version)" ]]
}

preflight_ports() {
  local entry port unit pid
  for entry in "$@"; do
    port="${entry%%:*}"
    unit="${entry#*:}"
    if [[ -n "${THOTH_SELECTED:-}" ]] && ! port_component_selected "$unit"; then
      continue
    fi
    port_in_use "$port" || continue
    systemctl is-active --quiet "$unit" 2>/dev/null && continue
    local foreign=0
    local -a pids=()
    mapfile -t pids < <(port_pids "$port")
    for pid in "${pids[@]}"; do
      pid_is_thoth "$pid" || foreign=1
    done
    # No PID visible (another namespace) counts as foreign.
    if [[ ${#pids[@]} -eq 0 || "$foreign" == "1" ]]; then
      die "port $port (for $unit) is in use by something that is not thoth" \
        "free it, or check: ss -ltnp 'sport = :$port'"
    fi
    log_info "port $port is held by thoth from an earlier run; $unit takes it over during the install"
  done
}

preflight_network() {
  local host
  for host in https://github.com https://ollama.com https://registry.npmjs.org https://pypi.org; do
    curl -fsS -o /dev/null --max-time 10 "$host" || die "cannot reach $host" "check DNS and outbound HTTPS from the LXC"
  done
}

# An Ollama that is already running (the upstream ollama.service, a manual
# `ollama serve`, or thoth's own from an earlier run) holds port 11434 and
# VRAM. thoth must own the GPU, so stop it; thoth-ollama starts again later
# in the install. Models already pulled into ~/.ollama are not touched.
ollama_pids() {
  {
    pgrep -x ollama 2>/dev/null
    pgrep -f -- '/lib/ollama/llama-server|ollama runner' 2>/dev/null
  } | sort -u
}

preflight_release_ollama() {
  local stopped=0 unit pid
  for unit in ollama.service thoth-ollama.service; do
    if systemctl is-active --quiet "$unit" 2>/dev/null || systemctl is-enabled --quiet "$unit" 2>/dev/null; then
      if [[ "$unit" == "ollama.service" ]]; then
        log_warn "stopping and disabling the existing ollama.service so thoth-ollama can use the GPU and port 11434"
        run_step systemctl disable --now ollama.service
      else
        log_info "stopping thoth-ollama during pre-flight (it restarts later in the install)"
        run_step systemctl stop thoth-ollama.service
        # cmd_install starts it again at the end, even if the install fails.
        export THOTH_OLLAMA_STOPPED=1
      fi
      stopped=1
    fi
  done

  # Stray processes: `ollama serve` started by hand, and model runners
  # (llama-server / `ollama runner`), which keep the VRAM even when orphaned.
  local -a pids=()
  mapfile -t pids < <(ollama_pids)
  if [[ ${#pids[@]} -gt 0 ]]; then
    log_warn "stopping running ollama processes: ${pids[*]}"
    run_step kill -TERM "${pids[@]}" 2>/dev/null || true
    stopped=1
    is_dry_run || for _ in $(seq 1 10); do
      [[ -z "$(ollama_pids)" ]] && break
      sleep 1
    done
    mapfile -t pids < <(ollama_pids)
    for pid in "${pids[@]}"; do
      run_step kill -KILL "$pid" 2>/dev/null || true
    done
  fi

  if [[ "$stopped" == "1" ]] && ! is_dry_run; then
    # Give the driver a moment to hand the VRAM back.
    for _ in $(seq 1 10); do
      port_in_use 11434 || break
      sleep 1
    done
    port_in_use 11434 && die "port 11434 is still in use after stopping Ollama" \
      "check what holds it: ss -ltnp 'sport = :11434' (an Ollama in Docker must be stopped by hand)"
    sleep 2
  fi
  return 0
}

run_preflight() {
  log_info "running pre-flight checks"
  # Free the GPU only when this run installs or reconfigures Ollama.
  if [[ -z "${THOTH_SELECTED:-}" || " $THOTH_SELECTED " == *" ollama "* ]]; then
    preflight_release_ollama
  fi
  preflight_gpu
  preflight_os
  preflight_resources
  preflight_ports "${THOTH_PORTS[@]}"
  preflight_network
  log_ok "pre-flight passed"
}
