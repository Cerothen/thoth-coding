"""providers.yaml (no secrets), the provider catalog and change backups."""

from __future__ import annotations

import shutil
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .paths import Paths, write_private


class AdminError(Exception):
    """A user-facing error with a fix hint."""

    def __init__(self, message: str, fix: str = ""):
        super().__init__(message)
        self.fix = fix


@dataclass
class Provider:
    name: str
    type: str
    plan: str
    tier: int
    weight: int = 0
    enabled: bool = True
    privacy_ok: bool = True
    models: list[str] = field(default_factory=list)
    base_url: str = ""
    auth_files: list[str] = field(default_factory=list)
    # Router alias -> model, when the chosen models differ from the template's.
    offers: dict[str, str] = field(default_factory=dict)
    added_at: str = ""
    # Metered pricing in USD per 1M tokens, and a prepaid balance to count down (both optional).
    price_in: float = 0.0
    price_out: float = 0.0
    prepaid: float = 0.0
    prepaid_since: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Provider":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


def load_catalog(paths: Paths) -> dict[str, dict[str, Any]]:
    catalog: dict[str, dict[str, Any]] = {}
    for file in sorted(paths.catalog_dir.glob("*.yaml")):
        spec = yaml.safe_load(file.read_text())
        catalog[spec["type"]] = spec
    return catalog


# Stored in offers when every alias was taken off a provider by hand, so an
# empty list does not fall back to the template's offers.
NO_OFFERS = "__none__"


def provider_offers(spec: dict[str, Any], provider: Provider) -> dict[str, str]:
    if provider.offers:
        return {alias: model for alias, model in provider.offers.items() if alias != NO_OFFERS}
    # Template offers can list candidates; take the first this provider has.
    from .discover import remap_offers
    return remap_offers(spec.get("offers") or {}, plan_models(spec, provider))


def test_model(spec: dict[str, Any], provider: Provider) -> str:
    """The template's cheap test model if this provider has it, else its first model."""
    models = plan_models(spec, provider)
    preferred = spec.get("test_model") or ""
    if preferred in models or not models:
        return preferred
    return models[0]


def plan_models(spec: dict[str, Any], provider: Provider) -> list[str]:
    if provider.models:
        return provider.models
    return list((spec.get("plans") or {}).get(provider.plan, []))


def load_providers(paths: Paths) -> list[Provider]:
    if not paths.providers_file.exists():
        return []
    data = yaml.safe_load(paths.providers_file.read_text()) or {}
    return [Provider.from_dict(p) for p in data.get("providers", [])]


def save_providers(paths: Paths, providers: list[Provider]) -> None:
    content = yaml.safe_dump({"version": 1, "providers": [asdict(p) for p in providers]}, sort_keys=False)
    write_private(paths.providers_file, content, 0o644)


def find(providers: list[Provider], name: str) -> Provider:
    for provider in providers:
        if provider.name == name:
            return provider
    raise AdminError(f"no provider named '{name}'", "list them with: thoth provider list")


def backup(paths: Paths, reason: str) -> Path:
    """Copies providers.yaml and every generated file into a timestamped dir."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = paths.backups_dir / f"{stamp}-{reason}"
    suffix = 1
    while target.exists():
        suffix += 1
        target = paths.backups_dir / f"{stamp}-{reason}-{suffix}"
    target.mkdir(parents=True, mode=0o700)
    for source in (paths.providers_file, paths.routes_file, paths.cliproxy_config, paths.gemini_env):
        if source.exists():
            shutil.copy2(source, target / source.name)
    # Hand-set routing and alias changes: undo restores them, or removes them
    # when they did not exist yet.
    absent = []
    for source in (paths.routing_file, paths.alias_changes_file):
        if source.exists():
            shutil.copy2(source, target / source.name)
        else:
            absent.append(source.name)
    (target / "absent.txt").write_text("".join(f"{name}\n" for name in absent))
    return target


def latest_backup(paths: Paths) -> Path | None:
    if not paths.backups_dir.exists():
        return None
    candidates = sorted(p for p in paths.backups_dir.iterdir() if p.is_dir())
    return candidates[-1] if candidates else None
