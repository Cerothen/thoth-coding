"""Shared fixtures: a throwaway /etc/thoth + /var/lib/thoth layout."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def thoth_dirs(tmp_path, monkeypatch):
    etc, var, home = tmp_path / "etc", tmp_path / "var", tmp_path / "home"
    etc.mkdir()
    var.mkdir()
    home.mkdir()
    shutil.copytree(REPO_ROOT / "providers.d", home / "providers.d")
    shutil.copytree(REPO_ROOT / "mcp.d", home / "mcp.d")
    shutil.copytree(REPO_ROOT / "templates", home / "templates")
    (etc / "secrets.env").write_text(
        "CLIPROXY_CLIENT_KEY=client-key\nCLIPROXY_MANAGEMENT_KEY=mgmt\nGEMINI_FASTAPI_KEY=gem\n")
    (etc / "thoth.env").write_text("THOTH_BIND=0.0.0.0\nTHOTH_DEV_USER=coder\n")
    monkeypatch.setenv("THOTH_ETC", str(etc))
    monkeypatch.setenv("THOTH_VAR", str(var))
    monkeypatch.setenv("THOTH_HOME", str(home))
    from thoth_router.admin.paths import Paths
    return Paths.from_env()
