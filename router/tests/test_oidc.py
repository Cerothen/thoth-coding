"""Hub sign-in through OpenID Connect, against a small provider of our own."""

from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlsplit

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from thoth_router import hubconfig
from thoth_router.admin import cli, openwebui_oidc
from thoth_router.admin.paths import read_env_file
from thoth_router.agent import handoff

from test_hub import CSRF, hub, sign_in  # noqa: F401  (hub is a fixture)

SECRET = "s3cret/with+signs"


class Provider:
    """Answers discovery, keys, token and userinfo. `claims` and `userinfo` are per test."""

    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.signing_key, self.algorithm = self.key, "RS256"
        self.claims, self.userinfo = {"sub": "id-1", "preferred_username": "alice"}, {"sub": "id-1"}
        self.request = {}  # the query of the last authorization request
        self.token_calls = 0
        self.secret = SECRET
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self, data, status=200):
                body = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                base = provider.issuer
                if self.path.endswith("/openid-configuration"):
                    self.answer({"issuer": base, "authorization_endpoint": base + "/authorize",
                                 "token_endpoint": base + "/token", "jwks_uri": base + "/jwks",
                                 "userinfo_endpoint": base + "/userinfo"})
                elif self.path == "/jwks":
                    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(provider.key.public_key()))
                    self.answer({"keys": [{**public, "kid": "k1", "use": "sig"}]})
                else:
                    self.answer(provider.userinfo)

            def do_POST(self):
                form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["content-length"])).decode()).items()}
                provider.token_calls += 1
                challenge = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest())
                expected = base64.b64encode(f"thoth:{quote(provider.secret, safe='')}".encode()).decode()
                if (challenge.rstrip(b"=").decode() != provider.request["code_challenge"]
                        or self.headers["authorization"] != "Basic " + expected
                        or form["redirect_uri"] != provider.request["redirect_uri"]):
                    return self.answer({"error": "invalid_grant"}, 400)
                now = int(time.time())
                claims = {"iss": provider.issuer, "aud": "thoth", "iat": now, "exp": now + 300,
                          "nonce": provider.request["nonce"], **provider.claims}
                self.answer({"access_token": "at", "token_type": "Bearer", "id_token": jwt.encode(
                    claims, provider.signing_key, provider.algorithm, headers={"kid": "k1"})})

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.issuer = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def provider(hub):  # noqa: F811
    fake = Provider()
    configure(hub, fake, allowed_users=["alice"])
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


def configure(hub, fake, **changes):  # noqa: F811
    body = {"enabled": True, "issuer": fake.issuer, "client_id": "thoth", "client_secret": SECRET,
            "public_url": "http://hub.test/", "name": "Home <SSO>", **changes}
    sign_in(hub)
    response = hub.post("/hub/api/oidc", json=body, headers=CSRF)
    hub.post("/hub/logout")
    return response


def go_to_provider(hub, fake, query=""):  # noqa: F811
    response = hub.get("/oidc/login" + query, follow_redirects=False)
    assert response.status_code == 303
    fake.request = {k: v[0] for k, v in parse_qs(urlsplit(response.headers["location"]).query).items()}
    return fake.request["state"]


def come_back(hub, state, **extra):  # noqa: F811
    return hub.get("/oidc/callback", params={"code": "c0de", "state": state, **extra})


def test_sign_in_through_the_provider(hub, provider):  # noqa: F811
    page = hub.get("/").text
    assert "http://hub.test/oidc/login" in page and "Home &lt;SSO&gt;" in page and "{{" not in page
    state = go_to_provider(hub, provider)
    assert provider.request["redirect_uri"] == "http://hub.test/oidc/callback"
    assert provider.request["code_challenge_method"] == "S256"
    response = come_back(hub, state)
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    me = hub.get("/hub.json").json()["me"]
    assert (me["user"], me["method"]) == ("alice", "oidc")
    # A code can't be used twice, and signing out works as for a password.
    hub.post("/hub/logout")
    assert come_back(hub, state).status_code == 401
    assert hub.get("/hub.json").status_code == 401


def test_answer_for_another_browser_is_refused(hub, provider):  # noqa: F811
    state = go_to_provider(hub, provider)
    hub.cookies.clear()
    response = come_back(hub, state)
    assert response.status_code == 401 and "another browser" in response.text
    assert provider.token_calls == 0
    assert '<base href="../">' in response.text  # the page still works from the deeper URL


