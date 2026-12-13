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
import re
import sys
import time
from typing import Any, Callable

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
        payload = _get(f"https://generativelanguage.googleapis.com/v1beta/models?key={key}&pageSize=200", {})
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
           ask: Callable[[str], str] = input, out=None) -> list[str]:
    if not interactive:
        return default
    out = out or sys.stdout
    print("Models this provider serves (* = preselected):", file=out)
    for index, model in enumerate(available, 1):
        print(f"  {'*' if model in default else ' '} {index:>2}) {model}", file=out)
    while True:
        answer = ask("Use which? Enter (or *) keeps the * ones, 'all', or numbers like 1,3-5: ")
        try:
            picked = parse_selection(answer, available, default)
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
