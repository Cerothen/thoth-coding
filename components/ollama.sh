#!/usr/bin/env bash
# Ollama: the local coordinator model, pinned in VRAM.

OLLAMA_URL="http://127.0.0.1:11434"
OLLAMA_MODELS_DIR="$THOTH_VAR/ollama/models"
COORDINATOR_MODEL="thoth-coordinator"

comp_ollama_target() { printf '%s' "$OLLAMA_VERSION"; }
comp_ollama_unit() { printf 'thoth-ollama'; }
comp_ollama_data() { printf '%s\n' "$THOTH_ETC/ollama"; }

comp_ollama_install() {
  local version="$1"
  ensure_service_user thoth-ollama "$THOTH_VAR/ollama"
  # Access to /dev/nvidia* inside the LXC usually comes through these groups.
  run_step usermod -aG video thoth-ollama
  getent group render >/dev/null && run_step usermod -aG render thoth-ollama
  run_step mkdir -p "$OLLAMA_MODELS_DIR"
  install_archive ollama "$version" "https://github.com/ollama/ollama/releases/download/v${version}/ollama-linux-amd64.tar.zst"
  run_step chown -R thoth-ollama:thoth-ollama "$THOTH_VAR/ollama"
  flip_current ollama "$version"
  run_step ln -sfn "$(current_link ollama)/bin/ollama" /usr/local/bin/ollama
}

# How long a model stays in VRAM after its last request. The first request
# after an unload waits a few seconds while the model loads again.
OLLAMA_KEEP_ALIVE_CHOICES=(5m 15m 30m 60m forever)
OLLAMA_KEEP_ALIVE_DEFAULT="30m"

# Prints the canonical choice for user input, or fails for anything else.
normalize_keep_alive() {
  case "${1,,}" in
    5|5m) echo 5m ;;
    15|15m) echo 15m ;;
    30|30m) echo 30m ;;
    60|60m|1h) echo 60m ;;
    forever|always|-1|pinned) echo forever ;;
    *) return 1 ;;
  esac
}

keep_alive_setting() {
  local saved
  saved="$(state_get ollama keep_alive)"
  printf '%s' "${saved:-$OLLAMA_KEEP_ALIVE_DEFAULT}"
}

# Ollama's own syntax: a duration, or -1 for never unload.
keep_alive_for_ollama() {
  local setting
  setting="$(keep_alive_setting)"
  [[ "$setting" == "forever" ]] && setting="-1"
  printf '%s' "$setting"
}

# Writes the unit with a given context size and KV cache type.
ollama_write_unit() {
  OLLAMA_CTX="$1" OLLAMA_KV="$2" OLLAMA_BIN="$(current_link ollama)/bin/ollama" \
    OLLAMA_MODELS_DIR="$OLLAMA_MODELS_DIR" OLLAMA_KEEP_ALIVE="$(keep_alive_for_ollama)" \
    OLLAMA_LISTEN="$(service_bind ollama 127.0.0.1)" \
    install_unit thoth-ollama.service OLLAMA_CTX OLLAMA_KV OLLAMA_BIN OLLAMA_MODELS_DIR OLLAMA_KEEP_ALIVE OLLAMA_LISTEN
}

# `thoth ollama keep-alive [5m|15m|30m|60m|forever]`
cmd_ollama_keep_alive() {
  local choice="${1:-}" saved ctx kv
  if [[ -z "$choice" ]]; then
    echo "Ollama keeps the model loaded for: $(keep_alive_setting) after the last request"
    echo "Change it with: thoth ollama keep-alive ${OLLAMA_KEEP_ALIVE_CHOICES[*]// /|}"
    return 0
  fi
  choice="$(normalize_keep_alive "$choice")" \
    || die "unknown keep-alive '$1'" "choose one of: ${OLLAMA_KEEP_ALIVE_CHOICES[*]}"
  state_set ollama keep_alive "$choice"
  saved="$(state_get ollama context)"
  if [[ -z "$saved" ]]; then
    log_ok "keep-alive set to $choice; it applies when Ollama is installed"
    return 0
  fi
  ctx="${saved%%/*}"
  kv="${saved#*/}"
  kv="${kv%% *}"
  ollama_write_unit "$ctx" "$kv"
  run_step systemctl restart thoth-ollama
  log_ok "keep-alive set to $choice (the model reloads on the next request)"
}

# Interactive installs ask once; unattended installs use --keep-alive or the default.
ask_keep_alive() {
  [[ -n "$(state_get ollama keep_alive)" ]] && return 0
  [[ "${THOTH_UNATTENDED:-0}" == "1" || ! -t 0 ]] && return 0
  local answer choice
  echo "How long should the coordinator model stay loaded in GPU memory after its last request?"
  echo "  1) 5m   2) 15m   3) 30m (default)   4) 60m   5) forever"
  read -r -p "Choice [3]: " answer
  case "$answer" in
    1) choice=5m ;; 2) choice=15m ;; 4) choice=60m ;; 5) choice=forever ;; *) choice=30m ;;
  esac
  state_set ollama keep_alive "$choice"
}

