# Points every thoth path at a temp dir so tests never need root.
setup_thoth_env() {
  TEST_ROOT="$(mktemp -d)"
  export THOTH_HOME="$BATS_TEST_DIRNAME/.."
  export THOTH_ETC="$TEST_ROOT/etc" THOTH_VAR="$TEST_ROOT/var" THOTH_PREFIX="$TEST_ROOT/opt"
  export THOTH_LOG_DIR="$TEST_ROOT/log" THOTH_SYSTEMD_DIR="$TEST_ROOT/systemd"
  export THOTH_STATE_FILE="$TEST_ROOT/etc/state.json" THOTH_SECRETS_FILE="$TEST_ROOT/etc/secrets.env"
  export THOTH_DRY_RUN=0
  unset _THOTH_COMMON_LOADED
}

teardown_thoth_env() {
  rm -rf "$TEST_ROOT"
}
