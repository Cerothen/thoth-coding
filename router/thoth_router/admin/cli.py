"""thoth-admin command line. bin/thoth forwards `provider`, `notify`, `key`,
`hub`, `credcheck` and `render` here."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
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
from . import credcheck, discover, notify, openwebui_oidc, performance, toolaccess
from .paths import Paths, read_env_file, set_env_value, write_private
from .render import (ALIAS_FIELDS, build_routes, load_alias_changes, load_aliases, load_routing_order, render_all,
                     upstream_model)
from .store import (NO_OFFERS, AdminError, Provider, backup, find, latest_backup, load_catalog, load_providers,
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
    # A provider template can explain its own common failures (e.g. Copilot's
    # HTTP 403 when the account has no Copilot plan): that beats a generic hint.
    login_help = spec["cliproxy"].get("login_help")
    if process.returncode != 0:
        raise AdminError(f"login exited with code {process.returncode}",
                         login_help or "re-run it, or check the CLIProxyAPI docs for this provider")
    created = _new_credential_files(paths.cliproxy_auth_dir, before)
    if not created:
        raise AdminError("login finished but no new credential file appeared",
                         login_help or f"check {paths.cliproxy_auth_dir}; if the account was already logged in, remove it first")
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
    aliases_spec = load_aliases(paths)
    before = build_routes(load_providers(paths), catalog, aliases_spec)["aliases"]
    after = build_routes(providers, catalog, aliases_spec)["aliases"]
    return [name for name, spec in after.items() if not spec["targets"] and before[name]["targets"]]


# ---------- routing order ----------

def routing_view(paths: Paths) -> list[dict[str, Any]]:
    """Each alias with its failover chain as it is now, and the order set for it (if any)."""
    catalog = load_catalog(paths)
    aliases_spec = load_aliases(paths)
    order = load_routing_order(paths)
    routes = build_routes(load_providers(paths), catalog, aliases_spec, order)["aliases"]
    view = []
    for name, spec in routes.items():
        chain = [t["provider"] for t in spec["targets"]]
        view.append({"alias": name, "description": spec.get("description", ""),
                     "chain": chain, "order": order.get(name, []),
                     "local": all(t["backend"] == "ollama" for t in spec["targets"]) and bool(chain)})
    return view


NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9.-]{0,39}$")


def alias_view(paths: Paths) -> dict[str, Any]:
    """Everything the Hub's alias editor needs: each alias's settings and its
    ordered targets (provider and model), and every provider's models."""
    catalog = load_catalog(paths)
    providers = load_providers(paths)
    spec = load_aliases(paths)
    shipped = set(((yaml.safe_load(paths.aliases_file.read_text()) or {}).get("aliases") or {}).keys())
    routes = build_routes(providers, catalog, spec, load_routing_order(paths))["aliases"]
    by_name = {p.name: p for p in providers}
    aliases = []
    for name, fields in (spec.get("aliases") or {}).items():
        targets = []
        for target in routes[name]["targets"]:
            if target["backend"] == "ollama":
                continue
            provider = by_name[target["provider"]]
            targets.append({"provider": provider.name,
                            "model": provider_offers(catalog[provider.type], provider).get(name, "")})
        aliases.append({"name": name, "description": fields.get("description", ""),
                        "local": bool(fields.get("local")), "local_fallback": bool(fields.get("local_fallback")),
                        "escalate_to": fields.get("escalate_to") or "", "shipped": name in shipped,
                        "default": name == spec.get("default_alias"), "targets": targets})
    return {"aliases": aliases, "providers": [
        {"name": p.name, "type": p.type, "enabled": p.enabled, "models": plan_models(catalog[p.type], p)}
        for p in providers]}


def _save_alias_changes(paths: Paths, changes: dict[str, Any]) -> None:
    text = ("# Aliases added or changed with `thoth alias` or the Hub, on top of the shipped ones.\n"
            + yaml.safe_dump(changes, sort_keys=True))
    write_private(paths.alias_changes_file, text, 0o644)


def _set_alias_targets(paths: Paths, providers: list[Provider], alias: str, targets: list[tuple[str, str]]) -> None:
    """Makes exactly these providers offer `alias`, with these models, in this order."""
    catalog = load_catalog(paths)
    wanted = dict(targets)
    for provider in providers:
        if provider.name not in wanted and alias not in provider_offers(catalog[provider.type], provider):
            continue
        offers = provider_offers(catalog[provider.type], provider)
        if provider.name in wanted:
            model = wanted[provider.name]
            if model not in plan_models(catalog[provider.type], provider):
                raise AdminError(f"{model} is not one of {provider.name}'s models",
                                 f"add it first: thoth provider models {provider.name} --choose")
            offers[alias] = model
        else:
            offers.pop(alias, None)
        provider.offers = offers or {NO_OFFERS: ""}
    unknown = set(wanted) - {p.name for p in providers}
    if unknown:
        raise AdminError(f"no provider named {', '.join(sorted(unknown))}", "see: thoth provider list")
    order = load_routing_order(paths)
    if targets:
        order[alias] = [name for name, _ in targets]
    else:
        order.pop(alias, None)
    _save_routing_order(paths, order)


