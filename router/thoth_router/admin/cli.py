"""thoth-admin command line. bin/thoth forwards `provider`, `notify`, `key`,
`hub`, `credcheck` and `render` here."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import secrets as pysecrets
import select
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import yaml

from .. import hubconfig
from . import credcheck, discover, notify
from .paths import Paths, read_env_file, write_private
from .render import build_routes, render_all, upstream_model
from .store import (AdminError, Provider, backup, find, latest_backup, load_catalog, load_providers,
                    plan_models, provider_offers, save_providers)

CLIPROXY_BIN = "/opt/thoth/cliproxyapi/current/cli-proxy-api"


def _print_table(rows: list[list[str]], header: list[str]) -> None:
    widths = [max(len(str(r[i])) for r in [header, *rows]) for i in range(len(header))]
    for row in [header, *rows]:
        print("  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(row)))


# ---------- login flows ----------

def _oauth_login(paths: Paths, spec: dict[str, Any], unattended: bool) -> list[str]:
    """Runs CLIProxyAPI's login flow and returns the auth files it created."""
    before = set(os.listdir(paths.cliproxy_auth_dir)) if paths.cliproxy_auth_dir.exists() else set()
    flag = spec["cliproxy"]["login_flag"]
    device_flow = bool(spec["cliproxy"].get("device_flow"))
    if device_flow:
        print(f"Starting {spec['label']} login. Open the printed link in any browser and enter the code shown.")
    else:
        print(f"Starting {spec['label']} login. Open the printed link in your browser.")
    command = ["runuser", "-u", "thoth-cliproxyapi", "--", CLIPROXY_BIN,
               "-config", str(paths.cliproxy_config), flag, "-no-browser"]
    # The login waits for the browser to come back to a localhost callback,
    # which can't load on a headless LXC. Pasting that address here delivers it.
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL)
    if not unattended and sys.stdin.isatty() and not device_flow:
        print("When the browser ends on a localhost page that fails to load, copy its full")
        print("address from the address bar, paste it here and press Enter.")
        while process.poll() is None:
            ready, _, _ = select.select([sys.stdin], [], [], 0.5)
            if not ready:
                continue
            line = sys.stdin.readline()
            if not line:
                break
            if line.strip():
                print(deliver_callback(line.strip()), flush=True)
    process.wait()
    if process.returncode != 0:
        raise AdminError(f"login exited with code {process.returncode}", "re-run it, or check the CLIProxyAPI docs for this provider")
    created = _new_credential_files(paths.cliproxy_auth_dir, before)
    if not created:
        raise AdminError("login finished but no new credential file appeared",
                         f"check {paths.cliproxy_auth_dir}; if the account was already logged in, remove it first")
    return created


def _new_credential_files(auth_dir: Path, before: set[str], wait_seconds: float = 5.0) -> list[str]:
    """New *.json files the login wrote, once they hold JSON: a login can leave
    a lock or temporary file beside the credential, or finish writing a moment late."""
    deadline = time.monotonic() + wait_seconds
    while True:
        created, pending = [], False
        for name in sorted(set(os.listdir(auth_dir)) - before):
            if not name.endswith(".json"):
                continue
            try:
                if isinstance(json.loads((auth_dir / name).read_text()), dict):
                    created.append(name)
                    continue
            except (OSError, ValueError):
                pass
            pending = True
        if not pending or time.monotonic() >= deadline:
            return created
        time.sleep(0.5)


def deliver_callback(pasted: str) -> str:
    """Replays a pasted http://localhost:<port>/... callback address against the waiting login."""
    url = urlsplit(pasted)
    if url.scheme not in ("http", "https") or url.hostname not in ("localhost", "127.0.0.1") or not url.port:
        return "That isn't the localhost callback address. Paste the full address from the browser's address bar."
    target = f"http://127.0.0.1:{url.port}{url.path or '/'}" + (f"?{url.query}" if url.query else "")
    try:
        response = httpx.get(target, timeout=15)
    except httpx.HTTPError as exc:
        return f"Could not reach the login's callback ({type(exc).__name__}). Is the login still waiting?"
    return f"Callback delivered (HTTP {response.status_code}); finishing the login..."


