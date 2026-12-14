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

@test "coordinator limits leave room for one reply inside the context" {
  export THOTH_VERSION=test
  source "$THOTH_HOME/lib/common.sh"
  [ "$(coordinator_output_cap)" = "16384" ]  # no fit recorded yet: 64K assumed
  state_set ollama context "65536/q8_0"
  [ "$(coordinator_claude_window)" = "49152" ]
  state_set ollama context "32768/q8_0 (no GPU)"
  [ "$(coordinator_output_cap)" = "8192" ]
  [ "$(coordinator_claude_window)" = "24576" ]
}

@test "context fit search climbs until a size no longer fits and remembers it per model" {
  export THOTH_VERSION=test
  source "$THOTH_HOME/lib/common.sh"
  source "$THOTH_HOME/lib/components.sh"
  load_versions
  load_components
  # Stand-ins for the GPU: q8_0 fits up to 98K, q4_0 up to 131K.
  ollama_base_model() { printf 'qwen-test:9b'; }
  ollama_native_context() { printf '262144'; }
  ollama_fit_try() {
    echo "$1/$2" >> "$BATS_TEST_TMPDIR/tries"
    if [[ "$2" == "q8_0" ]]; then (( $1 <= 98304 )); else (( $1 <= 131072 )); fi
  }
  ollama_apply_fit() { state_set ollama context "$1"; }
  ollama_fit_search
  [ "$(state_get ollama context)" = "131072/q4_0" ]
  [ "$(ollama_fit_lookup qwen-test:9b)" = "131072/q4_0" ]
  [ -z "$(ollama_fit_lookup other:7b)" ]
  # Once q8_0 failed, larger sizes only try q4_0; the search stops at the first miss.
  [ "$(tr '\n' ' ' < "$BATS_TEST_TMPDIR/tries")" = "32768/q8_0 49152/q8_0 65536/q8_0 98304/q8_0 131072/q8_0 131072/q4_0 196608/q4_0 " ]
}
