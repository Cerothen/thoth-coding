#!/usr/bin/env bash
# Claude Code PreToolUse hook: the local coordinator plans and delegates; file
# changes are the sub-agents' job. A small local model often ignores that rule
# in CLAUDE.md, so file edits in the main session are refused with a reason
# that tells it which sub-agent to call. Sub-agents (agent_id set) edit freely.
#
# Off when the main session runs another model (ANTHROPIC_MODEL), or with
# THOTH_COORDINATOR_MAY_EDIT=1 (in ~/.claude/settings.json "env", or the shell).
set -euo pipefail

command -v jq >/dev/null 2>&1 || exit 0
[[ "${THOTH_COORDINATOR_MAY_EDIT:-0}" == "1" ]] && exit 0
[[ "${ANTHROPIC_MODEL:-thoth-coordinator}" == "thoth-coordinator" ]] || exit 0

payload="$(cat)"
[[ -z "$(printf '%s' "$payload" | jq -r '.agent_id // empty')" ]] || exit 0

tool="$(printf '%s' "$payload" | jq -r '.tool_name // empty')"
command_text="$(printf '%s' "$payload" | jq -r '.tool_input.command // empty')"

deny() {
  jq -n --arg r "$1" '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny", permissionDecisionReason: $r}}'
  exit 0
}

reason="You are the coordinator: do not change files yourself. Call the Agent tool with subagent_type single-file-coder (one file) or multi-file-architect (several files), and give it the file paths, what to change and how to check it."

case "$tool" in
  Edit|Write|MultiEdit|NotebookEdit)
    deny "$reason"
    ;;
  Bash)
    # In-place edits and redirections into files (not /dev/null or 2>&1).
    if printf '%s' "$command_text" | grep -qP '\b(sed|perl)\s+(-\w*\s+)*-\w*i|\btee\b|(^|[^0-9&<>])>>?\s*(?!/dev/|&)[^\s|;&]'; then
      deny "$reason (This command writes to a file.)"
    fi
    ;;
esac
exit 0
