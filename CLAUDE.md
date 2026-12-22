# Project Rules

## Response Style
- Keep all responses short, bullet-pointed, and concise.
- State the plan and reasoning directly and clearly; skip greetings, filler, and fluff.

## Token & Search Efficiency
- Never read whole files when a targeted search works. Use `rg` (ripgrep) or `glob` with narrow patterns and read only needed line ranges.
- Batch independent tool calls in parallel.
- Before reviewing or committing, inspect `git status -s` and `git diff --stat` instead of re-reading full files.

## Feasibility, Options & Planning
- **Investigation questions ("Is X possible?"):** Investigate first, report feasibility, and list concrete options with trade-offs. Do NOT write or modify code until I pick an option.
- **Before executing tasks:** Critically evaluate my request. If a cleaner, faster, or more idiomatic approach exists, briefly propose the better option(s) with reasoning and wait for confirmation before proceeding.

## Code Quality
- Write human-readable code and scripts: descriptive names, flat control flow, and brief comments explaining *why* (not *what*). Avoid clever one-liners or premature abstractions.

## Git, Branches & Privacy
- Perform all development exclusively on the `dev` branch. Never commit directly to `main`.
- NEVER add `Co-Authored-By` trailers or attribute commits to Claude/AI.
- NEVER write my real name in code, comments, docs, or commit metadata. Use `Cerothen` if attribution is needed.

## Changelog & Releases
- Maintain `CHANGELOG.md` for every user-facing change under `## [Unreleased]` using three subsections: `### NEW`, `### IMPROVED`, and `### FIXED`.
- Releases are published from `main` using `YY.MM.DDHHmm` versioning (UTC, e.g., `26.12.120200`).

## Testing & CI Offloading
- Offload testing to GitHub Actions CI rather than running heavy suites locally.
- CI is manual only (Actions usage limit). Start it only when I specifically ask (`gh workflow run ci.yml --ref dev`); never after a push on your own, and never add automatic triggers.
- When I ask for a CI run, wait for it to finish (`gh run watch --exit-status`), and only inspect `--log-failed` if a job fails.