# ---------- coordinator base model ----------
# versions.lock pins the default; `thoth ollama model <tag>` (or --ollama-model
# at install) stores a choice in state that wins over it.
# Suggestions live in templates/ollama/suggestions.tsv (shared with the Hub).
OLLAMA_SUGGESTIONS_FILE="$THOTH_HOME/templates/ollama/suggestions.tsv"

ollama_base_model() {
  local chosen
  chosen="$(state_get ollama base_model)"
  printf '%s' "${chosen:-$OLLAMA_COORDINATOR_BASE}"
}

ollama_print_suggestions() {
  local tag size note
  echo "Suggested coordinator models (Ollama tags with tool calling):"
  while IFS=$'\t' read -r tag size note; do
    [[ -z "$tag" || "$tag" == \#* ]] && continue
    printf '  %-20s %-10s %s\n' "$tag" "$size" "$note"
  done < "$OLLAMA_SUGGESTIONS_FILE"
  echo "Any other tag from https://ollama.com/library works if it supports tools."
}

valid_ollama_tag() { [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9._/:-]{0,127}$ ]]; }

# `thoth ollama model [tag]`: shows or changes the coordinator's base model.
# The new model is pulled and fit-checked first; if it can't run on the GPU
# the previous model comes back.
cmd_ollama_model() {
  local model="${1:-}" previous
  if [[ -z "$model" ]]; then
    echo "Coordinator base model: $(ollama_base_model) (served as $COORDINATOR_MODEL; context $(state_get ollama context))"
    ollama_print_suggestions
    echo "Change it with: thoth ollama model <tag>"
    return 0
  fi
  valid_ollama_tag "$model" || die "'$model' is not an Ollama model tag" "e.g. qwen3.5:9b"
  previous="$(ollama_base_model)"
  if [[ -z "$(state_get ollama context)" ]]; then
    state_set ollama base_model "$model"
    log_ok "coordinator model set to $model; it is pulled when Ollama is installed"
    return 0
  fi
  log_info "pulling $model"
  ollama pull "$model" || die "could not pull $model" "check the tag at https://ollama.com/library"
  state_set ollama base_model "$model"
  state_set ollama context ""
  # A subshell, so a failed fit check (die) comes back here to restore the old model.
  if ! ( comp_ollama_configure ); then
    log_warn "$model does not run on this GPU; restoring $previous"
    state_set ollama base_model "$previous"
    state_set ollama context ""
    comp_ollama_configure
    die "$model did not fit; the coordinator is back on $previous" "pick a smaller model: thoth ollama model"
  fi
  coordinator_limits_refresh
  log_ok "coordinator now runs $model ($(state_get ollama context)); Claude Code and Open WebUI pick it up on the next request"
}

# A new context size moves the router's reply cap and the window Claude Code
# compacts at (see coordinator_output_cap); `thoth update` sets both too.
coordinator_limits_refresh() {
  local env_file="$THOTH_ETC/env/router.env" cap settings
  cap="$(coordinator_output_cap)"
  if [[ -f "$env_file" ]] && ! grep -qx "THOTH_OLLAMA_MAX_OUTPUT_TOKENS=$cap" "$env_file"; then
    write_if_changed "$env_file" "$(grep -v '^THOTH_OLLAMA_MAX_OUTPUT_TOKENS=' "$env_file")
THOTH_OLLAMA_MAX_OUTPUT_TOKENS=$cap" 600 || true
    systemctl restart thoth-router || log_warn "restart the router to apply the new reply cap: systemctl restart thoth-router"
  fi
  settings="$(user_home "$DEV_USER")/.claude/settings.json"
  if [[ -f "$settings" ]]; then
    write_if_changed "$settings" "$(jq --arg w "$(coordinator_claude_window)" '.env.CLAUDE_CODE_MAX_CONTEXT_TOKENS = $w' "$settings")" 600 || true
    chown "$DEV_USER:$DEV_USER" "$settings"
  fi
}

# Interactive installs ask once; unattended installs use --ollama-model or the default.
ask_ollama_model() {
  [[ -n "$(state_get ollama base_model)" || -n "$(state_get ollama context)" ]] && return 0
  [[ "${THOTH_UNATTENDED:-0}" == "1" || ! -t 0 ]] && return 0
  local answer
  ollama_print_suggestions
  read -r -p "Coordinator model [$OLLAMA_COORDINATOR_BASE]: " answer
  answer="${answer:-$OLLAMA_COORDINATOR_BASE}"
  valid_ollama_tag "$answer" || { log_warn "'$answer' is not a model tag; using $OLLAMA_COORDINATOR_BASE"; answer="$OLLAMA_COORDINATOR_BASE"; }
  state_set ollama base_model "$answer"
}

# CPUs this container may really use: the cpuset (nproc) capped by a cgroup
# CPU quota. Ollama reads the host's core count, which in an LXC can be far
# more (32 threads on 8 allowed CPUs), and then oversubscribes them.
ollama_threads() {
  local cpus quota period
  cpus="$(nproc 2>/dev/null || echo 4)"
  if [[ -r /sys/fs/cgroup/cpu.max ]] && read -r quota period < /sys/fs/cgroup/cpu.max && [[ "$quota" =~ ^[0-9]+$ && "$period" -gt 0 ]]; then
    quota=$(( (quota + period - 1) / period ))
    (( quota > 0 && quota < cpus )) && cpus="$quota"
  fi
  printf '%s' "$cpus"
}