@pytest.mark.parametrize("claims, problem", [
    ({"nonce": "other"}, "another sign-in"),
    ({"aud": "someone-else"}, "not valid"),
    ({"iss": "https://evil.test"}, "not valid"),
    ({"exp": int(time.time()) - 3600}, "not valid"),
    ({"aud": ["thoth", "x"], "azp": "x"}, "another client"),
    ({"preferred_username": "mallory"}, "not on the Hub"),
    ({"preferred_username": "mallory", "email": "alice", "email_verified": False}, "not on the Hub"),
])
def test_bad_tokens_and_strangers_are_refused(hub, provider, claims, problem):  # noqa: F811
    provider.claims.update(claims)
    response = come_back(hub, go_to_provider(hub, provider))
    assert response.status_code == 401 and problem in response.text
    assert hub.get("/hub.json").status_code == 401


def test_token_signatures(hub, provider):  # noqa: F811
    provider.signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert come_back(hub, go_to_provider(hub, provider)).status_code == 401
    provider.signing_key, provider.algorithm = None, "none"
    assert come_back(hub, go_to_provider(hub, provider)).status_code == 401
    provider.signing_key, provider.algorithm = "wrong secret", "HS256"
    assert come_back(hub, go_to_provider(hub, provider)).status_code == 401
    provider.signing_key = SECRET  # Authentik without a signing key
    assert come_back(hub, go_to_provider(hub, provider)).status_code == 200


def test_groups_from_userinfo(hub, provider):  # noqa: F811
    configure(hub, provider, allowed_users=[], allowed_groups=["admins"])
    provider.userinfo = {"sub": "id-1", "groups": ["devs"]}
    assert come_back(hub, go_to_provider(hub, provider)).status_code == 401
    provider.userinfo = {"sub": "someone-else", "groups": ["admins"]}
    assert come_back(hub, go_to_provider(hub, provider)).status_code == 401
    provider.userinfo = {"sub": "id-1", "groups": ["admins"]}
    assert come_back(hub, go_to_provider(hub, provider)).status_code == 200


def test_provider_error_is_shown_escaped(hub, provider):  # noqa: F811
    state = go_to_provider(hub, provider)
    page = hub.get("/oidc/callback", params={"state": state, "error": "access_denied",
                                             "error_description": "<script>no</script>"})
    assert page.status_code == 401 and "&lt;script&gt;no" in page.text and "<script>no" not in page.text


def test_settings_are_checked_and_private(hub, provider):  # noqa: F811
    assert hub.get("/hub/api/oidc").status_code == 401
    assert hub.post("/hub/api/oidc", json={"enabled": False}, headers=CSRF).status_code == 401
    assert configure(hub, provider, allowed_users=[]).status_code == 400  # would let everyone in
    assert configure(hub, provider, issuer="http://auth.lan").status_code == 400
    assert configure(hub, provider, issuer=provider.issuer + "/nothing").status_code == 400
    sign_in(hub)
    shown = hub.get("/hub/api/oidc")
    assert shown.json()["has_secret"] and SECRET not in shown.text
    assert shown.json()["allowed_users"] == ["alice"]  # refused changes were not saved
    assert SECRET not in (hub.paths.etc / "hub.yaml").read_text()
    assert hub.paths.secrets_file.stat().st_mode & 0o777 == 0o600
    # Saving without a secret keeps the stored one and the other secrets.
    hub.post("/hub/api/oidc", json={"enabled": False}, headers=CSRF)
    stored = read_env_file(hub.paths.secrets_file)
    assert stored["HUB_OIDC_CLIENT_SECRET"] == SECRET and stored["CLIPROXY_MANAGEMENT_KEY"] == "mgmt"
    hub.post("/hub/logout")
    assert "oidc/login" not in hub.get("/").text
    assert hub.get("/oidc/login").status_code == 404


def test_password_form_is_hidden_when_off(hub, provider):  # noqa: F811
    assert "<div hidden>" not in hub.get("/").text
    config = hubconfig.load(hub.paths.etc / "hub.yaml")
    config["login_users"] = []
    hubconfig.save(hub.paths.etc / "hub.yaml", config)
    assert "<div hidden>" in hub.get("/").text


