"""Finds which models a provider actually serves, and lets the person pick.

Each provider kind is asked in its own way:
  gemini-web     Gemini-FastAPI's /v1/models (started by render)
  openai-compat  <base_url>/models
  claude-api     <base_url>/v1/models (Anthropic format)
  gemini-api     Google's model list
  oauth          the gateway's /v1/models, filtered by the template's model_filter
  copilot        the same, keeping the copilot/<model> entries (the account's own catalog)
"""

from __future__ import annotations

import difflib
import json
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx

from .paths import Paths
from .store import Provider

GEMINI_FASTAPI_URL = "http://127.0.0.1:8000/v1"
CLIPROXY_URL = "http://127.0.0.1:8317"


class DiscoveryError(Exception):
    pass


def _ids(payload: Any) -> list[str]:
    data = payload.get("data", payload.get("models", [])) if isinstance(payload, dict) else payload
    ids = []
    for item in data or []:
        model_id = item.get("id") or item.get("name") if isinstance(item, dict) else item
        if model_id:
            ids.append(str(model_id))
    return ids


def _get(url: str, headers: dict[str, str], wait_seconds: int = 0) -> Any:
    """GET with retries while a just-(re)started service comes up."""
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            response = httpx.get(url, headers=headers, timeout=15)
            if response.status_code < 300:
                return response.json()
            error = f"HTTP {response.status_code}: {response.text[:160]}"
            if response.status_code in (401, 403):
                raise DiscoveryError(f"{error} (the credential was rejected)")
        except httpx.HTTPError as exc:
            error = type(exc).__name__
        if time.monotonic() >= deadline:
            raise DiscoveryError(f"could not list models at {url}: {error}")
        time.sleep(2)


def discover(paths: Paths, provider: Provider, spec: dict[str, Any], secrets: dict[str, str]) -> list[str]:
    kind = spec["cliproxy"]["kind"]
    key_file = paths.credentials_dir / f"{provider.name}.key"
    key = key_file.read_text().strip() if key_file.exists() else ""
    base_url = (provider.base_url or spec["cliproxy"].get("base_url", "")).rstrip("/")

    if kind == "gemini-web":
        ids = _ids(_get(f"{GEMINI_FASTAPI_URL}/models",
                        {"authorization": f"Bearer {secrets.get('GEMINI_FASTAPI_KEY', '')}"}, wait_seconds=90))
    elif kind == "openai-compat":
        ids = _ids(_get(f"{base_url}/models", {"authorization": f"Bearer {key}"}))
    elif kind == "claude-api":
        ids = _ids(_get(f"{base_url or 'https://api.anthropic.com'}/v1/models",
                        {"x-api-key": key, "authorization": f"Bearer {key}", "anthropic-version": "2023-06-01"}))
    elif kind == "gemini-api":
        # The key goes in a header: error messages print the URL.
        payload = _get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200", {"x-goog-api-key": key})
        ids = [m["name"].removeprefix("models/") for m in payload.get("models", [])
               if "generateContent" in m.get("supportedGenerationMethods", [])]
    else:  # oauth: whatever the gateway now serves for this login
        ids = _ids(_get(f"{CLIPROXY_URL}/v1/models",
                        {"authorization": f"Bearer {secrets.get('CLIPROXY_CLIENT_KEY', '')}"}, wait_seconds=20))
        if kind == "copilot":  # Copilot's models are listed as copilot/<model>, per account
            ids = [i.removeprefix("copilot/") for i in ids if i.startswith("copilot/")]
        else:
            ids = [i for i in ids if "/" not in i]  # skip other providers' prefixed aliases
        pattern = spec.get("model_filter")
        if pattern:
            ids = [i for i in ids if re.search(pattern, i)]

    ids = sorted(set(ids))
    if not ids:
        raise DiscoveryError("the provider listed no models")
    return ids


def preselect(available: list[str], preferred: list[str]) -> list[str]:
    """The template's plan models that exist; all of them if none do."""
    chosen = [m for m in preferred if m in available]
    return chosen or list(available)


# ---------- what this account may use ----------