def cmd_alias(paths: Paths, args) -> None:
    spec = load_aliases(paths)
    existing = spec.get("aliases") or {}
    if args.alias_cmd == "list":
        for row in alias_view(paths)["aliases"]:
            chain = " -> ".join(f"{t['provider']}:{t['model']}" for t in row["targets"])
            local = "ollama" if row["local"] else chain + (" -> ollama" if row["local_fallback"] else "")
            print(f"{row['name']:<20} {local or '(no targets)'}")
        return

    name = args.alias
    if not NAME_PATTERN.match(name):
        raise AdminError("alias names use lowercase letters, digits, dots and dashes")
    changes = load_alias_changes(paths)
    providers = load_providers(paths)
    if args.alias_cmd == "remove":
        if name not in existing:
            raise AdminError(f"unknown alias {name}", "see: thoth alias list")
        if name == spec.get("default_alias"):
            raise AdminError(f"{name} is the default alias and cannot be removed")
        users = [a for a, f in existing.items() if (f or {}).get("escalate_to") == name]
        if users:
            raise AdminError(f"{', '.join(users)} escalate to {name}", "change their escalation first")
        backup(paths, f"alias-remove-{name}")
        _set_alias_targets(paths, providers, name, [])
        changes["aliases"].pop(name, None)
        if name not in changes["removed"]:
            changes["removed"].append(name)
        save_providers(paths, providers)
        _save_alias_changes(paths, changes)
        _apply(paths, f"removed alias {name}")
        return

    # set: creates the alias if needed; only the options given change.
    fields = dict(changes["aliases"].get(name) or {})
    if name in changes["removed"]:
        changes["removed"].remove(name)
    if name not in existing and args.description is None:
        raise AdminError("a new alias needs --description")
    if args.description is not None:
        fields["description"] = args.description
    if args.local is not None:
        fields["local"] = args.local
    if args.local_fallback is not None:
        fields["local_fallback"] = args.local_fallback
    if args.escalate_to is not None:
        if args.escalate_to and (args.escalate_to == name or args.escalate_to not in existing):
            raise AdminError(f"cannot escalate to {args.escalate_to}", "name another existing alias")
        fields["escalate_to"] = args.escalate_to or None
    changes["aliases"][name] = {k: fields.get(k) for k in ALIAS_FIELDS if k in fields}
    backup(paths, f"alias-{name}")
    if args.targets is not None:
        pairs = []
        for item in [t.strip() for t in args.targets.split(",") if t.strip()]:
            provider, sep, model = item.partition("=")
            if not sep or not provider or not model:
                raise AdminError(f"--targets needs provider=model pairs, got '{item}'")
            pairs.append((provider, model))
        if len({p for p, _ in pairs}) != len(pairs):
            raise AdminError("a provider can appear only once in --targets")
        _set_alias_targets(paths, providers, name, pairs)
        save_providers(paths, providers)
    _save_alias_changes(paths, changes)
    _apply(paths, f"updated alias {name}")


def _save_routing_order(paths: Paths, order: dict[str, list[str]]) -> None:
    text = ("# Failover order per alias, set with `thoth routing order` or the Hub.\n"
            "# Providers not listed follow by tier, then weight.\n"
            + yaml.safe_dump({"order": order}, sort_keys=True))
    write_private(paths.routing_file, text, 0o644)


def cmd_routing(paths: Paths, args) -> None:
    view = {row["alias"]: row for row in routing_view(paths)}
    if args.routing_cmd == "show":
        for row in view.values():
            mark = "  (order set)" if row["order"] else ""
            print(f"{row['alias']:<20} {' -> '.join(row['chain']) or '(no targets)'}{mark}")
        print("Change with: thoth routing order <alias> <provider,provider,...>  |  thoth routing reset <alias>")
        return
    alias = args.alias
    if alias not in view:
        raise AdminError(f"unknown alias {alias}", "see: thoth routing show")
    order = load_routing_order(paths)
    if args.routing_cmd == "reset":
        order.pop(alias, None)
    else:
        names = [n.strip() for n in args.providers.split(",") if n.strip()]
        known = {p.name for p in load_providers(paths)}
        unknown = [n for n in names if n not in known and n != "ollama"]
        if unknown:
            raise AdminError(f"unknown provider(s): {', '.join(unknown)}", "see: thoth provider list")
        order[alias] = names
    _save_routing_order(paths, order)
    render_all(paths)
    chain = {row["alias"]: row for row in routing_view(paths)}[alias]["chain"]
    print(f"{alias}: {' -> '.join(chain) or '(no targets)'}")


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


