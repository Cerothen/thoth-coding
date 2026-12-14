#!/usr/bin/env bash
# thoth update and rollback.
#
# Versions come from the target release's versions.lock, so every update is
# a combination that was tested together. Per service: install the new
# version beside the old one, back up its config and data, flip `current`,
# restart, health-check; on failure flip back, restore, and stop.

THOTH_REPO="${THOTH_REPO:-Cerothen/thoth-coding}"
THOTH_APP_DIR="$THOTH_PREFIX/app"
UPDATE_HEALTH_TIMEOUT=60

# Per-service downtime estimates shown by --dry-run.
declare -A UPDATE_DOWNTIME=(
  [ollama]="~20s plus model reload" [router]="~3s" [cliproxyapi]="~2s" [gemini-fastapi]="~5s" [searxng]="~3s"
  [code-server]="~5s (open editors reconnect)" [claude-code]="none (new sessions only)"
  [open-webui]="~30-90s (DB migrations)" [cloudcli]="~5s"
)

latest_release_tag() {
  curl -fsSL "https://api.github.com/repos/${THOTH_REPO}/releases/latest" | jq -r '.tag_name'
}

# Downloads and verifies a release into $THOTH_APP_DIR/<tag> (not activated).
fetch_release() {
  local tag="$1" dir="$THOTH_APP_DIR/$1" tmp
  if [[ -f "$dir/versions.lock" ]]; then
    # Repairs a directory fetched with a tight umask (see bin/thoth).
    chmod 755 "$dir"
    return 0
  fi
  tmp="$(mktemp -d)"
  local base="https://github.com/${THOTH_REPO}/releases/download/${tag}"
  curl -fsSL -o "$tmp/thoth.tar.gz" "$base/thoth-${tag}.tar.gz"
  curl -fsSL -o "$tmp/SHA256SUMS" "$base/SHA256SUMS"
  (cd "$tmp" && grep " thoth-${tag}.tar.gz\$" SHA256SUMS | sed "s/thoth-${tag}.tar.gz/thoth.tar.gz/" | sha256sum -c --quiet -) \
    || die "checksum mismatch for release $tag"
  mkdir -p "$dir"
  tar -xzf "$tmp/thoth.tar.gz" -C "$dir" --strip-components=1
  # --strip-components drops the archive's top entry, so set the mode here.
  chmod 755 "$dir"
  rm -rf "$tmp"
}

# Prints "<component> <installed> <target>" for installed components whose
# version would change.
update_plan() {
  local new_home="$1" only="$2" skip="$3" latest_for="$4" name installed target
  (
    THOTH_HOME="$new_home"
    THOTH_VERSION="$(cat "$new_home/VERSION" 2>/dev/null || echo dev)"
    load_versions "$new_home/versions.lock"
    load_components
    for name in "${COMPONENT_ORDER[@]}"; do
      installed="$(state_get "$name" version)"
      if [[ -z "$installed" ]]; then
        # New in this release: install it, unless the host chose a smaller set.
        [[ " ${ADDED_BY_UPDATE[*]:-} " == *" $name "* ]] || continue
        installed="none"
      fi
      [[ -n "$only" && ",$only," != *",$name,"* ]] && continue
      [[ ",$skip," == *",$name,"* ]] && continue
      if [[ ",$latest_for," == *",$name,"* ]]; then
        target="$(component_upstream_latest "$name")"
      else
        target="$(call_fn "$name" target)"
      fi
      [[ "$installed" != "$target" ]] && printf '%s %s %s\n' "$name" "$installed" "$target"
    done
  )
}

