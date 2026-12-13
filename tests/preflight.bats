#!/usr/bin/env bats
# Pre-flight takeover of an Ollama that is already running.
# systemctl, pgrep, kill and ss are stubbed on PATH and log their calls.

load helpers

setup() {
  setup_thoth_env
  STUBS="$TEST_ROOT/stubs"
  CALLS="$TEST_ROOT/calls"
  mkdir -p "$STUBS"
  export CALLS
  # systemctl: units listed in $ACTIVE_UNITS count as active.
  cat > "$STUBS/systemctl" <<'STUB'
#!/usr/bin/env bash
echo "systemctl $*" >> "$CALLS"
case "$1" in
  is-active|is-enabled) [[ " $ACTIVE_UNITS " == *" ${@: -1} "* ]] ;;
  *) exit 0 ;;
esac
STUB
  # pgrep reports $OLLAMA_PIDS until kill has been called.
  cat > "$STUBS/pgrep" <<'STUB'
#!/usr/bin/env bash
grep -q '^kill' "$CALLS" 2>/dev/null && exit 1
# -x matches `ollama serve`; -f matches runners (llama-server).
if [[ "$1" == "-x" ]]; then
  [[ -n "$OLLAMA_PIDS" ]] && printf '%s\n' $OLLAMA_PIDS
else
  [[ -n "$RUNNER_PIDS" ]] && printf '%s\n' $RUNNER_PIDS
fi
exit 0
STUB
  printf '#!/usr/bin/env bash\necho "kill $*" >> "$CALLS"\n' > "$STUBS/kill"
  printf '#!/usr/bin/env bash\nexit 0\n' > "$STUBS/ss"
  printf '#!/usr/bin/env bash\nexit 0\n' > "$STUBS/sleep"
  chmod +x "$STUBS"/*
  export PATH="$STUBS:$PATH"
  source "$THOTH_HOME/lib/common.sh"
  source "$THOTH_HOME/lib/preflight.sh"
  # Use the stubbed kill, not the shell builtin.
  enable -n kill
}

teardown() { teardown_thoth_env; }

@test "nothing running: nothing is stopped" {
  ACTIVE_UNITS="" OLLAMA_PIDS="" preflight_release_ollama
  ! grep -q -E 'disable|stop|^kill' "$CALLS"
}

@test "the upstream ollama.service is stopped and disabled" {
  ACTIVE_UNITS="ollama.service" OLLAMA_PIDS="" preflight_release_ollama
  grep -q "systemctl disable --now ollama.service" "$CALLS"
}

@test "thoth's own ollama is stopped, not disabled" {
  ACTIVE_UNITS="thoth-ollama.service" OLLAMA_PIDS="" preflight_release_ollama
  grep -q "systemctl stop thoth-ollama.service" "$CALLS"
  ! grep -q "disable --now thoth-ollama" "$CALLS"
}

@test "a hand-started ollama serve is terminated" {
  ACTIVE_UNITS="" OLLAMA_PIDS="4242" preflight_release_ollama
  grep -q "kill -TERM 4242" "$CALLS"
}

@test "an orphaned llama-server runner is terminated too" {
  ACTIVE_UNITS="" OLLAMA_PIDS="" RUNNER_PIDS="3757" preflight_release_ollama
  grep -q "kill -TERM 3757" "$CALLS"
}

@test "ollama serve and its runner are both terminated" {
  ACTIVE_UNITS="" OLLAMA_PIDS="3375" RUNNER_PIDS="3757" preflight_release_ollama
  grep -q "kill -TERM 3375 3757" "$CALLS"
}
