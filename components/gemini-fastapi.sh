#!/usr/bin/env bash
# Gemini-FastAPI: Gemini Web (Plus) on browser cookies, reachable only by
# CLIProxyAPI on 127.0.0.1:8000. The service runs only while at least one
# gemini-web provider exists; `thoth-admin render` starts or stops it.

comp_gemini_fastapi_target() {
  # Resolve a branch name to a commit so the version dir is reproducible.
  if [[ "$GEMINI_FASTAPI_REF" =~ ^[0-9a-f]{40}$ ]]; then
    printf '%s' "${GEMINI_FASTAPI_REF:0:12}"
  elif is_dry_run; then
    printf '%s' "$GEMINI_FASTAPI_REF"
  else
    git ls-remote "$GEMINI_FASTAPI_REPO" "$GEMINI_FASTAPI_REF" | head -1 | cut -c1-12
  fi
}
comp_gemini_fastapi_unit() { printf 'thoth-gemini-fastapi'; }
comp_gemini_fastapi_data() { printf '%s\n' "$THOTH_VAR/gemini-fastapi"; }

comp_gemini_fastapi_install() {
  local version="$1" dir
  dir="$(version_dir gemini-fastapi "$version")"
  ensure_service_user thoth-gemini "$THOTH_VAR/gemini-fastapi"
  if ! version_complete gemini-fastapi "$version"; then
    # A clone interrupted half way is not a usable repo: start over.
    if [[ -d "$dir" && ! -d "$dir/.git" ]]; then
      run_step rm -rf "$dir"
    fi
    if [[ -d "$dir/.git" ]]; then
      run_step git -C "$dir" fetch --quiet origin
    else
      run_step git clone --quiet "$GEMINI_FASTAPI_REPO" "$dir"
    fi
    run_step git -C "$dir" checkout --quiet --force "$version"
    # The project declares its own minimum Python (3.13 at the time of
    # writing); never pick an older one than it asks for.
    local python_version
    python_version="$(python_for_project "$dir" "$GEMINI_FASTAPI_PYTHON")"
    log_info "[gemini-fastapi] using Python $python_version"
    run_step uv sync --project "$dir" --python "$(ensure_python "$python_version")"
    mark_complete gemini-fastapi "$version"
  fi
  run_step chown -R thoth-gemini:thoth-gemini "$dir"
  flip_current gemini-fastapi "$version"
}

comp_gemini_fastapi_configure() {
  run_step mkdir -p "$THOTH_VAR/gemini-fastapi/cache"
  run_step chown -R thoth-gemini:thoth-gemini "$THOTH_VAR/gemini-fastapi"
  secret_get_or_create GEMINI_FASTAPI_KEY >/dev/null
  GEMINI_DIR="$(current_link gemini-fastapi)" GEMINI_LAUNCHER="$(stable_thoth_home)/templates/gemini-fastapi/launch.py" \
    install_unit thoth-gemini-fastapi.service GEMINI_DIR GEMINI_LAUNCHER
  install_unit_dropins
  # When Google refuses the cookies, take fresh ones from the browser profile
  # (thoth provider browser-login); a no-op for providers without one.
  install_unit thoth-gemini-refresh.service
  install_unit thoth-gemini-refresh.path
  run_step systemctl enable --now thoth-gemini-refresh.path >/dev/null 2>&1 || true
  # Writes env/gemini-fastapi.env and enables the unit only if cookies exist.
  run_step "$THOTH_ADMIN_BIN" render
}

comp_gemini_fastapi_verify() {
  if ! systemctl is-enabled --quiet thoth-gemini-fastapi 2>/dev/null; then
    log_info "[gemini-fastapi] idle until a gemini-web provider is added"
    return 0
  fi
  wait_for_http "http://127.0.0.1:8000/" 30 || systemctl is-active --quiet thoth-gemini-fastapi
}
