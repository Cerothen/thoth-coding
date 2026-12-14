#!/usr/bin/env bash
# Claude Code PreToolUse hook for Playwright browsers that accept untrusted
# certificates (an MCP server started with --ignore-https-errors):
#  - a site given by hostname: ask the user first;
#  - a site given by IP address (lab gear, self-signed by nature): allowed.
# Browsers that check certificates are left to the normal permission flow.
set -euo pipefail

command -v jq >/dev/null 2>&1 || exit 0

payload="$(cat)"
tool="$(printf '%s' "$payload" | jq -r '.tool_name // empty')"
url="$(printf '%s' "$payload" | jq -r '.tool_input.url // empty')"

# Tool names look like mcp__<server>__browser_navigate.
server="${tool#mcp__}"
server="${server%__browser_*}"
[[ -n "$server" && "$server" != "$tool" ]] || exit 0

# Only servers that skip certificate checks.
config="${HOME}/.claude.json"
[[ -f "$config" ]] || exit 0
jq -e --arg s "$server" '(.mcpServers[$s].args // []) | index("--ignore-https-errors")' "$config" >/dev/null 2>&1 || exit 0

# browser_tabs without a URL (list, select, close) opens no site.
[[ -n "$url" ]] || exit 0

decide() {
  jq -n --arg d "$1" --arg r "$2" \
    '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: $d, permissionDecisionReason: $r}}'
}

# Host part: drop the scheme, any user:password@, the path, query and fragment.
host="${url#*://}"
host="${host%%[/?#]*}"
host="${host##*@}"

ipv4='^([0-9]{1,3}\.){3}[0-9]{1,3}(:[0-9]+)?$'
ipv6='^\[[0-9A-Fa-f:.]+\](:[0-9]+)?$'
if [[ "$host" =~ $ipv4 || "$host" =~ $ipv6 ]]; then
  decide allow "IP address: untrusted certificates are allowed without asking"
else
  decide ask "$server skips HTTPS certificate checks. Open $host?"
fi
