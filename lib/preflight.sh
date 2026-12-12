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

preflight_resources() {
  local ram_gb disk_gb
  ram_gb=$(( $(awk '/MemTotal/ {print $2}' /proc/meminfo) / 1024 / 1024 ))
  mkdir -p "$THOTH_PREFIX" 2>/dev/null || true
  disk_gb=$(( $(df -Pk "$(dirname "$THOTH_PREFIX")" | awk 'NR==2 {print $4}') / 1024 / 1024 ))
  log_info "RAM ${ram_gb} GB, free disk ${disk_gb} GB"
  [[ "$ram_gb" -ge $((PREFLIGHT_MIN_RAM_GB - 1)) ]] || die "need ${PREFLIGHT_MIN_RAM_GB} GB RAM, found ${ram_gb} GB" \
    "raise the LXC memory limit on the Proxmox host"
  [[ "$disk_gb" -ge "$PREFLIGHT_MIN_DISK_GB" ]] || die "need ${PREFLIGHT_MIN_DISK_GB} GB free disk, found ${disk_gb} GB" \
    "grow the LXC root disk on the Proxmox host"
}

# Ports are fine when free or already held by our own unit (re-runs).
preflight_ports() {
  local entry port unit
  for entry in "$@"; do
    port="${entry%%:*}"
    unit="${entry#*:}"
    if port_in_use "$port" && ! systemctl is-active --quiet "$unit" 2>/dev/null; then
      die "port $port is in use by something other than $unit" "free it, or check: ss -ltnp 'sport = :$port'"
    fi
  done
}

preflight_network() {
  local host
  for host in https://github.com https://ollama.com https://registry.npmjs.org https://pypi.org; do
    curl -fsS -o /dev/null --max-time 10 "$host" || die "cannot reach $host" "check DNS and outbound HTTPS from the LXC"
  done
}

run_preflight() {
  log_info "running pre-flight checks"
  preflight_gpu
  preflight_os
  preflight_resources
  preflight_ports "${THOTH_PORTS[@]}"
  preflight_network
  log_ok "pre-flight passed"
}