# --component-latest: opt one component out of versions.lock.
component_upstream_latest() {
  case "$1" in
    open-webui) curl -fsSL https://pypi.org/pypi/open-webui/json | jq -r .info.version ;;
    cloudcli) curl -fsSL https://registry.npmjs.org/@cloudcli-ai/cloudcli/latest | jq -r .version ;;
    claude-code) curl -fsSL https://registry.npmjs.org/@anthropic-ai/claude-code/latest | jq -r .version ;;
    code-server) curl -fsSL https://registry.npmjs.org/code-server/latest | jq -r .version ;;
    ollama) curl -fsSL https://api.github.com/repos/ollama/ollama/releases/latest | jq -r '.tag_name | ltrimstr("v")' ;;
    cliproxyapi) curl -fsSL https://api.github.com/repos/router-for-me/CLIProxyAPI/releases/latest | jq -r '.tag_name | ltrimstr("v")' ;;
    mcpo) curl -fsSL https://pypi.org/pypi/mcp-proxy/json | jq -r .info.version ;;
    caddy) curl -fsSL https://api.github.com/repos/caddyserver/caddy/releases/latest | jq -r '.tag_name | ltrimstr("v")' ;;
    *) die "--component-latest is not supported for $1" ;;
  esac
}

backup_component_data() {
  local name="$1" dest="$2" path
  has_fn "$name" data || return 0
  mkdir -p "$dest"
  local -a paths=()
  while IFS= read -r path; do
    [[ -e "$path" ]] && paths+=("$path")
  done < <(call_fn "$name" data)
  [[ ${#paths[@]} -eq 0 ]] && return 0
  tar -czf "$dest/$name.tar.gz" -P "${paths[@]}"
}

restore_component_data() {
  local name="$1" dest="$2"
  [[ -f "$dest/$name.tar.gz" ]] && tar -xzf "$dest/$name.tar.gz" -P
  return 0
}

restart_component() {
  local name="$1"
  has_fn "$name" unit || return 0
  systemctl restart "$(call_fn "$name" unit)"
}

# Health check with a deadline; verify functions already poll their URL.
healthy_within() {
  local name="$1" deadline=$((SECONDS + UPDATE_HEALTH_TIMEOUT))
  until call_fn "$name" verify >/dev/null 2>&1; do
    if [[ $SECONDS -ge $deadline ]]; then
      return 1
    fi
    sleep 3
  done
  return 0
}

rollback_component() {
  local name="$1" to="${2:-}" backup_dir="${3:-}"
  local previous="${to:-$(state_get "$name" previous_version)}"
  [[ -n "$previous" ]] || die "no previous version recorded for $name" "pass --to <version>"
  log_warn "[$name] rolling back to $previous"
  if [[ "$name" == "claude-code" ]]; then
    call_fn claude-code install "$previous"
  else
    [[ -d "$(version_dir "$name" "$previous")" ]] || die "$name $previous is not on disk" "list: ls $THOTH_PREFIX/$name"
    flip_current "$name" "$previous"
  fi
  [[ -n "$backup_dir" ]] && restore_component_data "$name" "$backup_dir"
  restart_component "$name"
  healthy_within "$name" || log_err "[$name] still unhealthy after rollback; see journalctl -u thoth-$name"
}

write_update_status() {
  local outcome="$1" detail="$2"
  mkdir -p "$THOTH_VAR/hub"
  jq -n --arg run "$(date '+%Y-%m-%d %H:%M')" --arg outcome "$outcome" --arg detail "$detail" \
    '{last_run: $run, last_outcome: $outcome, detail: $detail}' > "$THOTH_VAR/hub/updates.json"
}

update_notify() {
  [[ -x "$THOTH_ADMIN" ]] && "$THOTH_ADMIN" event "$@" >/dev/null 2>&1 || true
}

cmd_update() {
  local mode="apply" only="" skip="" to="" yes=0 models=0 latest_for="" schedule="" auto_apply=0
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --check) mode="check"; shift ;;
      --dry-run) mode="dry-run"; shift ;;
      --only) only="$2"; shift 2 ;;
      --skip) skip="$2"; shift 2 ;;
      --to) to="$2"; shift 2 ;;
      --yes|-y) yes=1; shift ;;
      --models) models=1; shift ;;
      --component-latest) latest_for="${latest_for:+$latest_for,}$2"; shift 2 ;;
      --schedule) schedule="$2"; shift 2 ;;
      --auto-apply) auto_apply=1; shift ;;
      --unschedule) schedule="off"; shift ;;
      *) die "unknown update option: $1" "see: thoth --help" ;;
    esac
  done

  if [[ -n "$schedule" ]]; then
    update_schedule "$schedule" "$auto_apply"
    return
  fi
  if [[ "$models" == "1" ]]; then
    update_models
    return
  fi

  local tag new_home
  tag="${to:-$(latest_release_tag)}"
  [[ -n "$tag" && "$tag" != "null" ]] || die "could not find a thoth release" "check network access to api.github.com"
  if [[ "$tag" == "$THOTH_VERSION" ]]; then
    new_home="$THOTH_HOME"
  else
    fetch_release "$tag"
    new_home="$THOTH_APP_DIR/$tag"
  fi

  local -a plan
  mapfile -t plan < <(update_plan "$new_home" "$only" "$skip" "$latest_for")

  echo "thoth $THOTH_VERSION -> $tag"
  if [[ ${#plan[@]} -eq 0 ]]; then
    echo "Every component is already at the version $tag pins."
    [[ "$mode" == "check" ]] && update_notify update.checked "release=$tag" "changes=0"
    return 0
  fi

  local line name from target
  printf '%-16s %-16s %-16s %s\n' COMPONENT INSTALLED TARGET CHANGELOG
  for line in "${plan[@]}"; do
    read -r name from target <<< "$line"
    printf '%-16s %-16s %-16s %s\n' "$name" "$from" "$target" "$(changelog_url "$name" "$target")"
  done

  if [[ "$mode" == "check" ]]; then
    update_notify update.available "release=$tag" "changes=${#plan[@]}"
    return 0
  fi

  if [[ "$mode" == "dry-run" ]]; then
    echo
    echo "Would do, in order (stops at the first failure):"
    for line in "${plan[@]}"; do
      read -r name from target <<< "$line"
      echo "- $name: download $target beside $from; back up its config/data; flip current; restart;"
      echo "    health check (${UPDATE_HEALTH_TIMEOUT}s, auto-rollback on failure). Downtime: ${UPDATE_DOWNTIME[$name]:-none}"
    done
    echo "- re-render gateway config, routes and hub"
    return 0
  fi

  if [[ "$yes" != "1" ]]; then
    read -r -p "Apply ${#plan[@]} update(s)? [y/N] " answer
    [[ "$answer" == [yY]* ]] || { echo "Cancelled."; return 1; }
  fi
  apply_update "$tag" "$new_home" "${plan[@]}"
}

changelog_url() {
  case "$1" in
    ollama) echo "https://github.com/ollama/ollama/releases/tag/v$2" ;;
    cliproxyapi) echo "https://github.com/router-for-me/CLIProxyAPI/releases/tag/v$2" ;;
    code-server) echo "https://github.com/coder/code-server/releases/tag/v$2" ;;
    open-webui) echo "https://github.com/open-webui/open-webui/releases/tag/v$2" ;;
    claude-code) echo "https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md" ;;
    router|base|toolchains) echo "https://github.com/${THOTH_REPO}/releases/tag/$2" ;;
    *) echo "-" ;;
  esac
}