def _pick_models(paths: Paths, provider: Provider, spec: dict[str, Any], interactive: bool,
                 picked: list[str] | None = None) -> None:
    """Asks the provider what it serves and sets provider.models and offers.
    On failure the template's plan models stay, with a hint to retry."""
    secrets = read_env_file(paths.secrets_file)
    try:
        found = discover.detect(paths, provider, spec, secrets)
    except discover.DiscoveryError as exc:
        print(f"Could not detect models ({exc}); keeping the plan's defaults.")
        print(f"Retry later with: thoth provider models {provider.name} --choose")
        return
    access = found.access
    if access.plan and access.plan != provider.plan and access.plan in (spec.get("plans") or {}):
        print(f"The account's plan is {access.plan} (was set to {provider.plan}); using {access.plan}.")
        provider.plan = access.plan
    if picked:
        # A choice made elsewhere (the Hub's checkboxes): no prompt, but only models this account can use.
        unknown = [m for m in picked if m not in found.available]
        if unknown:
            raise AdminError(f"{', '.join(unknown)} not served by {provider.name}",
                             f"see: thoth provider models {provider.name}")
        blocked = [m for m in picked if m in access.blocked]
        if blocked:
            raise AdminError(f"this account can't use {', '.join(blocked)}",
                             "; ".join(f"{m}: {access.blocked[m]}" for m in blocked))
        chosen = [m for m in found.available if m in picked]
    else:
        chosen = discover.choose(found.available, found.suggested, interactive, access=access)
    extra = [m for m in chosen if m in access.extra]
    if extra:
        print("Costs extra beyond the plan: " + ", ".join(f"{m} ({access.extra[m]})" for m in extra))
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
    if args.price_in is not None:
        provider.price_in = args.price_in
    if args.price_out is not None:
        provider.price_out = args.price_out
    if args.prepaid is not None:
        # Counting starts now: the amount is what is left on the account today.
        provider.prepaid = args.prepaid
        provider.prepaid_since = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()) if args.prepaid else ""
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


def _gemini_provider(paths: Paths, name: str) -> Provider:
    provider = find(load_providers(paths), name)
    if provider.type != "gemini-web":
        raise AdminError(f"{name} is a {provider.type} provider; browser sign-in is for gemini-web")
    return provider


def _apply_browser_cookies(paths: Paths, name: str, header: str) -> bool | None:
    from . import geminibrowser
    backup(paths, f"cookies-{name}")
    started = time.time()
    geminibrowser.store(paths, name, header)
    _apply(paths, f"fresh browser cookies for {name}")
    result = geminibrowser.wait_for_signin(name, started)
    credcheck.run_check(paths, only=[name], scheduled=True)
    return result


def cmd_browser_login(paths: Paths, args) -> None:
    from . import geminibrowser
    _gemini_provider(paths, args.name)
    try:
        header = geminibrowser.harvest(paths, args.name, "login")
    except geminibrowser.BrowserError as exc:
        raise AdminError(str(exc)) from exc
    result = _apply_browser_cookies(paths, args.name, header)
    geminibrowser.record(paths, args.name, result is not False, "signed in with the browser")
    if result is False:
        raise AdminError("Google refused the cookies from the browser", "check the account in the browser view")
    print(f"{args.name}: signed in" + ("" if result else " (Gemini-FastAPI has not confirmed yet)")
          + ". thoth refreshes these cookies from the same browser profile if Google ever refuses them.")


def cmd_cookie_refresh(paths: Paths, args) -> None:
    from . import geminibrowser
    names = ([p.name for p in load_providers(paths) if p.type == "gemini-web" and p.enabled]
             if args.all or not args.name else [_gemini_provider(paths, args.name).name])
    failed = False
    for name in names:
        reason = geminibrowser.should_refresh(paths, name, args.force, args.if_refused)
        if reason:
            print(f"{name}: skipped, {reason}")
            continue
        try:
            header = geminibrowser.harvest(paths, name, "refresh")
        except geminibrowser.BrowserError as exc:
            geminibrowser.record(paths, name, False, str(exc))
            print(f"{name}: refresh failed, {exc}")
            failed = True
            continue
        result = _apply_browser_cookies(paths, name, header)
        geminibrowser.record(paths, name, result is not False,
                             "fresh cookies accepted" if result else "fresh cookies refused by Google")
        print(f"{name}: " + ("fresh cookies accepted" if result else
                             "Google refused the fresh cookies too" if result is False else "fresh cookies saved"))
        failed = failed or result is False
    if failed:
        sys.exit(2)


def cmd_test(paths: Paths, args) -> None:
    only = None if args.all or not args.name else [args.name]
    rows = credcheck.run_check(paths, only=only, quick=args.quick, scheduled=args.scheduled)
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
        picked = [m for m in (args.pick or "").split(",") if m]
        _pick_models(paths, provider, spec, interactive=sys.stdin.isatty() and not picked, picked=picked)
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