@dataclass
class Access:
    """What the account itself says about each model, where the provider tells us.

    blocked: model -> why this account can't use it (shown, but not selectable).
    extra:   model -> what it costs beyond the plan (selectable, never preselected).
    plan:    the account's real plan, in the template's plan names, when known."""
    blocked: dict[str, str] = field(default_factory=dict)
    extra: dict[str, str] = field(default_factory=dict)
    plan: str | None = None


@dataclass
class Detection:
    available: list[str]          # every model the provider lists, usable or not
    access: Access
    suggested: list[str]          # the plan's usable models, ticked by default

    @property
    def usable(self) -> list[str]:
        return [m for m in self.available if m not in self.access.blocked]


# GitHub's copilot_plan -> thoth's copilot plan names.
COPILOT_PLANS = {"free": "free", "individual": "pro", "individual_pro": "pro-plus",
                 "individual_max": "max", "business": "business", "enterprise": "business"}
# GitHub's copilot_plan -> the names its billing.restricted_to lists use
# (the same mapping CLIProxyAPI's auto.go applies).
COPILOT_BILLING_NAMES = {"individual": "pro", "individual_pro": "pro_plus", "individual_max": "max"}
COPILOT_PLAN_LABELS = {"free": "Free", "pro": "Pro", "pro_plus": "Pro+", "max": "Max",
                       "business": "Business", "enterprise": "Enterprise", "edu": "Education"}
# CLIProxyAPI 8.1.24 presents itself to GitHub as this Copilot CLI release; use the
# same identity so these calls look like the gateway's own. Keep in step with the pin.
COPILOT_CLI_VERSION = "1.0.117"
COPILOT_DEFAULT_API = "https://api.individual.githubcopilot.com"


def _copilot_headers(bearer: str, directory: bool = False) -> dict[str, str]:
    headers = {"user-agent": f"copilot/{COPILOT_CLI_VERSION} (linux v24.22.3) term/unknown",
               "accept": "application/json", "authorization": f"Bearer {bearer}"}
    if directory:
        headers.update({"editor-version": f"copilot-cli/{COPILOT_CLI_VERSION}",
                        "copilot-integration-id": "copilot-sdk", "x-github-api-version": "2026-09-21"})
    return headers


