"""Small pages that sign the browser in to an app and then open it.

The CLIProxyAPI panel and CloudCLI keep their login in localStorage, which
only a page on the same address can write. Caddy serves these pages there,
after its Hub check (components/caddy.sh). If an update of an app changes how
it stores its login, the app just shows its own sign-in form again.
"""

from __future__ import annotations

import json

# The panel sends this instead of the management key; Caddy swaps in the real
# one for people signed in to the Hub, so the key never reaches a browser.
# The same text is in components/caddy.sh.
PANEL_PLACEHOLDER_KEY = "signed-in-by-thoth-hub"

_PANEL_SCRIPT = """
// The panel stores its login scrambled with this key (its "secure storage", v2).
const key = new TextEncoder().encode("cli-proxy-api-webui::secure-storage|" + location.host);
const login = {state: {apiBase: location.origin, managementKey: PLACEHOLDER, rememberPassword: true}, version: 0};
const bytes = new TextEncoder().encode(JSON.stringify(login)).map((b, i) => b ^ key[i % key.length]);
localStorage.setItem("cli-proxy-auth", "enc::v2::" + btoa(String.fromCharCode(...bytes)));
localStorage.setItem("isLoggedIn", "true");
location.replace("/proxy/management.html");
"""

_CLOUDCLI_SCRIPT = """
const token = TOKEN;
if (token) localStorage.setItem("auth-token", token);
location.replace(NEXT);
"""


def _page(script: str) -> str:
    return ('<!DOCTYPE html><meta charset="utf-8"><title>Signing in</title><p>Signing in…</p>'
            f"<script>{script}</script>")


def _js(value: str) -> str:
    """A JavaScript string that can't end the script element."""
    return json.dumps(value).replace("<", "\\u003c")


def panel_page() -> str:
    return _page(_PANEL_SCRIPT.replace("PLACEHOLDER", _js(PANEL_PLACEHOLDER_KEY)))


def cloudcli_page(token: str, next_page: str) -> str:
    return _page(_CLOUDCLI_SCRIPT.replace("NEXT", _js(next_page or "/")).replace("TOKEN", _js(token)))
