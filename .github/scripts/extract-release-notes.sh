#!/usr/bin/env bash
# Reads the newest CHANGELOG section and writes its notes for a GitHub Release.
#
# The newest section is either a stamped version header like "## [26.12.120200]"
# or "## [Unreleased]". A stamped header wins so a release can be pinned on dev
# before merging; otherwise the version comes from the current UTC time.
#
# Usage: extract-release-notes.sh CHANGELOG.md OUTPUT_NOTES_FILE
# Sets the GitHub Actions outputs "version" and "skip".
set -euo pipefail

changelog_file="$1"
notes_file="$2"
github_output="${GITHUB_OUTPUT:-/dev/stdout}"

newest_header="$(grep -m1 -E '^## \[' "$changelog_file" || true)"
if [[ -z "$newest_header" ]]; then
  echo "No '## [...]' section found in $changelog_file; skipping release."
  echo "skip=true" >> "$github_output"
  exit 0
fi

header_label="$(sed -E 's/^## \[([^]]+)\].*/\1/' <<< "$newest_header")"

if [[ "$header_label" =~ ^[0-9]{2}\.[0-9]{2}\.[0-9]{6}$ ]]; then
  version="$header_label"
else
  version="$(date -u +%y.%m.%d%H%M)"
fi

# Copy the lines between the newest header and the next "## [" header,
# dropping NEW/IMPROVED/FIXED subsections that have no entries.
awk -v header="$newest_header" '
  $0 == header { inside = 1; next }
  inside && /^## \[/ { exit }
  inside && /^### / { pending_heading = $0; next }
  inside && /^[[:space:]]*$/ { next }
  inside {
    if (pending_heading != "") {
      if (printed_any) print ""
      print pending_heading
      pending_heading = ""
    }
    print
    printed_any = 1
  }
' "$changelog_file" > "$notes_file"

if [[ ! -s "$notes_file" ]]; then
  echo "Newest section ($header_label) has no entries; skipping release."
  echo "skip=true" >> "$github_output"
  exit 0
fi

echo "Release $version notes:"
cat "$notes_file"
echo "version=$version" >> "$github_output"
echo "skip=false" >> "$github_output"