# Renders the Modelfile and (re)creates the coordinator when it changed.
# `ollama create` reuses the pulled weights, so this takes seconds.
ollama_build_coordinator() {
  local ctx="$1" force="${2:-1}" modelfile="$THOTH_ETC/ollama/Modelfile.coordinator" before=""
  [[ -f "$modelfile" ]] && before="$(cat "$modelfile")"
  OLLAMA_COORDINATOR_BASE="$(ollama_base_model)" OLLAMA_CTX="$ctx" OLLAMA_THREADS="$(ollama_threads)" \
    render_template "$THOTH_HOME/templates/ollama/Modelfile.coordinator" "$modelfile" \
    OLLAMA_COORDINATOR_BASE OLLAMA_CTX OLLAMA_THREADS
  if [[ "$force" == "1" ]] || is_dry_run || [[ "$(cat "$modelfile")" != "$before" ]]; then
    run_step ollama create "$COORDINATOR_MODEL" -f "$modelfile"
  fi
}

# One-token request so the model loads, then reports where it landed.
ollama_warm_and_measure() {
  curl -fsS --max-time 300 "$OLLAMA_URL/api/generate" \
    -d "{\"model\":\"$COORDINATOR_MODEL\",\"prompt\":\"ok\",\"stream\":false,\"options\":{\"num_predict\":1}}" >/dev/null || return 1
  # PROCESSOR column reads e.g. "100% GPU" or "23%/77% CPU/GPU".
  ollama ps | awk -v m="$COORDINATOR_MODEL" '$1 ~ "^"m {print}' | grep -q '100% GPU'
}

comp_ollama_configure() {
  run_step mkdir -p "$THOTH_ETC/ollama"
  ask_keep_alive
  ask_ollama_model
  # Also covers --skip-preflight: a foreign Ollama would hold port 11434.
  preflight_release_ollama
  if ollama_resume_fit; then
    return 0
  fi
  run_step ollama_write_unit 65536 q8_0
  enable_and_restart thoth-ollama
  is_dry_run && return 0
  wait_for_http "$OLLAMA_URL/api/version" 60 || die "ollama did not start" "journalctl -u thoth-ollama -n 50"

  log_info "pulling $(ollama_base_model) (first run downloads several GB)"
  ollama pull "$(ollama_base_model)" || die "could not pull $(ollama_base_model)" "check the tag, or pick another: thoth ollama model"

  if [[ "${THOTH_NO_GPU:-0}" == "1" ]]; then
    ollama_build_coordinator 32768
    state_set ollama context "32768/q8_0 (no GPU)"
    return 0
  fi

  # Claude Code wants 64K+; try the largest fit that stays 100% on GPU.
  local attempt ctx kv
  for attempt in "65536 q8_0" "49152 q8_0" "65536 q4_0" "49152 q4_0" "32768 q8_0"; do
    read -r ctx kv <<< "$attempt"
    log_info "context fit check: ${ctx} tokens, ${kv} KV cache"
    ollama_write_unit "$ctx" "$kv"
    systemctl restart thoth-ollama
    wait_for_http "$OLLAMA_URL/api/version" 60
    ollama_build_coordinator "$ctx"
    if ollama_warm_and_measure; then
      state_set ollama context "$ctx/$kv"
      log_ok "coordinator fits on GPU at ${ctx} tokens with ${kv} KV cache"
      return 0
    fi
    log_warn "spilled to CPU at ${ctx}/${kv}; trying a smaller fit"
  done
  die "the coordinator does not fit on the GPU even at 32K context" \
    "free VRAM, or pick a smaller model: thoth ollama model"
}

# Re-runs keep the context size an earlier run proved to fit, instead of
# repeating the slow fit check. --repair or `thoth update --models` redo it.
ollama_resume_fit() {
  local saved ctx kv
  saved="$(state_get ollama context)"
  [[ -n "$saved" && "${THOTH_REPAIR:-0}" != "1" ]] || return 1
  is_dry_run && return 0
  ctx="${saved%%/*}"
  kv="${saved#*/}"
  kv="${kv%% *}"
  ollama_write_unit "$ctx" "$kv"
  systemctl enable thoth-ollama >/dev/null 2>&1 || true
  systemctl is-active --quiet thoth-ollama || systemctl restart thoth-ollama
  wait_for_http "$OLLAMA_URL/api/version" 60 || return 1
  ollama list 2>/dev/null | awk '{print $1}' | grep -q "^${COORDINATOR_MODEL}:" || return 1
  # A release can change the Modelfile (e.g. the thread count): rebuild only then.
  ollama_build_coordinator "$ctx" 0 || return 1
  log_info "[ollama] keeping the proven fit: ${ctx} tokens, ${kv} KV cache, $(ollama_threads) CPU threads"
}

comp_ollama_verify() {
  curl -fsS --max-time 5 "$OLLAMA_URL/api/version" >/dev/null
}