# A release can change a component's settings without changing its version
# (code-server's HTTPS, Claude Code's settings.json, the extension settings).
# Components that were not updated above still get their configure step, so
# those changes land. A failure here is reported but rolls nothing back: the
# component's version did not change.
reconfigure_unchanged() {
  local updated=" " line name
  for line in "$@"; do
    read -r name _ <<< "$line"
    updated+="$name "
  done
  for name in "${COMPONENT_ORDER[@]}"; do
    [[ -n "$(state_get "$name" version)" ]] || continue
    [[ "$updated" == *" $name "* ]] && continue
    log_info "[$name] applying this release's settings"
    if ! ( call_fn "$name" configure ) || ! healthy_within "$name"; then
      log_warn "[$name] settings from $THOTH_VERSION did not apply cleanly; see: journalctl -u thoth-$name -n 100"
    fi
  done
}

apply_update() {
  local tag="$1" new_home="$2"
  shift 2
  local previous_app backup_dir line name from target
  previous_app="$(current_version app || true)"
  backup_dir="$THOTH_VAR/backups/update-$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$backup_dir"

  # Switch the app first so new templates and component scripts are used.
  if [[ "$new_home" != "$THOTH_HOME" ]]; then
    flip_current app "$tag"
    THOTH_HOME="$new_home"
    THOTH_VERSION="$tag"
  fi
  load_versions "$THOTH_HOME/versions.lock"
  # shellcheck source=components.sh
  source "$THOTH_HOME/lib/components.sh"
  load_components

  for line in "$@"; do
    read -r name from target <<< "$line"
    log_info "[$name] updating $from -> $target"
    backup_component_data "$name" "$backup_dir"
    if call_fn "$name" install "$target" && call_fn "$name" configure && healthy_within "$name"; then
      state_set "$name" version "$target"
      [[ "$from" == "none" ]] || state_set "$name" previous_version "$from"
      log_ok "[$name] now at $target"
      continue
    fi
    if [[ "$from" == "none" ]]; then
      # Nothing to roll back to; leave it for `thoth install --components $name`.
      log_warn "[$name] new in $tag but did not come up; see: journalctl -u thoth-$name -n 100"
      continue
    fi
    log_err "[$name] failed its health check after the update"
    rollback_component "$name" "$from" "$backup_dir"
    if [[ -n "$previous_app" && "$previous_app" != "$tag" ]]; then
      flip_current app "$previous_app"
    fi
    write_update_status "rolled back" "$name $target failed; restored $from; later components untouched"
    update_notify update.rolled_back "release=$tag" "component=$name" "failed_version=$target" "restored=$from"
    die "update stopped at $name; it was rolled back to $from" "see: journalctl -u thoth-$name -n 100"
  done

  reconfigure_unchanged "$@"
  install_unit_dropins
  "$THOTH_ADMIN" render >/dev/null || true
  write_update_status "succeeded" "release $tag"
  update_notify update.succeeded "release=$tag"
  log_ok "update to $tag finished"
}

