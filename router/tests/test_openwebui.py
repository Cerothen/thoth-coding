import json
import sqlite3

from thoth_router.admin import openwebui
from thoth_router.admin.render import build_cliproxy_config


def make_db(path, connections=None):
    con = sqlite3.connect(path)
    # The per-key table Open WebUI 0.14 creates.
    con.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value JSON NOT NULL, updated_at BIGINT)")
    if connections is not None:
        con.execute("INSERT INTO config VALUES (?, ?, 0)", (openwebui.CONFIG_KEY, json.dumps(connections)))
    con.commit()
    con.close()


def stored(path):
    con = sqlite3.connect(path)
    value = con.execute("SELECT value FROM config WHERE key = ?", (openwebui.CONFIG_KEY,)).fetchone()[0]
    con.close()
    return json.loads(value)


def test_registers_thoth_and_keeps_the_users_own_servers(tmp_path):
    db = tmp_path / "webui.db"
    mine = {"type": "mcp", "url": "https://example.test/mcp", "info": {"id": "mine"}}
    make_db(db, [mine])
    entry = openwebui.thoth_connection("thk-abc")
    assert openwebui.write_connections(db, [entry]) == (True, False)  # MCP only: no restart needed
    rows = stored(db)
    assert rows[0] == mine
    assert rows[1]["info"]["id"] == "thoth" and rows[1]["key"] == "thk-abc" and rows[1]["type"] == "mcp"
    # Idempotent; a new key replaces the old entry instead of adding one.
    assert openwebui.write_connections(db, [entry]) == (False, False)
    assert openwebui.write_connections(db, [openwebui.thoth_connection("thk-new")])[0] is True
    assert [r["info"]["id"] for r in stored(db)] == ["mine", "thoth"] and stored(db)[1]["key"] == "thk-new"


def test_bridged_servers_come_and_go_as_native_mcp_without_restarts(tmp_path):
    db = tmp_path / "webui.db"
    make_db(db)
    first = [openwebui.thoth_connection("k"), openwebui.bridged_connection("memory", "mk")]
    assert openwebui.write_connections(db, first) == (True, False)  # MCP connections are read live
    rows = stored(db)
    assert rows[1]["type"] == "mcp" and rows[1]["url"] == "http://127.0.0.1:8811/servers/memory/mcp"
    assert rows[1]["auth_type"] == "bearer" and rows[1]["key"] == "mk"
    # Switched off by the user in Open WebUI: stays off after the next sync.
    rows[1]["config"]["enable"] = False
    con = sqlite3.connect(db)
    con.execute("UPDATE config SET value = ? WHERE key = ?", (json.dumps(rows), openwebui.CONFIG_KEY))
    con.commit()
    con.close()
    assert openwebui.write_connections(db, first) == (False, False)
    assert stored(db)[1]["config"]["enable"] is False
    # Removed from Claude Code: removed from Open WebUI.
    assert openwebui.write_connections(db, first[:1]) == (True, False)
    assert [r["info"]["id"] for r in stored(db)] == ["thoth"]


def test_moving_off_the_old_openapi_bridge_restarts_open_webui_once(tmp_path):
    db = tmp_path / "webui.db"
    old = {"type": "openapi", "url": "http://127.0.0.1:8811/memory", "path": "openapi.json",
           "config": {"enable": True}, "info": {"id": "thoth-mcp-memory", "name": "memory"}}
    make_db(db, [old])
    assert openwebui.write_connections(db, [openwebui.bridged_connection("memory", "mk")]) == (True, True)
    assert stored(db)[0]["type"] == "mcp"