def _refresh_provider(paths: Paths, provider: Provider, spec: dict[str, Any], secrets: dict[str, str]) -> bool:
    """Updates one provider's models and offers in place, printing what changed."""
    found = discover.detect(paths, provider, spec, secrets)
    before = plan_models(spec, provider)
    result = discover.refresh_choice(found, before, provider_offers(spec, provider))
    print(f"{provider.name}: {len(found.available)} models listed, {len(result.models)} in use")
    if result.added:
        print(f"  new: {', '.join(result.added)}")
    if result.dropped:
        print(f"  no longer served, replaced: {', '.join(result.dropped)}")
    for alias, (old, new) in sorted(result.moved.items()):
        print(f"  {alias}: {old} -> {new}")
    if result.unlisted:
        print(f"  warning: no longer listed, kept because nothing replaces them: {', '.join(result.unlisted)}")
    unused = [m + (" ($)" if m in found.access.extra else "") for m in found.usable if m not in result.models]
    if unused:
        more = f" and {len(unused) - 15} more" if len(unused) > 15 else ""
        print(f"  also available, not in use: {', '.join(unused[:15])}{more}")
    if result.models == before and not result.moved:
        print("  no changes")
        return False
    provider.models = result.models
    provider.offers = result.offers or {NO_OFFERS: ""}
    return True


def cmd_refresh(paths: Paths, args) -> None:
    """Asks every enabled provider (or the named ones) for its models and moves
    the router aliases, and so the sub-agents, to newer versions."""
    catalog = load_catalog(paths)
    providers = load_providers(paths)
    chosen = [find(providers, name) for name in args.names] or [p for p in providers if p.enabled]
    if not chosen:
        raise AdminError("no enabled providers", "add one with: thoth provider add <type>")
    secrets = read_env_file(paths.secrets_file)
    changed, failed = [], []
    for provider in chosen:
        try:
            if _refresh_provider(paths, provider, catalog[provider.type], secrets):
                changed.append(provider.name)
        except (discover.DiscoveryError, ValueError) as exc:  # one broken provider must not stop the rest
            print(f"{provider.name}: could not list models, left as it was ({exc})")
            failed.append(provider.name)
    if changed and args.dry_run:
        print("Dry run: nothing saved.")
    elif changed:
        backup(paths, "models-refresh")
        save_providers(paths, providers)
        _apply(paths, f"refreshed models for {', '.join(changed)}")
    if any(catalog[p.type]["cliproxy"]["kind"] in ("oauth", "copilot") for p in chosen):
        print("Sign-in providers are listed by the gateway, which updates its own list every 3 hours and when it "
              "starts. If a new model is missing: thoth restart cliproxyapi, then refresh again.")
    if len(failed) == len(chosen):
        raise AdminError("no provider could list its models", "see: thoth provider test --all")


def cmd_undo(paths: Paths, args) -> None:
    last = latest_backup(paths)
    if not last:
        raise AdminError("nothing to undo")
    if (last / "providers.yaml").exists():
        shutil.copy2(last / "providers.yaml", paths.providers_file)
    else:
        # The backup was taken before any provider existed.
        paths.providers_file.unlink(missing_ok=True)
    absent = (last / "absent.txt").read_text().split() if (last / "absent.txt").exists() else []
    for current in (paths.routing_file, paths.alias_changes_file):
        if (last / current.name).exists():
            shutil.copy2(last / current.name, current)
        elif current.name in absent:
            current.unlink(missing_ok=True)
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



# ---------- thoth mcp: Claude Code's MCP servers ----------

def _mcp():
    from ..agent import mcp  # the Hub agent's module: one implementation for Hub and CLI
    return mcp


def _run_mcp(fn, *args):
    mcp = _mcp()
    try:
        return fn(*args)
    except mcp.McpError as exc:
        raise AdminError(exc.message) from exc


def _ask_fields(spec: dict[str, Any], values: dict[str, str], interactive: bool) -> dict[str, str]:
    """Prompts for fields not given on the command line (secrets hidden)."""
    for field in spec.get("fields", []):
        key = field["key"]
        if key in values or not interactive:
            continue
        kind = field.get("type", "secret" if field.get("secret") else "text")
        default = field.get("default")
        hint = f" [{default}]" if default is not None and kind != "secret" else ""
        if kind == "choice":
            options = ", ".join(str(o["value"]) for o in field["options"])
            hint = f" ({options}){hint}"
        if field.get("help"):
            print(f"  {field['help']}")
        prompt = f"{field['label']}{hint}: "
        answer = getpass.getpass(prompt) if kind == "secret" else input(prompt)
        if answer.strip():
            values[key] = answer.strip()
    return values


def _print_preset(spec: dict[str, Any]) -> None:
    print(f"{spec['label']}  [{spec['preset']}]")
    for key, title in (("vendor", "Source"), ("category", "Category"), ("description", "What"),
                       ("purpose", "For"), ("risk_level", "Risk"), ("risks", "Concerns"),
                       ("access", "Access needed"), ("safe_defaults", "Safe defaults"), ("requires", "Requires"),
                       ("confirm", "Confirm with --confirm-risk"), ("docs", "Docs")):
        if spec.get(key):
            print(f"  {title}: {spec[key]}")
    if spec.get("setup"):
        print("  Setup:")
        for line in str(spec["setup"]).strip().splitlines():
            print(f"    {line}")
    if spec.get("fields"):
        print("  Fields (--set key=value, or --value-file key=path for secrets):")
        for field in spec["fields"]:
            flags = [field.get("type", "secret" if field.get("secret") else "text")]
            if field.get("required"):
                flags.append("required")
            if field.get("default") is not None:
                flags.append(f"default {field['default']}")
            print(f"    {field['key']}: {field['label']} ({', '.join(flags)})")