def test_cli_sets_oidc(thoth_dirs, tmp_path, capsys):
    with pytest.raises(SystemExit):
        cli.main(["hub", "oidc", "on", "--issuer", "https://auth.test"])
    secret = tmp_path / "secret"
    secret.write_text(SECRET + "\n")
    cli.main(["hub", "oidc", "on", "--issuer", "https://auth.test", "--client-id", "thoth", "--client-secret-file",
              str(secret), "--public-url", "https://thoth.lan/hub/", "--allowed-users", "alice"])
    assert "https://thoth.lan/hub/oidc/callback" in capsys.readouterr().out
    assert hubconfig.load(thoth_dirs.etc / "hub.yaml")["oidc"]["enabled"]
    assert read_env_file(thoth_dirs.secrets_file)["HUB_OIDC_CLIENT_SECRET"] == SECRET
    cli.main(["hub", "oidc", "off"])
    cli.main(["hub", "show"])
    assert SECRET not in capsys.readouterr().out


def test_password_can_only_be_turned_off_from_an_oidc_session(hub, provider):  # noqa: F811
    assert configure(hub, provider, password_login=False).status_code == 400
    assert sign_in(hub).status_code == 200
    hub.post("/hub/logout")
    come_back(hub, go_to_provider(hub, provider))
    assert hub.post("/hub/api/oidc", json={"password_login": False}, headers=CSRF).status_code == 200
    hub.post("/hub/logout")
    assert sign_in(hub).status_code == 401
    assert "<div hidden>" in hub.get("/").text
    # Turning OIDC off on the machine brings the password back.
    cli.main(["hub", "oidc", "off"])
    assert sign_in(hub).status_code == 200


# ---------- the gate for tools behind the Hub's sign-in ----------

PAGE = {"accept": "text/html,*/*", "sec-fetch-mode": "navigate"}


def test_gate_and_the_way_back(hub, provider):  # noqa: F811
    refused = hub.get("/gate", headers={**PAGE, "x-forwarded-uri": "/code/?folder=/a%20b&x=1"}, follow_redirects=False)
    assert refused.status_code == 303
    assert refused.headers["location"] == "/hub/?next=%2Fcode%2F%3Ffolder%3D%2Fa%2520b%26x%3D1"
    assert hub.get("/gate", headers={"accept": "*/*"}).status_code == 401  # scripts, WebSockets
    query = refused.headers["location"].removeprefix("/hub/")
    page = hub.get("/" + query).text
    assert 'data-next="/code/?folder=/a%20b&amp;x=1"' in page
    assert "/oidc/login?next=%2Fcode%2F%3Ffolder%3D%2Fa%2520b%26x%3D1" in page
    done = come_back(hub, go_to_provider(hub, provider, query))
    assert "url=/code/?folder=/a%20b&amp;x=1" in done.text
    assert hub.get("/gate").status_code == 204
    already = hub.get("/" + query, follow_redirects=False)
    assert already.headers["location"] == "/code/?folder=/a%20b&x=1"


@pytest.mark.parametrize("page", ["https://evil.test/", "//evil.test", "/\\evil.test", "/a\nb", "javascript:alert(1)"])
def test_next_stays_on_this_site(hub, provider, page):  # noqa: F811
    shown = hub.get("/", params={"next": page}).text
    assert 'data-next=""' in shown and "evil" not in shown
    response = hub.get("/oidc/login", params={"next": page}, follow_redirects=False)
    provider.request = {k: v[0] for k, v in parse_qs(urlsplit(response.headers["location"]).query).items()}
    assert "url=../" in come_back(hub, provider.request["state"]).text


# ---------- Open WebUI from the same settings ----------

