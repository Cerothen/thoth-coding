#!/usr/bin/env bash
# Claude Code PreToolUse Bash guard: no main pushes, no force-push, no staged secrets, no root wipes.
set -euo pipefail

if ! command -v jq >/dev/null 2>&1; then
  exit 0
fi

payload="$(cat)"
cmd="$(printf '%s' "$payload" | jq -r '.tool_input.command // empty')"

if [[ -z "$cmd" ]]; then
  exit 0
fi

# 1. Block direct push or force-push to main/master unless overridden explicitly
if printf '%s' "$cmd" | grep -qiE '\bgit\s+push\b.*\b(main|master)\b'; then
  echo "Blocked by policy: Pushing directly to main/master is disallowed. Work on and push to 'dev' unless explicitly instructed." >&2
  exit 2
fi

if printf '%s' "$cmd" | grep -qiE '\bgit\s+push\b.*(--force|-f)\b'; then
  echo "Blocked by policy: Force-push requires explicit user execution/confirmation." >&2
  exit 2
fi

# 2. Block commits while checked out directly on main/master
if printf '%s' "$cmd" | grep -qiE '\bgit\s+commit\b'; then
  branch="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
  if [[ "$branch" == "main" || "$branch" == "master" ]]; then
    echo "Blocked by policy: Currently on '$branch'. Switch to 'dev' before committing." >&2
    exit 2
  fi

  # Scan staged diff for obvious private keys or provider tokens
  staged_diff="$(git diff --cached 2>/dev/null || true)"
  if printf '%s' "$staged_diff" | grep -qE '(sk-(ant|proj|or|live)-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|BEGIN (RSA|OPENSSH|EC) PRIVATE KEY)'; then
    echo "Blocked by policy: Potential secret/API key detected in staged diff. Remove secret before committing." >&2
    exit 2
  fi
fi

# 3. Block blatantly destructive root wipes
if printf '%s' "$cmd" | grep -qE 'rm\s+(-[a-zA-Z]*r[a-zA-Z]*f|-[a-zA-Z]*f[a-zA-Z]*r)\s+(/(\s|$)|/\*)'; then
  echo "Blocked by policy: Destructive root filesystem delete blocked." >&2
  exit 2
fi

exit 0