def _store_api_key(paths: Paths, name: str, key_file: str | None) -> None:
    if key_file:
        key = open(key_file).read().strip()
    elif sys.stdin.isatty():
        key = getpass.getpass(f"API key for {name}: ").strip()
    else:
        raise AdminError("no API key given", "pass --api-key-file <path>")
    if not key:
        raise AdminError("empty API key")
    write_private(paths.credentials_dir / f"{name}.key", key + "\n")


def cookie_header_from(raw: str) -> str:
    """Turns what the person pasted or exported into one Cookie header.

    Accepts the Cookie request header (with or without "Cookie:"), a browser
    extension's JSON export ([{name, value, domain}, ...]) or a JSON object
    of name -> value. Since late 2026 Google refuses sessions that carry only
    __Secure-1PSID/__Secure-1PSIDTS, so the whole header is kept.
    """
    text = raw.strip()
    pairs: list[tuple[str, str]] = []
    if text.startswith(("[", "{")):
        data = json.loads(text)
        if isinstance(data, dict) and isinstance(data.get("cookies"), str):
            return cookie_header_from(data["cookies"])
        if isinstance(data, list):
            pairs = [(c.get("name", ""), c.get("value", "")) for c in data
                     if "google." in str(c.get("domain", "google.com"))]
        else:
            legacy = {"secure_1psid": "__Secure-1PSID", "secure_1psidts": "__Secure-1PSIDTS"}
            pairs = [(legacy.get(k, k), str(v)) for k, v in data.items() if k != "imported_at" and v]
        text = "; ".join(f"{name}={value}" for name, value in pairs if name)
    if text.lower().startswith("cookie:"):
        text = text[len("cookie:"):].strip()
    return " ".join(text.split())