def test_openwebui_gets_the_same_provider(thoth_dirs, tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(openwebui_oidc.subprocess, "run",
                        lambda argv, **kw: calls.append(argv) or type("R", (), {"returncode": 0})())
    secret = tmp_path / "secret"
    secret.write_text('a"b$c\\d')
    turn_on = ["hub", "oidc", "on", "--issuer", "https://auth.test/", "--client-id", "thoth", "--client-secret-file",
               str(secret), "--public-url", "https://thoth.lan/hub/", "--allowed-users", "alice"]
    cli.main(turn_on)
    env = openwebui_oidc.env_file(thoth_dirs)
    assert not env.exists() and not calls  # Open WebUI is not installed
    (thoth_dirs.etc / "env").mkdir(exist_ok=True)
    (thoth_dirs.etc / "env" / "open-webui.env").write_text("DATA_DIR=x\n")
    cli.main(turn_on)
    text = env.read_text()
    assert 'OPENID_PROVIDER_URL="https://auth.test/.well-known/openid-configuration"' in text
    assert 'OPENID_REDIRECT_URI="https://thoth.lan/oauth/oidc/login/callback"' in text
    assert 'OAUTH_CLIENT_SECRET="a\\"b\\$c\\\\d"' in text
    assert 'ENABLE_OAUTH_SIGNUP="false"' in text  # strangers at the provider get no account
    assert env.stat().st_mode & 0o777 == 0o600
    assert calls[-1][:2] == ["systemctl", "restart"]
    out = capsys.readouterr().out
    assert "https://thoth.lan/hub/oidc/callback" in out and "https://thoth.lan/oauth/oidc/login/callback" in out
    calls.clear()
    cli.main(["hub", "oidc", "--name", "SSO"])
    assert not calls  # nothing changed: no restart
    cli.main(["hub", "oidc", "--openwebui", "off"])
    assert "OAUTH_CLIENT_ID" not in env.read_text() and calls


def test_openwebui_address():
    assert hubconfig.openwebui_url({"public_url": "https://thoth.lan/hub"}) == "https://thoth.lan"
    assert hubconfig.openwebui_url({"public_url": "http://thoth.lan:4000/"}) == ""  # can't be told from this
    assert hubconfig.openwebui_url({"public_url": "http://x:4000/", "openwebui_url": "https://chat.lan/"}) == "https://chat.lan"


# ---------- apps that keep their login in the browser ----------

def test_panel_page_carries_only_the_placeholder(hub):  # noqa: F811
    assert hub.get("/handoff/cliproxyapi").status_code == 401
    sign_in(hub)
    page = hub.get("/handoff/cliproxyapi").text
    assert '"signed-in-by-thoth-hub"' in page and "PLACEHOLDER" not in page


def cloudcli_db(tmp_path, monkeypatch, *users):
    path = tmp_path / "auth.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT, is_active INTEGER DEFAULT 1)")
    con.execute("CREATE TABLE app_config (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("INSERT INTO app_config VALUES ('jwt_secret', ?)", ("k" * 64,))
    con.executemany("INSERT INTO users (username) VALUES (?)", [(u,) for u in users])
    con.commit()
    con.close()
    monkeypatch.setattr(handoff, "cloudcli_database", lambda paths: path)
    return path


def test_cloudcli_page_hands_over_a_token(hub, tmp_path, monkeypatch):  # noqa: F811
    cloudcli_db(tmp_path, monkeypatch, "jo")
    assert hub.get("/handoff/cloudcli").status_code == 401
    assert hub.get("/hub/api/handoff/cloudcli").status_code == 401
    sign_in(hub)
    response = hub.get("/handoff/cloudcli", params={"to": "/session/</script>"})
    assert response.text.count("</script>") == 1 and "\\u003c/script>" in response.text
    assert "thoth_cloudcli=1" in response.headers["set-cookie"]
    token = response.text.split('const token = "')[1].split('"')[0]
    claims = jwt.decode(token, "k" * 64, algorithms=["HS256"])
    assert (claims["userId"], claims["username"]) == (1, "jo")
    assert 'location.replace("/")' in hub.get("/handoff/cloudcli", params={"to": "//evil.test"}).text


def test_cloudcli_account_is_created_when_there_is_none(thoth_dirs, tmp_path, monkeypatch):
    path = cloudcli_db(tmp_path, monkeypatch)
    sent = {}

    def register(url, json, timeout):
        sent.update(json)
        con = sqlite3.connect(path)
        con.execute("INSERT INTO users (username) VALUES (?)", (json["username"],))
        con.commit()
        con.close()
        return type("R", (), {"status_code": 200})()

    monkeypatch.setattr(handoff.httpx, "post", register)
    claims = jwt.decode(handoff.cloudcli_token(thoth_dirs), "k" * 64, algorithms=["HS256"])
    assert claims["username"] == "thoth"
    assert read_env_file(thoth_dirs.secrets_file)["CLOUDCLI_PASSWORD"] == sent["password"]


def test_cloudcli_opens_without_a_token_when_it_is_down(hub, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handoff, "cloudcli_database", lambda paths: tmp_path / "missing.db")
    sign_in(hub)
    response = hub.get("/handoff/cloudcli")
    assert response.status_code == 200 and 'const token = "";' in response.text


def test_gate_sends_cloudcli_visitors_to_the_hub_and_back(hub):  # noqa: F811
    response = hub.get("/gate", params={"app": "cloudcli"}, follow_redirects=False, headers={
        **PAGE, "x-forwarded-uri": "/.thoth/login?to=/session/abc", "x-forwarded-host": "thoth.lan:3443"})
    assert response.headers["location"] == "https://thoth.lan/hub/?next=%2Fcloudcli%2Fsession%2Fabc"