def _trusted_copilot_api(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and (parts.hostname or "").endswith(".githubcopilot.com") and not parts.username


def _copilot_get(url: str, bearer: str, directory: bool = False) -> Any:
    response = httpx.get(url, headers=_copilot_headers(bearer, directory), timeout=15, follow_redirects=False)
    response.raise_for_status()
    return response.json()


def _copilot_credential(paths: Paths, provider: Provider) -> dict[str, Any]:
    for name in provider.auth_files:
        try:
            data = json.loads((paths.cliproxy_auth_dir / name).read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("refresh_token"):
            return data
    return {}


def _copilot_session(credential: dict[str, Any]) -> tuple[str, str]:
    """A Copilot API token and base URL: the one the gateway saved while it is
    still fresh, otherwise a new exchange (as the gateway itself does)."""
    token, base = credential.get("access_token", ""), credential.get("base_url", "") or COPILOT_DEFAULT_API
    try:
        expires = datetime.fromisoformat(str(credential.get("expired", "")).replace("Z", "+00:00"))
    except ValueError:
        expires = datetime.min.replace(tzinfo=timezone.utc)
    if not token or expires.timestamp() < time.time() + 60:
        exchanged = _copilot_get("https://api.github.com/copilot_internal/v2/token", credential["refresh_token"])
        token = exchanged.get("token", "")
        base = (exchanged.get("endpoints") or {}).get("api") or base
    if not token or not _trusted_copilot_api(base):
        raise ValueError("no usable Copilot token")
    return token, base.rstrip("/")


def copilot_access(paths: Paths, provider: Provider) -> tuple[Access, list[str]]:
    """Reads the account's plan and its model directory straight from GitHub.

    Only called when a person adds the provider or picks models (never on a
    timer), with the gateway's own credential and identity. Returns the access
    notes and the chat models the directory lists."""
    credential = _copilot_credential(paths, provider)
    if not credential:
        raise ValueError("no Copilot credential file")
    raw_plan = str(_copilot_get("https://api.github.com/copilot_internal/user",
                                credential["refresh_token"]).get("copilot_plan") or "")
    token, base = _copilot_session(credential)
    directory = _copilot_get(f"{base}/models", token, directory=True).get("data") or []
    billing_name = COPILOT_BILLING_NAMES.get(raw_plan, raw_plan)
    access = Access(plan=COPILOT_PLANS.get(raw_plan))
    listed = []
    for model in directory:
        model_id = str(model.get("id") or "")
        capabilities = model.get("capabilities") or {}
        if not model_id or capabilities.get("type", "chat") != "chat" or model.get("model_picker_enabled") is False:
            continue
        listed.append(model_id)
        billing = model.get("billing") or {}
        restricted = billing.get("restricted_to") or []
        state = (model.get("policy") or {}).get("state", "")
        if restricted and billing_name and billing_name not in restricted:
            names = ", ".join(COPILOT_PLAN_LABELS.get(r, r) for r in restricted)
            access.blocked[model_id] = f"needs {names}"
        elif state not in ("", "enabled"):
            access.blocked[model_id] = "off for this account: enable it at github.com/settings/copilot (or ask your org admin)"
        elif billing.get("is_premium") or float(billing.get("multiplier") or 0) > 0:
            multiplier = billing.get("multiplier")
            access.extra[model_id] = f"uses premium requests x{multiplier:g}" if isinstance(multiplier, (int, float)) \
                else "uses premium requests"
    return access, listed


def detect(paths: Paths, provider: Provider, spec: dict[str, Any], secrets: dict[str, str]) -> Detection:
    """The models a provider serves, which ones this account may use, and the
    plan-based default ticks. Raises DiscoveryError when nothing can be listed."""
    available = discover(paths, provider, spec, secrets)
    access = Access()
    if spec["cliproxy"]["kind"] == "copilot":
        try:
            access, listed = copilot_access(paths, provider)
            # The gateway drops models the account can't use; list them too, disabled.
            available = sorted(set(available) | {m for m in listed if m in access.blocked})
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            print(f"Could not read this Copilot account's plan details ({type(exc).__name__}); "
                  "all listed models are treated as usable.", file=sys.stderr)
    plan = access.plan or provider.plan
    usable = [m for m in available if m not in access.blocked]
    included = [m for m in usable if m not in access.extra]
    if spec["cliproxy"]["kind"] == "copilot" and (access.blocked or access.extra or access.plan):
        # GitHub's own directory already tells what this plan includes.
        suggested = included or usable
    else:
        preferred = list((spec.get("plans") or {}).get(plan, []))
        suggested = [m for m in preselect(usable, preferred) if m not in access.extra] or included or usable
    return Detection(available=available, access=access, suggested=suggested)


def parse_selection(answer: str, available: list[str], default: list[str]) -> list[str]:
    """'' keeps the default, 'all' takes everything, '1,3-5' picks by number."""
    answer = answer.strip().lower()
    if not answer or answer == "*":
        return default
    if answer in ("a", "all"):
        return list(available)
    picked: list[str] = []
    for part in answer.replace(" ", "").split(","):
        if "-" in part:
            start, end = part.split("-", 1)
            numbers = range(int(start), int(end) + 1)
        else:
            numbers = [int(part)]
        for number in numbers:
            if not 1 <= number <= len(available):
                raise ValueError(f"{number} is not in the list")
            if available[number - 1] not in picked:
                picked.append(available[number - 1])
    return picked


def choose(available: list[str], default: list[str], interactive: bool,
           ask: Callable[[str], str] = input, out=None, access: Access | None = None) -> list[str]:
    if not interactive:
        return default
    out = out or sys.stdout
    access = access or Access()
    # Models the account can't use are shown without a number, so they can't be picked.
    selectable = [m for m in available if m not in access.blocked]
    print("Models this provider serves (* = preselected, $ = costs extra, x = not on this account):", file=out)
    index = 0
    for model in available:
        if model in access.blocked:
            print(f"  x     {model}  ({access.blocked[model]})", file=out)
            continue
        index += 1
        mark = "*" if model in default else "$" if model in access.extra else " "
        note = f"  ({access.extra[model]})" if model in access.extra else ""
        print(f"  {mark} {index:>2}) {model}{note}", file=out)
    while True:
        answer = ask("Use which? Enter (or *) keeps the * ones, 'all', or numbers like 1,3-5: ")
        try:
            picked = parse_selection(answer, selectable, default)
        except ValueError as exc:
            print(f"  {exc}; try again", file=out)
            continue
        if picked:
            return picked
        print("  pick at least one model", file=out)


def _stem(model: str) -> str:
    """A model's family without version numbers: gpt-5.6-terra -> gpt-terra."""
    return re.sub(r"-+", "-", re.sub(r"[\d.]+", "", model)).strip("-")


def remap_offers(offers: dict[str, Any], chosen: list[str]) -> dict[str, str]:
    """Router alias -> model, from the template's offers and the chosen models.

    A template offer is one model or a list in order of preference. The first
    chosen one wins ("*" = the first chosen model); else a chosen model of the
    same family (a newer release of it); else the alias is left out, rather than handed to an unrelated model
    (a Fable alias must not quietly become Haiku)."""
    mapped = {}
    for alias, wanted in offers.items():
        candidates = [wanted] if isinstance(wanted, str) else list(wanted or [])
        # "*" stands for the first chosen model (for providers whose model
        # names differ per account, like Gemini Web).
        model = next((m for m in candidates if m in chosen or (m == "*" and chosen)), None)
        if model == "*":
            model = chosen[0]
        if model is None:
            stems = {_stem(m) for m in candidates if m != "*"}
            model = next((m for m in chosen if _stem(m) in stems), None)
        if model:
            mapped[alias] = model
    return mapped


# ---------- refreshing the choice ----------

def model_family(model: str) -> tuple[str, tuple[int, ...]]:
    """Splits a model name into its family and version.

    claude-opus-5-5 -> ("claude-opus", (5, 5)). Release dates and build numbers
    are ignored, and sizes such as 70b stay in the family, so a larger or
    smaller model never counts as a newer version."""
    family, version = [], []
    for part in re.sub(r"\d{4}-\d{2}-\d{2}", "", model).split("-"):
        if re.fullmatch(r"\d{3,}", part):  # a date or build number
            continue
        # Plain numbers (5, 5.6) and a name with its version attached (qwen3, o4).
        match = re.fullmatch(r"(.*?[A-Za-z])?(\d+(?:\.\d+)*)", part)
        if match:
            version += [int(n) for n in match[2].split(".")]
            part = match[1] or ""
        if part:
            family.append(part)
    while version and version[-1] == 0:  # 3.0 is 3
        version.pop()
    return "-".join(family), tuple(version)


@dataclass
class Refresh:
    """What a refresh changes for one provider."""
    models: list[str]                       # the new choice
    offers: dict[str, str]                  # router alias -> model
    added: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    unlisted: list[str] = field(default_factory=list)  # gone, but nothing can take their place
    moved: dict[str, tuple[str, str]] = field(default_factory=dict)  # alias -> (old, new)


def refresh_choice(found: Detection, models: list[str], offers: dict[str, str]) -> Refresh:
    """Brings a provider's chosen models up to date without asking.

    Only newer versions of models already in use are added, never one that
    costs extra. A model the provider no longer lists is dropped only when
    another version replaces it, so an alias is never left without its target.
    An alias follows to the newest version, unless it was kept on an older one
    while a newer one was already in use."""
    usable = set(found.usable)
    free = [m for m in found.usable if m not in found.access.extra]
    result = Refresh(models=[], offers=dict(offers))
    replacement: dict[str, str] = {}
    for model in models:
        family, version = model_family(model)
        in_use = [m for m in models if m in usable and model_family(m)[0] == family]
        candidates = [m for m in dict.fromkeys(in_use + free) if model_family(m)[0] == family]
        newest = max(candidates, key=lambda m: model_family(m)[1], default=None)
        listed = model in usable
        if newest and newest != model:
            # Kept on an older version on purpose if a newer one was already in use.
            kept_back = any(model_family(m)[1] > version for m in in_use)
            if not listed or (model_family(newest)[1] > version and not kept_back):
                replacement[model] = newest
        if listed or not newest:
            result.models.append(model)
            if not listed:
                result.unlisted.append(model)
        else:
            result.dropped.append(model)
    for new in replacement.values():
        if new not in result.models:
            result.models.append(new)
            result.added.append(new)
    for alias, old in offers.items():
        if old in replacement:
            result.offers[alias] = replacement[old]
            result.moved[alias] = (old, replacement[old])
    return result
