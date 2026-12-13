import json
import subprocess
import sys
import textwrap
from pathlib import Path

from thoth_router import geministatus

LAUNCHER = Path(__file__).resolve().parents[2] / "templates" / "gemini-fastapi" / "launch.py"


def test_overlay_marks_refused_cookies_failing(tmp_path):
    status = tmp_path / "status.json"
    status.write_text(json.dumps({"clients": {"gemini-web": {"ok": False, "error": "AuthError: expired"},
                                              "other": {"ok": True}}}))
    rows = [{"name": "gemini-web", "type": "gemini-web", "state": "ok"},
            {"name": "other", "type": "gemini-web", "state": "ok"},
            {"name": "claude", "type": "claude", "state": "ok"}]
    out = geministatus.overlay(rows, status)
    assert out[0]["state"] == "failing" and "thoth provider reauth gemini-web" in out[0]["last_error"]
    assert out[1]["state"] == "ok" and out[2]["state"] == "ok"
    assert geministatus.refused(tmp_path / "missing.json") == {}


def test_launcher_keeps_serving_when_no_client_signs_in(tmp_path):
    """A fake Gemini-FastAPI whose only client fails: upstream would raise at start."""
    app = tmp_path / "app" / "services"
    app.mkdir(parents=True)
    (tmp_path / "app" / "__init__.py").write_text("")
    (app / "__init__.py").write_text("")
    (app / "client.py").write_text(textwrap.dedent("""
        class GeminiClientWrapper:
            def __init__(self, id): self.id = id
            async def init(self): raise RuntimeError("Google refused the cookies")
    """))
    (app / "pool.py").write_text(textwrap.dedent("""
        from .client import GeminiClientWrapper
        class GeminiClientPool:
            async def init(self):
                try:
                    await GeminiClientWrapper("gemini-web").init()
                except Exception:
                    pass
                raise RuntimeError("Failed to initialize any Gemini clients")
    """))
    (tmp_path / "run.py").write_text(textwrap.dedent("""
        import asyncio
        from app.services.pool import GeminiClientPool
        asyncio.run(GeminiClientPool().init())
        print("SERVING")
    """))
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "loguru.py").write_text("class _L:\n    def __getattr__(self, n): return lambda *a, **k: None\nlogger = _L()\n")
    status = tmp_path / "run" / "status.json"
    result = subprocess.run([sys.executable, str(LAUNCHER)], cwd=tmp_path, capture_output=True, text=True,
                            env={"PYTHONPATH": str(stubs), "THOTH_GEMINI_STATUS": str(status)}, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "SERVING" in result.stdout
    data = json.loads(status.read_text())
    assert data["clients"]["gemini-web"]["ok"] is False and "refused" in data["clients"]["gemini-web"]["error"]