def test_plan_splits_servers_by_transport():
    config, native, via = openwebui.plan({
        "thoth": {"type": "http", "url": "http://127.0.0.1:4000/mcp"},
        "memory": {"type": "stdio", "command": "npx", "args": ["-y", "m"], "env": {"A": "1"}},
        "legacy": {"command": "uvx", "args": ["x"]},
        "linear": {"type": "http", "url": "https://mcp.linear.app/mcp", "headers": {"Authorization": "Bearer t"}},
        "events": {"type": "sse", "url": "https://example.test/sse"},
        "slack": {"type": "http", "url": "https://mcp.slack.com/mcp", "oauth": {"clientId": "x"}},
        "playwright-insecure": {"type": "stdio", "command": "npx", "args": ["@playwright/mcp", "--ignore-https-errors"]},
    })
    assert sorted(config["mcpServers"]) == ["events", "legacy", "memory"]
    assert config["mcpServers"]["memory"] == {"command": "npx", "args": ["-y", "m"], "env": {"A": "1"}}
    assert config["mcpServers"]["events"] == {"command": openwebui.BRIDGE_PROXY, "args": ["https://example.test/sse"]}
    assert [name for name, _ in native] == ["linear"]
    assert via["thoth"].startswith("native") and via["slack"].startswith("skipped")
    assert via["playwright-insecure"].startswith("skipped")  # Open WebUI cannot ask before each site
    entry = openwebui.native_connection("linear", dict(native)["linear"])
    assert entry["headers"] == {"Authorization": "Bearer t"} and entry["type"] == "mcp"


def test_sync_writes_bridge_config_and_registers(thoth_dirs, monkeypatch):
    calls = []
    monkeypatch.setattr(openwebui, "_claude_servers", lambda user: {
        "memory": {"type": "stdio", "command": "npx", "args": ["m"]}})
    monkeypatch.setattr(openwebui, "_unit_exists", lambda unit: True)
    monkeypatch.setattr(openwebui, "_systemctl", lambda *a: calls.append(a) or (1 if a[0] == "is-active" else 0))
    monkeypatch.setattr(openwebui, "_unit_state", lambda unit: "inactive")
    monkeypatch.setattr(openwebui, "_wait_for_bridge", lambda names, key, timeout=120: [])
    thoth_dirs.secrets_file.write_text("MCPO_API_KEY=mk\nROUTER_KEY_open_webui=rk\n")
    (thoth_dirs.var / "open-webui").mkdir()
    make_db(thoth_dirs.var / "open-webui" / "webui.db", [])
    report = openwebui.sync(thoth_dirs)
    assert json.loads((thoth_dirs.etc / "mcpo" / "config.json").read_text())["mcpServers"]["memory"]["command"] == "npx"
    assert ("restart", "--no-block", "thoth-mcpo") in calls
    ids = [r["info"]["id"] for r in stored(thoth_dirs.var / "open-webui" / "webui.db")]
    assert ids == ["thoth", "thoth-mcp-memory"] and report["servers"]["memory"] == "bridge"
    assert json.loads(openwebui.status_file(thoth_dirs).read_text())["servers"]["memory"] == "bridge"
    con = sqlite3.connect(thoth_dirs.var / "open-webui" / "webui.db")
    defaults = json.loads(con.execute("SELECT value FROM config WHERE key = 'models.default_metadata'").fetchone()[0])
    assert defaults["toolIds"] == ["server:mcp:thoth", "server:mcp:thoth-mcp-memory"]


def test_sync_before_open_webui_started(thoth_dirs, monkeypatch):
    monkeypatch.setattr(openwebui, "_claude_servers", lambda user: {})
    monkeypatch.setattr(openwebui, "_unit_exists", lambda unit: False)
    assert "not started" in openwebui.sync(thoth_dirs)["notes"][0]


def test_cliproxy_management_is_remote_behind_caddy(thoth_dirs):
    assert build_cliproxy_config(thoth_dirs, [], {}, {}, behind_caddy=True)["management"]["allow-remote"] is True
    assert build_cliproxy_config(thoth_dirs, [], {}, {})["management"]["allow-remote"] is False


def test_playwright_is_bridged_through_the_screenshot_relay():
    config, _, _ = openwebui.plan({
        "playwright": {"type": "stdio", "command": "npx", "args": ["-y", "@playwright/mcp@0.0.87", "--headless"]},
        "memory": {"type": "stdio", "command": "npx", "args": ["-y", "m"]},
    }, ["/py", "/relay.py"])
    pw = config["mcpServers"]["playwright"]
    assert pw["command"] == "/py" and pw["args"] == ["/relay.py", "npx", "-y", "@playwright/mcp@0.0.87", "--headless"]
    assert config["mcpServers"]["memory"]["command"] == "npx"
    unwrapped, _, _ = openwebui.plan({"playwright": {"type": "stdio", "command": "npx", "args": ["@playwright/mcp"]}})
    assert unwrapped["mcpServers"]["playwright"]["command"] == "npx"