def _store_cookies(paths: Paths, name: str, cookie_file: str | None) -> None:
    """Stores the Cookie header of a signed-in gemini.google.com request."""
    if cookie_file:
        header = cookie_header_from(open(cookie_file).read())
    elif sys.stdin.isatty():
        print("While signed in to gemini.google.com, open DevTools > Network, reload, click the first")
        print("request to gemini.google.com and copy the value of its 'cookie' request header.")
        print("Pasting is hidden; the length is shown afterwards.")
        header = ""
        while "__Secure-1PSID=" not in header:
            header = cookie_header_from(getpass.getpass("Cookie header: "))
            if "__Secure-1PSID=" not in header:
                print(f"  received {len(header)} characters, but no __Secure-1PSID; copy the whole header again")
        print(f"  received {len(header)} characters")
    else:
        raise AdminError("no cookies given", "pass --cookie-file <path> (the Cookie header, or a JSON cookie export)")
    if "__Secure-1PSID=" not in header:
        raise AdminError("the cookies must include __Secure-1PSID",
                         "copy the whole 'cookie' request header from a signed-in gemini.google.com tab")
    payload = {"cookies": header, "imported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    write_private(paths.credentials_dir / f"{name}.cookies.json", json.dumps(payload))


def _login(paths: Paths, provider: Provider, spec: dict[str, Any], args: argparse.Namespace) -> None:
    auth = spec["auth"]
    if auth == "oauth":
        provider.auth_files = _oauth_login(paths, spec, args.yes)
    elif auth == "cookie":
        _store_cookies(paths, provider.name, getattr(args, "cookie_file", None))
    else:
        _store_api_key(paths, provider.name, getattr(args, "api_key_file", None))


def _apply(paths: Paths, reason: str) -> None:
    render_all(paths)
    print(f"Updated gateway, routes and hub ({reason}). Undo with: thoth provider undo")


def _orphaned_aliases(paths: Paths, providers: list[Provider]) -> list[str]:
    """Aliases that had targets before and would have none after the change."""
    catalog = load_catalog(paths)
    aliases_spec = yaml.safe_load(paths.aliases_file.read_text()) or {}
    before = build_routes(load_providers(paths), catalog, aliases_spec)["aliases"]
    after = build_routes(providers, catalog, aliases_spec)["aliases"]
    return [name for name, spec in after.items() if not spec["targets"] and before[name]["targets"]]


# ---------- provider commands ----------

def cmd_catalog(paths: Paths, args) -> None:
    rows = [[t, s["auth"], str(s["default_tier"]), ",".join(s.get("plans", {})), s["label"]]
            for t, s in load_catalog(paths).items()]
    _print_table(rows, ["TYPE", "AUTH", "TIER", "PLANS", "DESCRIPTION"])


def cmd_list(paths: Paths, args) -> None:
    status_file = paths.hub_dir / "credentials.json"
    status = {}
    if status_file.exists():
        status = {r["name"]: r for r in json.loads(status_file.read_text()).get("providers", [])}
    rows = []
    for p in load_providers(paths):
        s = status.get(p.name, {})
        rows.append([p.name, p.type, p.plan, str(p.tier), str(p.weight), "yes" if p.enabled else "no",
                     s.get("state", "unchecked"), s.get("expires_at") or s.get("cookie_age") or "",
                     (s.get("last_error") or "")[:60]])
    if not rows:
        print("No providers. The base install runs on Ollama alone. Add one: thoth provider add <type>")
        return
    _print_table(rows, ["NAME", "TYPE", "PLAN", "TIER", "WEIGHT", "ENABLED", "STATE", "EXPIRES", "LAST ERROR"])


def cmd_add(paths: Paths, args) -> None:
    catalog = load_catalog(paths)
    if args.type not in catalog:
        raise AdminError(f"unknown provider type '{args.type}'", "see: thoth provider catalog")
    spec = catalog[args.type]
    providers = load_providers(paths)
    name = args.name or args.type
    if any(p.name == name for p in providers):
        raise AdminError(f"a provider named '{name}' already exists", "pass --name to add another account of this type")
    plan = args.plan or spec.get("default_plan")
    if plan not in (spec.get("plans") or {}):
        raise AdminError(f"unknown plan '{plan}' for {args.type}", f"choose one of: {', '.join(spec.get('plans', {}))}")
    models = [m for m in (args.models or "").split(",") if m]
    if args.type == "openai-compatible" and not args.base_url:
        raise AdminError("openai-compatible needs --base-url")

    provider = Provider(
        name=name, type=args.type, plan=plan, tier=args.tier or spec["default_tier"], weight=args.weight or 0,
        privacy_ok=spec.get("privacy_ok", True) if args.privacy_ok is None else args.privacy_ok,
        models=models, base_url=args.base_url or "", added_at=time.strftime("%Y-%m-%d"))
    backup(paths, f"add-{name}")
    _login(paths, provider, spec, args)
    providers.append(provider)
    save_providers(paths, providers)
    # Render first: Gemini-FastAPI and new OAuth logins only answer for models once wired in.
    render_all(paths)
    if not models and not args.no_discover:
        _pick_models(paths, provider, spec, interactive=_interactive(args))
        save_providers(paths, providers)
    _apply(paths, f"added {name}")
    if not args.no_test:
        row = credcheck.run_check(paths, only=[name])[-1]
        print(f"Test: {row['state']}" + (f" ({row['last_error']})" if row["last_error"] else ""))


def _interactive(args) -> bool:
    return sys.stdin.isatty() and not getattr(args, "yes", False)


def _pick_models(paths: Paths, provider: Provider, spec: dict[str, Any], interactive: bool) -> None:
    """Asks the provider what it serves and sets provider.models and offers.
    On failure the template's plan models stay, with a hint to retry."""
    secrets = read_env_file(paths.secrets_file)
    try:
        available = discover.discover(paths, provider, spec, secrets)
    except discover.DiscoveryError as exc:
        print(f"Could not detect models ({exc}); keeping the plan's defaults.")
        print(f"Retry later with: thoth provider models {provider.name} --choose")
        return
    preferred = list((spec.get("plans") or {}).get(provider.plan, []))
    chosen = discover.choose(available, discover.preselect(available, preferred), interactive)
    provider.models = chosen
    provider.offers = discover.remap_offers(spec.get("offers") or {}, chosen)
    print(f"Using {len(chosen)} model(s): {', '.join(chosen)}")
    if provider.offers:
        print("Router aliases: " + ", ".join(f"{a} -> {m}" for a, m in sorted(provider.offers.items())))
        print(f"Change one with: thoth provider set {provider.name} --offer <alias>=<model>")


def cmd_remove(paths: Paths, args) -> None:
    providers = load_providers(paths)
    provider = find(providers, args.name)
    remaining = [p for p in providers if p.name != args.name]
    orphans = _orphaned_aliases(paths, remaining)
    if orphans and not args.force:
        raise AdminError(f"removing {args.name} leaves these aliases with no target: {', '.join(orphans)}",
                         "add another provider first, or pass --force")
    backup(paths, f"remove-{args.name}")
    if not args.keep_credentials:
        for name in provider.auth_files:
            (paths.cliproxy_auth_dir / name).unlink(missing_ok=True)
        for suffix in (".key", ".cookies.json"):
            (paths.credentials_dir / f"{args.name}{suffix}").unlink(missing_ok=True)
    save_providers(paths, remaining)
    _apply(paths, f"removed {args.name}")


def cmd_toggle(paths: Paths, args, enabled: bool) -> None:
    providers = load_providers(paths)
    find(providers, args.name).enabled = enabled
    if not enabled:
        # Disabling is undone by enabling, so it only warns.
        orphans = _orphaned_aliases(paths, providers)
        if orphans:
            print(f"warning: until {args.name} is enabled again, these aliases have no target: {', '.join(orphans)}")
    backup(paths, f"{'enable' if enabled else 'disable'}-{args.name}")
    save_providers(paths, providers)
    _apply(paths, f"{'enabled' if enabled else 'disabled'} {args.name}")


def cmd_set(paths: Paths, args) -> None:
    providers = load_providers(paths)
    provider = find(providers, args.name)
    if args.tier is not None:
        provider.tier = args.tier
    if args.weight is not None:
        provider.weight = args.weight
    if args.models is not None:
        provider.models = [m for m in args.models.split(",") if m]
    if args.plan is not None:
        provider.plan = args.plan
    if args.privacy_ok is not None:
        provider.privacy_ok = args.privacy_ok
    if args.offer:
        spec = load_catalog(paths)[provider.type]
        offers = provider_offers(spec, provider)
        for pair in args.offer:
            alias, _, model = pair.partition("=")
            if not alias or not model:
                raise AdminError(f"--offer needs alias=model, got '{pair}'")
            if model not in plan_models(spec, provider):
                raise AdminError(f"{model} is not one of {args.name}'s models",
                                 f"add it first: thoth provider models {args.name} --choose")
            offers[alias] = model
        provider.offers = offers
    backup(paths, f"set-{args.name}")
    save_providers(paths, providers)
    _apply(paths, f"updated {args.name}")


def cmd_reauth(paths: Paths, args) -> None:
    providers = load_providers(paths)
    provider = find(providers, args.name)
    spec = load_catalog(paths)[provider.type]
    backup(paths, f"reauth-{args.name}")
    old_files = list(provider.auth_files)
    _login(paths, provider, spec, args)
    # A fresh OAuth login writes new files; drop the stale ones.
    for name in set(old_files) - set(provider.auth_files):
        (paths.cliproxy_auth_dir / name).unlink(missing_ok=True)
    save_providers(paths, providers)
    _apply(paths, f"re-authenticated {args.name}")
    row = credcheck.run_check(paths, only=[args.name])
    print(f"Test: {[r for r in row if r['name'] == args.name][0]['state']}")


def cmd_test(paths: Paths, args) -> None:
    only = None if args.all or not args.name else [args.name]
    rows = credcheck.run_check(paths, only=only, quick=args.quick)
    _print_table([[r["name"], r["state"], r.get("expires_at") or r.get("cookie_age") or "", (r.get("last_error") or "")[:80]]
                  for r in rows if not only or r["name"] in only], ["NAME", "STATE", "EXPIRES", "LAST ERROR"])
    if any(r["state"] == "failing" for r in rows if not only or r["name"] in only):
        sys.exit(2)


def cmd_models(paths: Paths, args) -> None:
    """What the gateway actually serves; --choose re-detects and re-picks."""
    if args.choose:
        if not args.name:
            raise AdminError("--choose needs a provider name")
        providers = load_providers(paths)
        provider = find(providers, args.name)
        spec = load_catalog(paths)[provider.type]
        backup(paths, f"models-{args.name}")
        provider.models, provider.offers = [], {}
        _pick_models(paths, provider, spec, interactive=sys.stdin.isatty())
        save_providers(paths, providers)
        _apply(paths, f"updated models for {args.name}")
        return
    secrets = read_env_file(paths.secrets_file)
    response = httpx.get("http://127.0.0.1:8317/v1/models",
                         headers={"authorization": f"Bearer {secrets.get('CLIPROXY_CLIENT_KEY', '')}"}, timeout=15)
    response.raise_for_status()
    ids = sorted(m["id"] for m in response.json().get("data", []))
    if args.name:
        provider = find(load_providers(paths), args.name)
        spec = load_catalog(paths)[provider.type]
        print(f"{provider.name} is configured for: {', '.join(plan_models(spec, provider))}")
        kind = spec["cliproxy"]["kind"]
        print(f"configured names as sent upstream: {', '.join(upstream_model(provider, kind, m) for m in plan_models(spec, provider))}")
    print("gateway serves:")
    for model_id in ids:
        print(f"  {model_id}")


def cmd_undo(paths: Paths, args) -> None:
    last = latest_backup(paths)
    if not last:
        raise AdminError("nothing to undo")
    if (last / "providers.yaml").exists():
        shutil.copy2(last / "providers.yaml", paths.providers_file)
    else:
        # The backup was taken before any provider existed.
        paths.providers_file.unlink(missing_ok=True)
    shutil.rmtree(last)
    _apply(paths, f"restored {last.name}")


# ---------- notify, keys, render ----------

def cmd_notify(paths: Paths, args) -> None:
    if args.notify_cmd == "set":
        notify.save_config(paths, args.url, args.format, args.secret_file)
        print(f"Webhook set ({args.format}). Send a test with: thoth notify test")
    elif args.notify_cmd == "test":
        ok = notify.send(paths, {"event": "notify.test", "name": "thoth", "state": "ok",
                                 "provider": "thoth", "last_error": "", "reauth_cmd": "", "expires_at": None})
        print("delivered" if ok else "delivery failed (see the hub's alert card)")
        sys.exit(0 if ok else 1)
    elif args.notify_cmd == "clear":
        notify.clear_config(paths)
        print("Webhook removed.")
    else:
        config = notify.load_config(paths)
        print(f"format: {config['format']} (URL hidden)" if config else "No webhook set.")


def cmd_event(paths: Paths, args) -> None:
    """Used by bin/thoth to report update outcomes to the webhook."""
    event = {"event": args.event, **dict(kv.split("=", 1) for kv in args.field)}
    notify.send(paths, event)


def cmd_key(paths: Paths, args) -> None:
    lines = paths.router_keys_file.read_text().splitlines() if paths.router_keys_file.exists() else []
    entries = dict(line.split(None, 1) for line in lines if line.strip())
    if args.key_cmd == "add":
        if args.client in entries:
            raise AdminError(f"client '{args.client}' already has a key")
        entries[args.client] = "thk-" + pysecrets.token_hex(32)
        print(f"Key for {args.client} (shown once): {entries[args.client]}")
    elif args.key_cmd == "remove":
        entries.pop(args.client, None)
    else:
        for client in entries:
            print(client)
        return
    write_private(paths.router_keys_file, "\n".join(f"{c} {k}" for c, k in entries.items()) + "\n", 0o640)
    try:
        import grp
        os.chown(paths.router_keys_file, -1, grp.getgrnam("thoth-router").gr_gid)
    except (KeyError, PermissionError):
        pass
    subprocess.run(["systemctl", "reload", "thoth-router"], check=False)


# ---------- hub access ----------

def _csv(value: str | None) -> list[str] | None:
    return None if value is None else [v.strip() for v in value.split(",") if v.strip()]


def cmd_hub(paths: Paths, args) -> None:
    hub_file = paths.etc / "hub.yaml"
    config = hubconfig.load(hub_file)
    fa = config["forward_auth"]
    if args.hub_cmd == "show":
        print(f"Config file:    {hub_file}")
        print(f"Password login: {', '.join(config['login_users']) or 'off'} (system password, via PAM)")
        print(f"Session length: {config['session_hours']} h")
        state = "on" if fa["enabled"] else "off"
        print(f"forward_auth:   {state}; user header {fa['user_header']}, groups header {fa['groups_header']}")
        print(f"  trusted proxies: {', '.join(map(str, fa['trusted_proxies'])) or 'none (header ignored)'}")
        print(f"  allowed users:   {', '.join(fa['allowed_users']) or 'none'}")
        print(f"  allowed groups:  {', '.join(fa['allowed_groups']) or 'none'}")
        print(f"Root terminal:  {'on' if config['terminal']['enabled'] else 'off'}")
        return
    if args.hub_cmd == "login-users":
        config["login_users"] = _csv(args.users) or []
        if args.session_hours:
            config["session_hours"] = args.session_hours
    elif args.hub_cmd == "forward-auth":
        if args.state:
            fa["enabled"] = args.state == "on"
        for field in ("user_header", "groups_header"):
            if getattr(args, field):
                fa[field] = getattr(args, field)
        for field in ("trusted_proxies", "allowed_users", "allowed_groups"):
            values = _csv(getattr(args, field))
            if values is not None:
                fa[field] = values
        if fa["enabled"] and not fa["trusted_proxies"]:
            raise AdminError("forward_auth needs --trusted-proxies (your reverse proxy's address)",
                             "otherwise anyone on the LAN could send the header themselves")
        if fa["enabled"] and not (fa["allowed_users"] or fa["allowed_groups"]):
            raise AdminError("forward_auth needs --allowed-users or --allowed-groups")
    elif args.hub_cmd == "terminal":
        config["terminal"]["enabled"] = args.state == "on"
    hubconfig.save(hub_file, config)
    print(f"Saved {hub_file}. It applies to the next Hub request.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="thoth", description="thoth admin commands")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("render", help="regenerate gateway config, routes and hub data")

    prov = sub.add_parser("provider", help="add, remove and test plans and subscriptions")
    psub = prov.add_subparsers(dest="provider_cmd", required=True)
    psub.add_parser("catalog")
    psub.add_parser("list")
    add = psub.add_parser("add")
    add.add_argument("type")
    add.add_argument("--name")
    add.add_argument("--plan")
    add.add_argument("--tier", type=int, choices=[1, 2, 3])
    add.add_argument("--weight", type=int)
    add.add_argument("--models", help="comma-separated; overrides the plan's model list")
    add.add_argument("--base-url")
    add.add_argument("--api-key-file")
    add.add_argument("--cookie-file")
    add.add_argument("--privacy-ok", dest="privacy_ok", action="store_true", default=None)
    add.add_argument("--no-privacy-ok", dest="privacy_ok", action="store_false")
    add.add_argument("--no-test", action="store_true")
    add.add_argument("--no-discover", action="store_true", help="skip model detection; use the plan's list")
    add.add_argument("--yes", action="store_true")
    rm = psub.add_parser("remove")
    rm.add_argument("name")
    rm.add_argument("--keep-credentials", action="store_true")
    rm.add_argument("--force", action="store_true")
    for toggle in ("enable", "disable"):
        t = psub.add_parser(toggle)
        t.add_argument("name")
        t.add_argument("--force", action="store_true")
    st = psub.add_parser("set")
    st.add_argument("name")
    st.add_argument("--tier", type=int, choices=[1, 2, 3])
    st.add_argument("--weight", type=int)
    st.add_argument("--models")
    st.add_argument("--plan")
    st.add_argument("--offer", action="append", metavar="ALIAS=MODEL", help="point a router alias at a model")
    st.add_argument("--privacy-ok", dest="privacy_ok", action="store_true", default=None)
    st.add_argument("--no-privacy-ok", dest="privacy_ok", action="store_false")
    re_ = psub.add_parser("reauth")
    re_.add_argument("name")
    re_.add_argument("--api-key-file")
    re_.add_argument("--cookie-file")
    re_.add_argument("--yes", action="store_true")
    te = psub.add_parser("test")
    te.add_argument("name", nargs="?")
    te.add_argument("--all", action="store_true")
    te.add_argument("--quick", action="store_true", help="only providers the router saw failing")
    mo = psub.add_parser("models")
    mo.add_argument("name", nargs="?")
    mo.add_argument("--choose", action="store_true", help="detect this provider's models and pick again")
    psub.add_parser("undo")

    no = sub.add_parser("notify", help="webhook alerts")
    nsub = no.add_subparsers(dest="notify_cmd", required=True)
    ns = nsub.add_parser("set")
    ns.add_argument("--url", required=True)
    ns.add_argument("--format", default="generic", choices=notify.FORMATS)
    ns.add_argument("--secret-file")
    nsub.add_parser("test")
    nsub.add_parser("show")
    nsub.add_parser("clear")

    ev = sub.add_parser("event", help=argparse.SUPPRESS)
    ev.add_argument("event")
    ev.add_argument("field", nargs="*", help="key=value")

    key = sub.add_parser("key", help="router keys per client")
    ksub = key.add_subparsers(dest="key_cmd", required=True)
    for action in ("add", "remove"):
        k = ksub.add_parser(action)
        k.add_argument("client")
    ksub.add_parser("list")

    hub = sub.add_parser("hub", help="who may sign in to the Thoth Hub")
    hsub = hub.add_subparsers(dest="hub_cmd", required=True)
    hsub.add_parser("show")
    lu = hsub.add_parser("login-users", help="accounts that may sign in with their system password")
    lu.add_argument("users", help="comma-separated, e.g. root; empty string turns password sign-in off")
    lu.add_argument("--session-hours", type=float)
    fa = hsub.add_parser("forward-auth", help="trust your reverse proxy's user/group header")
    fa.add_argument("state", nargs="?", choices=["on", "off"])
    fa.add_argument("--user-header")
    fa.add_argument("--groups-header")
    fa.add_argument("--trusted-proxies", help="comma-separated IPs or CIDRs of the proxy")
    fa.add_argument("--allowed-users", help="comma-separated")
    fa.add_argument("--allowed-groups", help="comma-separated")
    te = hsub.add_parser("terminal", help="root shell in the Hub (off by default)")
    te.add_argument("state", choices=["on", "off"])
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    paths = Paths.from_env()
    try:
        if args.cmd == "render":
            changed = render_all(paths)
            print("rendered: " + ", ".join(k for k, v in changed.items() if v) if any(changed.values()) else "rendered: no changes")
        elif args.cmd == "provider":
            handlers = {"catalog": cmd_catalog, "list": cmd_list, "add": cmd_add, "remove": cmd_remove,
                        "set": cmd_set, "reauth": cmd_reauth, "test": cmd_test, "models": cmd_models,
                        "undo": cmd_undo,
                        "enable": lambda p, a: cmd_toggle(p, a, True),
                        "disable": lambda p, a: cmd_toggle(p, a, False)}
            handlers[args.provider_cmd](paths, args)
        elif args.cmd == "notify":
            cmd_notify(paths, args)
        elif args.cmd == "event":
            cmd_event(paths, args)
        elif args.cmd == "key":
            cmd_key(paths, args)
        elif args.cmd == "hub":
            cmd_hub(paths, args)
    except AdminError as exc:
        print(f"error: {exc}", file=sys.stderr)
        if exc.fix:
            print(f"fix: {exc.fix}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
