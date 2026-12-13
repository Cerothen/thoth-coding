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
    assert openwebui.register(db, entry) is True
    rows = stored(db)
    assert rows[0] == mine
    assert rows[1]["info"]["id"] == "thoth" and rows[1]["key"] == "thk-abc" and rows[1]["type"] == "mcp"
    # Idempotent; a new key replaces the old entry instead of adding one.
    assert openwebui.register(db, entry) is False
    assert openwebui.register(db, openwebui.thoth_connection("thk-new")) is True
    assert [r["info"]["id"] for r in stored(db)] == ["mine", "thoth"] and stored(db)[1]["key"] == "thk-new"


def test_keeps_thoth_switched_off_and_inserts_a_missing_row(tmp_path):
    db = tmp_path / "webui.db"
    make_db(db)
    assert openwebui.register(db, openwebui.thoth_connection("k")) is True
    rows = stored(db)
    rows[0]["config"]["enable"] = False
    con = sqlite3.connect(db)
    con.execute("UPDATE config SET value = ? WHERE key = ?", (json.dumps(rows), openwebui.CONFIG_KEY))
    con.commit()
    con.close()
    openwebui.register(db, openwebui.thoth_connection("k2"))
    assert stored(db)[0]["config"]["enable"] is False and stored(db)[0]["key"] == "k2"


def test_register_from_paths_skips_until_open_webui_has_started(thoth_dirs):
    assert openwebui.register_from_paths(thoth_dirs).startswith("skipped")


def test_cliproxy_management_is_remote_behind_caddy(thoth_dirs):
    assert build_cliproxy_config(thoth_dirs, [], {}, {}, behind_caddy=True)["management"]["allow-remote"] is True
    assert build_cliproxy_config(thoth_dirs, [], {}, {})["management"]["allow-remote"] is False
