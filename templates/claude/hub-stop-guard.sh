#!/usr/bin/env bash
# Claude Code hook (PreToolUse on every tool, and UserPromptSubmit): the Thoth
# Hub's Stop buttons. The Hub writes a flag in /var/lib/thoth/claude-stop:
#   <session>          stop the whole turn (Claude Code ends it)
#   <session>.<agent>  stop one sub-agent: its next tool call is refused and it
#                      is told to report back, so its result still merges.
# A flag counts only when it is newer than the session's latest prompt, so the
# next prompt after a stop runs normally.
set -euo pipefail

command -v jq >/dev/null 2>&1 || exit 0
payload="$(cat)"
event="$(printf '%s' "$payload" | jq -r '.hook_event_name // empty')"
session="$(printf '%s' "$payload" | jq -r '.session_id // empty')"
agent="$(printf '%s' "$payload" | jq -r '.agent_id // empty')"
[[ "$session" =~ ^[A-Za-z0-9_-]+$ ]] || exit 0

flags="${THOTH_STOP_DIR:-/var/lib/thoth/claude-stop}"
markers="$HOME/.cache/thoth/prompts"
marker="$markers/$session"

if [[ "$event" == "UserPromptSubmit" ]]; then
  mkdir -p "$markers" && touch "$marker"
  exit 0
fi

# True when the flag exists and was set after the latest prompt.
flag_counts() {
  [[ -f "$1" ]] || return 1
  [[ ! -f "$marker" || "$1" -nt "$marker" ]]
}

if [[ "$agent" =~ ^[A-Za-z0-9_-]+$ ]] && flag_counts "$flags/$session.$agent"; then
  jq -n '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny",
    permissionDecisionReason: "The user stopped this sub-agent from the Thoth Hub. Do not call any more tools. Reply now with what you have done so far and what is left undone."}}'
  exit 0
fi

if flag_counts "$flags/$session"; then
  jq -n '{continue: false, stopReason: "Stopped from the Thoth Hub",
    hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny",
    permissionDecisionReason: "The user stopped this session from the Thoth Hub."}}'
fi
exit 0