# Re-pulls the pinned model tag and re-runs the context fit check. The old
# coordinator stays loaded until the new one passes.
update_models() {
  load_versions
  load_components
  log_info "re-pulling $(ollama_base_model) and re-running the context fit check"
  comp_ollama_configure
  comp_ollama_verify || die "the coordinator failed after the model update"
  log_ok "coordinator model refreshed ($(state_get ollama context))"
}

update_schedule() {
  local schedule="$1" auto_apply="$2"
  if [[ "$schedule" == "off" ]]; then
    systemctl disable --now thoth-update.timer 2>/dev/null || true
    rm -f "$THOTH_SYSTEMD_DIR"/thoth-update.{service,timer}
    systemctl daemon-reload
    log_ok "scheduled update checks removed"
    return
  fi
  [[ "$schedule" == "weekly" ]] || die "--schedule supports: weekly"
  local action="--check"
  [[ "$auto_apply" == "1" ]] && action="--yes"
  UPDATE_ARGS="$action" install_unit thoth-update.service UPDATE_ARGS
  install_unit thoth-update.timer
  systemctl enable --now thoth-update.timer
  if [[ "$auto_apply" == "1" ]]; then
    log_ok "weekly update scheduled (Sunday 04:00); it applies updates automatically"
  else
    log_ok "weekly update check scheduled (Sunday 04:00); results go to the webhook"
  fi
}

cmd_rollback() {
  local target="${1:?usage: thoth rollback <service|all> [--to <version>]}" to=""
  shift
  [[ "${1:-}" == "--to" ]] && to="${2:?--to needs a version}"
  load_versions
  load_components
  local name
  if [[ "$target" == "all" ]]; then
    [[ -n "$to" ]] && die "--to cannot be combined with 'all'"
    for name in "${COMPONENT_ORDER[@]}"; do
      [[ -n "$(state_get "$name" previous_version)" ]] && rollback_component "$name"
    done
  else
    has_fn "$target" install || die "unknown service: $target"
    rollback_component "$target" "$to"
  fi
  "$THOTH_ADMIN" render >/dev/null || true
}