def _pairs(items: list[str] | None, separator: str = "=") -> dict[str, str]:
    pairs = {}
    for item in items or []:
        if separator not in item:
            raise AdminError(f"expected key{separator}value, got {item!r}")
        key, value = item.split(separator, 1)
        pairs[key.strip()] = value.strip()
    return pairs


def cmd_mcp_sync(paths: Paths, restart_bridge: bool = False) -> None:
    from .openwebui import sync
    report = sync(paths, restart_bridge=restart_bridge)
    print("Claude Code's MCP servers in Open WebUI (the code-server extension and CloudCLI share Claude Code's list):")
    for name, via in sorted(report["servers"].items()):
        print(f"  {name:<20} {via}")
    if not report["servers"]:
        print("  (none yet: thoth mcp add <preset>)")
    for note in report["notes"]:
        print(f"note: {note}")


def cmd_mcp(paths: Paths, args) -> None:
    mcp = _mcp()
    action = args.mcp_cmd
    if action == "sync":
        cmd_mcp_sync(paths, restart_bridge=True)
        return
    if action == "catalog":
        presets = mcp.load_presets(paths)
        for category in sorted({s.get("category", "Other") for s in presets.values()}):
            print(category)
            for spec in sorted((s for s in presets.values() if s.get("category", "Other") == category),
                               key=lambda s: s["preset"]):
                print(f"  {spec['preset']:<20} {spec.get('risk_level', '?'):<9} {spec['label']}")
        print("Details: thoth mcp show <preset>.  Add: thoth mcp add <preset>.")
        return
    if action == "show":
        spec = mcp.load_presets(paths).get(args.preset)
        if not spec:
            raise AdminError(f"unknown preset {args.preset}", "see: thoth mcp catalog")
        _print_preset(spec)
        return
    if action == "list":
        state = _run_mcp(mcp.servers, paths, args.check)
        if state.get("error"):
            print(f"note: {state['error']}")
        for row in state["servers"]:
            config = row["config"]
            target = config.get("url") or " ".join([config.get("command", ""), *config.get("args", [])])
            print(f"{row['name']:<22} {row['state']:<10} {target}")
        if not state["servers"]:
            print("No MCP servers configured.")
        return
    if action in ("enable", "disable"):
        _run_mcp(getattr(mcp, action), paths, args.name)
        print(f"{args.name}: {action}d")
        return
    if action == "remove":
        if not mcp.remove_disabled(paths, args.name):
            result = mcp.run_claude(mcp.dev_user(paths), ["mcp", "remove", args.name, "--scope", "user"], 60)
            if result.returncode != 0:
                raise AdminError((result.stderr or result.stdout).strip() or "claude mcp remove failed")
        print(f"{args.name}: removed")
        return
    if action == "add":
        spec = mcp.load_presets(paths).get(args.preset)
        if not spec:
            raise AdminError(f"unknown preset {args.preset}", "see: thoth mcp catalog")
        values = _pairs(args.set)
        for key, file in _pairs(args.value_file).items():
            values[key] = Path(file).read_text().strip()
        interactive = sys.stdin.isatty() and not args.yes
        if interactive:
            _print_preset(spec)
        values = _ask_fields(spec, values, interactive)
        if spec.get("confirm"):
            if not args.confirm_risk and interactive:
                answer = input(f"{spec['confirm']} Type yes to add it: ")
                args.confirm_risk = answer.strip().lower() == "yes"
            values["confirm_risk"] = "yes" if args.confirm_risk else ""
        argv = _run_mcp(mcp.preset_job, paths, args.preset, args.name or args.preset, values)
    elif action == "add-custom":
        body: dict[str, Any] = {"name": args.name, "args": " ".join(args.arg or []),
                                "env": "\n".join(args.env or []), "headers": "\n".join(args.header or []),
                                "client_id": args.client_id or "", "callback_port": args.callback_port or ""}
        if args.client_secret_file:
            body["client_secret"] = Path(args.client_secret_file).read_text().strip()
        if args.url:
            body.update(kind=args.transport, url=args.url)
        elif args.npx or args.uvx:
            body.update(kind="npx" if args.npx else "uvx", package=args.npx or args.uvx)
        elif args.command:
            body.update(kind="stdio", command=args.command)
        else:
            raise AdminError("give --command, --npx, --uvx or --url")
        argv = _run_mcp(mcp.custom_job, paths, body)
    elif action == "login":
        argv = _run_mcp(mcp.login_job, paths, args.name)
    else:
        raise AdminError(f"unknown mcp command {action}")
    result = subprocess.run(argv, check=False)
    if result.returncode != 0:
        raise AdminError(f"claude mcp exited with code {result.returncode}")


