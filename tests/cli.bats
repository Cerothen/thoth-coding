#!/usr/bin/env bats
# End-to-end checks of bin/thoth that need no root and no network.

load helpers

setup() { setup_thoth_env; }
teardown() { teardown_thoth_env; }

@test "help lists the main commands" {
  run "$THOTH_HOME/bin/thoth" --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"provider add"* ]]
  [[ "$output" == *"update --check"* ]]
  [[ "$output" == *"rollback"* ]]
}

@test "unknown install options fail with a hint" {
  run "$THOTH_HOME/bin/thoth" install --dry-run --bogus
  [ "$status" -ne 0 ]
  [[ "$output" == *"unknown install option"* ]]
}

@test "full dry-run install touches nothing on disk" {
  run "$THOTH_HOME/bin/thoth" install --dry-run --no-gpu --skip-preflight --profile full
  [ "$status" -eq 0 ]
  [[ "$output" == *"dry run finished"* ]]
  [[ "$output" == *"CLIProxyAPI_"*"_linux_amd64.tar.gz"* ]]
  [ ! -e "$THOTH_ETC" ]
  [ ! -e "$THOTH_PREFIX" ]
}

@test "minimal dry-run skips Open WebUI and toolchains" {
  run "$THOTH_HOME/bin/thoth" install --dry-run --no-gpu --skip-preflight --profile minimal
  [ "$status" -eq 0 ]
  [[ "$output" != *"[open-webui]"* ]]
  [[ "$output" != *"[toolchains]"* ]]
}

@test "provider commands explain when thoth-admin is missing" {
  THOTH_ADMIN="$TEST_ROOT/none" run "$THOTH_HOME/bin/thoth" provider list
  [ "$status" -ne 0 ]
}

@test "keep-alive defaults to 30m and accepts only the listed choices" {
  run "$THOTH_HOME/bin/thoth" ollama keep-alive
  [ "$status" -eq 0 ]
  [[ "$output" == *"30m"* ]]
  run "$THOTH_HOME/bin/thoth" install --dry-run --keep-alive 2h
  [ "$status" -ne 0 ]
  [[ "$output" == *"unknown --keep-alive"* ]]
}

@test "keep-alive maps to Ollama's own syntax" {
  export THOTH_VERSION=test
  source "$THOTH_HOME/lib/common.sh"
  source "$THOTH_HOME/lib/components.sh"
  load_versions
  load_components
  [ "$(keep_alive_for_ollama)" = "30m" ]
  state_set ollama keep_alive "$(normalize_keep_alive 1h)"
  [ "$(keep_alive_setting)" = "60m" ]
  state_set ollama keep_alive forever
  [ "$(keep_alive_for_ollama)" = "-1" ]
}