def test_tool_selections_follow_the_move_to_mcp(tmp_path):
    db = tmp_path / "webui.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE model (id TEXT, meta JSON)")
    con.execute("CREATE TABLE automation (id TEXT, data JSON)")
    meta = {"toolIds": ["server:thoth-mcp-playwright", "server:mcp:thoth", "server:mine"]}
    con.execute("INSERT INTO model VALUES ('m', ?)", (json.dumps(meta),))
    con.execute("INSERT INTO automation VALUES ('a', ?)", (json.dumps({"action": {"tool_ids": ["server:thoth-mcp-fetch"]}}),))
    con.commit()
    con.close()
    assert openwebui.migrate_tool_ids(db) == 2
    assert openwebui.migrate_tool_ids(db) == 0
    con = sqlite3.connect(db)
    assert json.loads(con.execute("SELECT meta FROM model").fetchone()[0])["toolIds"] == [
        "server:mcp:thoth-mcp-playwright", "server:mcp:thoth", "server:mine"]
    assert "server:mcp:thoth-mcp-fetch" in con.execute("SELECT data FROM automation").fetchone()[0]


def test_thoth_tools_are_on_by_default_for_every_model(tmp_path):
    db = tmp_path / "webui.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER)")
    con.execute("INSERT INTO config VALUES ('models.default_metadata', ?, 0)",
                (json.dumps({"capabilities": {"vision": True}, "toolIds": ["server:mine", "server:mcp:thoth-mcp-old"]}),))
    con.commit()
    con.close()
    ids = ["server:mcp:thoth", "server:mcp:thoth-mcp-playwright"]
    assert openwebui.write_default_tools(db, ids) is True
    assert openwebui.write_default_tools(db, ids) is False
    con = sqlite3.connect(db)
    value = json.loads(con.execute("SELECT value FROM config WHERE key = 'models.default_metadata'").fetchone()[0])
    assert value == {"capabilities": {"vision": True}, "toolIds": ["server:mine"] + ids}


def test_web_search_uses_searxng_unless_another_engine_is_set(tmp_path):
    db = tmp_path / "webui.db"
    make_db(db, [])
    con = sqlite3.connect(db)
    con.execute("INSERT INTO config VALUES ('web.search.engine', '\"\"', 0)")
    con.execute("INSERT INTO config VALUES ('web.search.enable', 'false', 0)")
    con.commit()
    con.close()
    assert openwebui.write_web_search(db) is True
    assert openwebui.write_web_search(db) is False
    con = sqlite3.connect(db)
    values = dict(con.execute("SELECT key, value FROM config WHERE key LIKE 'web.search.%'").fetchall())
    con.close()
    assert json.loads(values["web.search.engine"]) == "searxng"
    assert json.loads(values["web.search.enable"]) is True
    assert json.loads(values["web.search.searxng_query_url"]) == "http://127.0.0.1:8888/search"

    other = tmp_path / "other.db"
    make_db(other, [])
    con = sqlite3.connect(other)
    con.execute("INSERT INTO config VALUES ('web.search.engine', '\"brave\"', 0)")
    con.commit()
    con.close()
    assert openwebui.write_web_search(other) is False


def test_sync_leaves_a_starting_bridge_alone(thoth_dirs, monkeypatch):
    calls = []
    monkeypatch.setattr(openwebui, "_claude_servers", lambda user: {
        "memory": {"type": "stdio", "command": "npx", "args": ["m"]}})
    monkeypatch.setattr(openwebui, "_unit_exists", lambda unit: True)
    monkeypatch.setattr(openwebui, "_systemctl", lambda *a: calls.append(a) or 0)
    monkeypatch.setattr(openwebui, "_wait_for_bridge", lambda names, key, timeout=120: [])
    thoth_dirs.secrets_file.write_text("MCPO_API_KEY=mk\n")
    openwebui.sync(thoth_dirs)  # writes the bridge config: restarts
    assert ("restart", "--no-block", "thoth-mcpo") in calls
    calls.clear()
    monkeypatch.setattr(openwebui, "_unit_state", lambda unit: "activating")
    openwebui.sync(thoth_dirs, restart_bridge=True)  # same config, bridge still starting
    assert ("restart", "--no-block", "thoth-mcpo") not in calls