def cmd_access(paths: Paths, args) -> None:
    """What each model and sub-agent may do in Claude Code."""
    try:
        if args.access_cmd == "set":
            changes = dict(item.partition("=")[::2] for item in args.areas)
            rules = {kind: getattr(args, kind) for kind in toolaccess.RULE_KINDS}
            if not changes and not any(rules.values()) and not args.clear_rules:
                raise AdminError("nothing to change", "e.g. thoth access set coordinator files=allow bash=ask")
            who = toolaccess.change(paths, args.who, changes, rules, args.clear_rules)
            print(f"Saved the access of {who}. It applies to the next tool call, in running sessions too.")
        elif args.access_cmd == "reset":
            print(f"Back to thoth's defaults: {toolaccess.reset(paths, args.who)}")
        elif args.access_cmd == "test":
            mode, why = toolaccess.explain(paths, args.who, args.tool, args.argument)
            print(f"{mode}: {toolaccess.MODE_HELP[mode]}" + (f" (from: {why})" if why else ""))
            return
        _print_access(paths)
    except toolaccess.AccessError as exc:
        raise AdminError(str(exc)) from exc


def _print_access(paths: Paths) -> None:
    settings = toolaccess.load(paths)
    rows = [("everyone", settings["default"])]
    rows += [(f"model:{name}", entry) for name, entry in settings["models"].items()]
    rows += [(f"agent:{name}", entry) for name, entry in settings["agents"].items()]
    width = max(len(name) for name, _ in rows) + 2
    print("\n" + " " * width + "".join(f"{area:<8}" for area in toolaccess.AREAS))
    for name, entry in rows:
        print(f"{name:<{width}}" + "".join(f"{entry.get(area, '-'):<8}" for area in toolaccess.AREAS))
        for kind, rules in (entry.get("rules") or {}).items():
            print(f"  {kind}: {', '.join(rules)}")
    print("\n- = as the row above it: sub-agent, then its model, then everyone")
    for mode, text in toolaccess.MODE_HELP.items():
        print(f"{mode:<6} {text}")


def _print_redirect_uris(oidc: dict[str, Any]) -> None:
    print("  Redirect URIs to register at the provider:")
    print(f"    Thoth Hub:   {hubconfig.oidc_redirect_uri(oidc)}")
    if oidc["openwebui"]:
        print(f"    Open WebUI:  {hubconfig.openwebui_redirect_uri(oidc) or 'set --openwebui-url first'}")


