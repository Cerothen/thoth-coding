#!/usr/bin/env bash
# A virtual screen for the Playwright MCP's browser, watchable from the Hub.
# Xvfb draws display :99; x11vnc serves it on 127.0.0.1:5900 only; the router
# relays it to noVNC in the Hub for signed-in users. The browser runs headed
# there instead of headless, so you can watch (and take over) what it does.

BROWSER_VIEW_DISPLAY=":99"

comp_browser_view_target() { printf '%s' "$THOTH_VERSION"; }
comp_browser_view_unit() { printf 'thoth-xvfb'; }

comp_browser_view_install() {
  ensure_apt_pkgs xvfb x11vnc
  # The browser build must match the Playwright inside the pinned MCP server.
  local playwright
  playwright="$(npm view "@playwright/mcp@${PLAYWRIGHT_MCP_VERSION}" dependencies.playwright 2>/dev/null || true)"
  playwright="${playwright:-latest}"
  run_step npx -y "playwright@${playwright}" install-deps chromium >/dev/null \
    || log_warn "[browser-view] playwright install-deps failed; the browser may miss libraries"
  run_as "$DEV_USER" bash -lc "npx -y playwright@${playwright} install chromium" >/dev/null \
    || log_warn "[browser-view] chromium download failed; re-run thoth install to retry"
  # The same Playwright as a library, for the Gemini Web browser sign-in
  # (templates/gemini-browser/cookies.mjs); it uses the browser installed above.
  run_step mkdir -p "$THOTH_PREFIX/browser-view/playwright"
  PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 run_step npm install --prefix "$THOTH_PREFIX/browser-view/playwright" \
    --no-fund --no-audit --omit=dev "playwright@${playwright}" >/dev/null \
    || log_warn "[browser-view] Playwright library install failed; Gemini browser sign-in will not work"
}

comp_browser_view_configure() {
  DEV_USER="$DEV_USER" DISPLAY_NUM="$BROWSER_VIEW_DISPLAY" install_unit thoth-xvfb.service DEV_USER DISPLAY_NUM
  DEV_USER="$DEV_USER" DISPLAY_NUM="$BROWSER_VIEW_DISPLAY" DISPLAY_NUMBER="${BROWSER_VIEW_DISPLAY#:}" \
    install_unit thoth-x11vnc.service DEV_USER DISPLAY_NUM DISPLAY_NUMBER
  # Clear an earlier crash loop's start limit, or systemd refuses the restart.
  run_step systemctl reset-failed thoth-xvfb thoth-x11vnc 2>/dev/null || true
  enable_and_restart thoth-xvfb
  # Restarting Xvfb already restarts x11vnc (Requires=); a second restart
  # would kill that start half way, so only make sure it runs.
  run_step systemctl enable thoth-x11vnc >/dev/null 2>&1 || true
  run_step systemctl start thoth-x11vnc
}

comp_browser_view_verify() {
  local tries=0
  until port_in_use 5900; do
    tries=$((tries + 1))
    [[ "$tries" -ge 30 ]] && return 1
    sleep 1
  done
}