def cmd_hub(paths: Paths, args) -> None:
    hub_file = paths.etc / "hub.yaml"
    config = hubconfig.load(hub_file)
    fa = config["forward_auth"]
    if args.hub_cmd == "show":
        print(f"Config file:    {hub_file}")
        print(f"Password login: {', '.join(hubconfig.password_users(config)) or 'off'} (system password, via PAM)")
        print(f"Session length: {config['session_hours']} h")
        state = "on" if fa["enabled"] else "off"
        print(f"forward_auth:   {state}; user header {fa['user_header']}, groups header {fa['groups_header']}")
        print(f"  trusted proxies: {', '.join(map(str, fa['trusted_proxies'])) or 'none (header ignored)'}")
        print(f"  allowed users:   {', '.join(fa['allowed_users']) or 'none'}")
        print(f"  allowed groups:  {', '.join(fa['allowed_groups']) or 'none'}")
        oidc = config["oidc"]
        print(f"OIDC:           {'on' if oidc['enabled'] else 'off'}; issuer {oidc['issuer'] or 'not set'}")
        if oidc["public_url"]:
            _print_redirect_uris(oidc)
        print(f"  allowed users:   {', '.join(oidc['allowed_users']) or 'none'}")
        print(f"  allowed groups:  {', '.join(oidc['allowed_groups']) or 'none'}")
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
    elif args.hub_cmd == "oidc":
        oidc = config["oidc"]
        for field in ("name", "issuer", "client_id", "public_url", "scopes", "user_claim", "groups_claim", "ca_file",
                      "openwebui_url"):
            value = getattr(args, field)
            if value is not None:
                oidc[field] = value.strip() or hubconfig.DEFAULTS["oidc"][field]
        for field in ("allowed_users", "allowed_groups"):
            values = _csv(getattr(args, field))
            if values is not None:
                oidc[field] = values
        if args.state:
            oidc["enabled"] = args.state == "on"
        for field in ("openwebui", "password_login"):
            if getattr(args, field):
                oidc[field] = getattr(args, field) == "on"
        problem = hubconfig.oidc_problem(oidc) if oidc["enabled"] else None
        if problem:
            raise AdminError(problem)
        if args.client_secret_file:
            try:
                set_env_value(paths.secrets_file, "HUB_OIDC_CLIENT_SECRET",
                              Path(args.client_secret_file).read_text().strip())
            except OSError as exc:
                raise AdminError(f"can't read {args.client_secret_file}: {exc.strerror}") from exc
        if oidc["public_url"]:
            _print_redirect_uris(oidc)
    elif args.hub_cmd == "terminal":
        config["terminal"]["enabled"] = args.state == "on"
    hubconfig.save(hub_file, config)
    if args.hub_cmd == "oidc" and openwebui_oidc.apply(paths):
        print("Open WebUI is restarting with the new sign-in settings.")
    print(f"Saved {hub_file}. It applies to the next Hub request.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="thoth", description="thoth admin commands")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("render", help="regenerate gateway config, routes and hub data")
    sub.add_parser("openwebui-mcp", help=argparse.SUPPRESS)  # older installers
    ms = sub.add_parser("mcp-sync", help=argparse.SUPPRESS)  # installer and the thoth-mcp-sync path unit
    ms.add_argument("--restart-bridge", action="store_true")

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
    st.add_argument("--price-in", type=float, help="USD per 1M input tokens (metered cost on the Hub)")
    st.add_argument("--price-out", type=float, help="USD per 1M output tokens")
    st.add_argument("--prepaid", type=float, help="balance left on a prepaid account now (0 clears)")
    re_ = psub.add_parser("reauth")
    re_.add_argument("name")
    re_.add_argument("--api-key-file")
    re_.add_argument("--cookie-file")
    re_.add_argument("--yes", action="store_true")
    te = psub.add_parser("test")
    te.add_argument("name", nargs="?")
    te.add_argument("--all", action="store_true")
    te.add_argument("--quick", action="store_true", help="only providers the router saw failing")
    te.add_argument("--scheduled", action="store_true",
                    help="timer run: no test prompt to subscriptions that real traffic already proved")
    mo = psub.add_parser("models")
    mo.add_argument("name", nargs="?")
    mo.add_argument("--choose", action="store_true", help="detect this provider's models and pick again")
    mo.add_argument("--pick", metavar="A,B", help="with --choose: use these models without asking")
    rf = psub.add_parser("refresh", help="ask providers for their models and move aliases to newer versions")
    rf.add_argument("names", nargs="*", metavar="name", help="default: every enabled provider")
    rf.add_argument("--dry-run", action="store_true", help="show the changes without saving them")
    psub.add_parser("undo")
    bl = psub.add_parser("browser-login", help="gemini-web: sign in to Google once in a saved browser profile")
    bl.add_argument("name")
    cr = psub.add_parser("cookie-refresh", help="gemini-web: take fresh cookies from the saved browser profile")
    cr.add_argument("name", nargs="?")
    cr.add_argument("--all", action="store_true")
    cr.add_argument("--if-refused", action="store_true", help="only when Google refused the current cookies")
    cr.add_argument("--force", action="store_true", help="ignore the once-a-day limit")

    ro = sub.add_parser("routing", help="failover order per alias")
    rsub = ro.add_subparsers(dest="routing_cmd", required=True)
    rsub.add_parser("show")
    rord = rsub.add_parser("order", help="set the order: providers first to last")
    rord.add_argument("alias")
    rord.add_argument("providers", help="comma-separated provider names")
    rres = rsub.add_parser("reset", help="back to tier, then weight")
    rres.add_argument("alias")

    al = sub.add_parser("alias", help="router aliases: add, change, remove, and which models serve them")
    asub = al.add_subparsers(dest="alias_cmd", required=True)
    asub.add_parser("list")
    aset = asub.add_parser("set", help="add or change an alias (only the options given change)")
    aset.add_argument("alias")
    aset.add_argument("--description")
    aset.add_argument("--local", action=argparse.BooleanOptionalAction, default=None,
                      help="served by the local Ollama model only")
    aset.add_argument("--local-fallback", action=argparse.BooleanOptionalAction, default=None,
                      help="try Ollama after every cloud target")
    aset.add_argument("--escalate-to", help="alias for turns stuck on repeated tool failures ('' for none)")
    aset.add_argument("--targets", help="provider=model,... in failover order ('' for none)")
    arm = asub.add_parser("remove")
    arm.add_argument("alias")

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

    mc = sub.add_parser("mcp", help="Claude Code's MCP servers: catalog, add, sign in, remove")
    msub = mc.add_subparsers(dest="mcp_cmd", required=True)
    msub.add_parser("catalog", help="the integrations thoth knows how to set up")
    sh = msub.add_parser("show", help="what a preset does, its risks and its fields")
    sh.add_argument("preset")
    msub.add_parser("sync", help="share Claude Code's servers with Open WebUI now (also runs on every change)")
    ls = msub.add_parser("list", help="configured servers")
    ls.add_argument("--check", action="store_true", help="run Claude Code's health check")
    ma = msub.add_parser("add", help="add a server from the catalog")
    ma.add_argument("preset")
    ma.add_argument("--name", help="server name (default: the preset's)")
    ma.add_argument("--set", action="append", metavar="KEY=VALUE")
    ma.add_argument("--value-file", action="append", metavar="KEY=PATH", help="read a secret field from a file")
    ma.add_argument("--confirm-risk", action="store_true", help="accept a critical integration's risk")
    ma.add_argument("--yes", action="store_true", help="do not prompt; use defaults for missing fields")
    mx = msub.add_parser("add-custom", help="add any MCP server: a command, an npx/uvx package or a URL")
    mx.add_argument("name")
    src = mx.add_mutually_exclusive_group()
    src.add_argument("--command", help="full command line that starts a stdio server")
    src.add_argument("--npx", metavar="PACKAGE")
    src.add_argument("--uvx", metavar="PACKAGE")
    src.add_argument("--url", help="remote server URL")
    mx.add_argument("--transport", choices=["http", "sse"], default="http")
    mx.add_argument("--arg", action="append", help="extra argument (repeatable)")
    mx.add_argument("--env", action="append", metavar="KEY=VALUE")
    mx.add_argument("--header", action="append", metavar="'Name: value'")
    mx.add_argument("--client-id", help="pre-registered OAuth client ID")
    mx.add_argument("--client-secret-file", help="file holding the OAuth client secret")
    mx.add_argument("--callback-port", help="OAuth callback port registered with the client")
    for verb in ("login", "remove", "enable", "disable"):
        msub.add_parser(verb).add_argument("name")
    ac = sub.add_parser("access", help="what each model and sub-agent may do in Claude Code")
    acsub = ac.add_subparsers(dest="access_cmd", required=True)
    acsub.add_parser("show")
    who_help = "everyone, coordinator, a model alias or a sub-agent (model:NAME or agent:NAME if a name is both)"
    acs = acsub.add_parser("set", help="change some areas or add rules")
    acs.add_argument("who", help=who_help)
    acs.add_argument("areas", nargs="*", metavar="area=mode",
                     help=f"area: {', '.join(toolaccess.AREAS)}; mode: {', '.join(toolaccess.MODES)} or default")
    for kind, text in (("deny", "never allow"), ("ask", "always ask first"), ("allow", "allow although the area is refused")):
        acs.add_argument(f"--{kind}", action="append", metavar="RULE", help=f"{text}, e.g. 'Bash(git push *)'")
    acs.add_argument("--clear-rules", action="store_true", help="drop this entry's rules first")
    acr = acsub.add_parser("reset", help="back to thoth's defaults")
    acr.add_argument("who", nargs="?", default="", help=who_help + "; everything when left out")
    act = acsub.add_parser("test", help="what would happen to a tool call")
    act.add_argument("who", help=who_help)
    act.add_argument("tool", help="e.g. Bash, Edit, mcp__serena__replace_content")
    act.add_argument("argument", nargs="?", default="", help="the command, file path or URL")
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
    oi = hsub.add_parser("oidc", help="sign in through an OpenID Connect provider")
    oi.add_argument("state", nargs="?", choices=["on", "off"])
    oi.add_argument("--issuer", help="the provider's issuer URL, e.g. https://auth.example.com/application/o/thoth/")
    oi.add_argument("--client-id")
    oi.add_argument("--client-secret-file", help="file with the client secret (leave out for a public client)")
    oi.add_argument("--public-url", help="where you open the Hub, e.g. https://thoth.lan/hub/")
    oi.add_argument("--allowed-users", help="comma-separated user names, verified e-mail addresses or subject ids")
    oi.add_argument("--allowed-groups", help="comma-separated")
    oi.add_argument("--name", help="text on the sign-in button")
    oi.add_argument("--scopes", help="default: openid profile email")
    oi.add_argument("--user-claim", help="default: preferred_username")
    oi.add_argument("--groups-claim", help="default: groups")
    oi.add_argument("--password-login", choices=["on", "off"], help="off: only OIDC gets in while OIDC is on")
    oi.add_argument("--openwebui", choices=["on", "off"], help="set up Open WebUI's OIDC sign-in too (default on)")
    oi.add_argument("--openwebui-url", help="where you open Open WebUI, if not at the root of the Hub's address")
    oi.add_argument("--ca-file", help="CA certificate, if the provider's is not trusted by this machine")
    te = hsub.add_parser("terminal", help="root shell in the Hub (off by default)")
    te.add_argument("state", choices=["on", "off"])
    pf = sub.add_parser("perf", help="request speed, and what slows the local model down")
    pf.add_argument("range", nargs="?", choices=list(performance.RANGES), default="24h")
    pf.add_argument("--json", action="store_true")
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
                        "refresh": cmd_refresh,
                        "undo": cmd_undo, "browser-login": cmd_browser_login,
                        "cookie-refresh": cmd_cookie_refresh,
                        "enable": lambda p, a: cmd_toggle(p, a, True),
                        "disable": lambda p, a: cmd_toggle(p, a, False)}
            handlers[args.provider_cmd](paths, args)
        elif args.cmd in ("openwebui-mcp", "mcp-sync"):
            cmd_mcp_sync(paths, restart_bridge=getattr(args, "restart_bridge", False))
        elif args.cmd == "alias":
            cmd_alias(paths, args)
        elif args.cmd == "routing":
            cmd_routing(paths, args)
        elif args.cmd == "notify":
            cmd_notify(paths, args)
        elif args.cmd == "event":
            cmd_event(paths, args)
        elif args.cmd == "key":
            cmd_key(paths, args)
        elif args.cmd == "hub":
            cmd_hub(paths, args)
        elif args.cmd == "mcp":
            cmd_mcp(paths, args)
        elif args.cmd == "access":
            cmd_access(paths, args)
        elif args.cmd == "perf":
            data = performance.report(paths, args.range)
            print(json.dumps(data, indent=2) if args.json else performance.as_text(data))
    except AdminError as exc:
        print(f"error: {exc}", file=sys.stderr)
        if exc.fix:
            print(f"fix: {exc.fix}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
