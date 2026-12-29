"""Hub sign-in through an OpenID Connect provider (Authentik, Authelia,
Keycloak, Pocket ID, Google, Entra ID, ...).

Authorization code flow with PKCE. The browser only ever carries the one-time
code; the agent swaps it for the ID token itself and checks signature, issuer,
audience, expiry and nonce before it looks at who may come in.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets
import ssl
import time
from dataclasses import dataclass
from typing import Any, Mapping
from urllib.parse import quote, urlencode

import httpx
import jwt

from ..hubconfig import is_safe_url, oidc_redirect_uri

log = logging.getLogger("thoth.hub")

PENDING_SECONDS = 600
MAX_PENDING = 1000
METADATA_SECONDS = 600
CLOCK_SKEW_SECONDS = 60
PUBLIC_KEY_ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"]
SHARED_SECRET_ALGORITHMS = ["HS256", "HS384", "HS512"]


class OidcError(Exception):
    """A sign-in that can't go on; the message is shown to the person."""


@dataclass
class Pending:
    """One sign-in between "off to the provider" and "back with a code"."""

    browser: str
    nonce: str
    verifier: str
    expires: float
    next: str = ""  # the page to open afterwards


def _http(settings: Mapping[str, Any]) -> httpx.AsyncClient:
    # The system's CA store (not only Python's own list), so a private CA
    # installed on this machine works; ca_file adds one more.
    context = ssl.create_default_context()
    if settings.get("ca_file"):
        try:
            context.load_verify_locations(cafile=str(settings["ca_file"]))
        except (OSError, ssl.SSLError) as exc:
            raise OidcError(f"can't read the CA file {settings['ca_file']}: {exc}") from exc
    return httpx.AsyncClient(verify=context, timeout=15)


async def _get_json(http: httpx.AsyncClient, url: str, what: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
    try:
        response = await http.get(url, headers=headers)
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
        raise OidcError(f"can't read the provider's {what} at {url}: {exc or type(exc).__name__}") from exc
    if not isinstance(data, dict):
        raise OidcError(f"the provider's {what} at {url} is not a JSON object")
    return data


async def fetch_metadata(settings: Mapping[str, Any]) -> dict[str, Any]:
    issuer = str(settings["issuer"]).rstrip("/")
    async with _http(settings) as http:
        metadata = await _get_json(http, issuer + "/.well-known/openid-configuration", "OpenID configuration")
    # Same check as the spec, but a trailing slash is not worth a failed setup.
    if str(metadata.get("issuer", "")).rstrip("/") != issuer:
        raise OidcError(f"the provider calls itself {metadata.get('issuer')!r}, not {issuer!r}; use that as the issuer")
    for field in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not is_safe_url(str(metadata.get(field, ""))):
            raise OidcError(f"the provider's {field} is missing or not https")
    return metadata


class OidcLogin:
    def __init__(self) -> None:
        self._pending: dict[str, Pending] = {}
        self._metadata: dict[str, tuple[float, dict[str, Any]]] = {}

    async def _provider(self, settings: Mapping[str, Any]) -> dict[str, Any]:
        key = str(settings["issuer"])
        cached = self._metadata.get(key)
        if cached and cached[0] > time.time():
            return cached[1]
        metadata = await fetch_metadata(settings)
        self._metadata = {key: (time.time() + METADATA_SECONDS, metadata)}
        return metadata

    async def start(self, settings: Mapping[str, Any], next_page: str = "") -> dict[str, str]:
        """The provider URL to send the browser to, and the value for its sign-in cookie."""
        metadata = await self._provider(settings)
        now = time.time()
        self._pending = {s: p for s, p in self._pending.items() if p.expires > now}
        while len(self._pending) >= MAX_PENDING:
            self._pending.pop(next(iter(self._pending)))
        state, browser = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        pending = Pending(browser, secrets.token_urlsafe(32), secrets.token_urlsafe(64), now + PENDING_SECONDS,
                          next_page)
        self._pending[state] = pending
        challenge = base64.urlsafe_b64encode(hashlib.sha256(pending.verifier.encode()).digest()).rstrip(b"=").decode()
        query = urlencode({
            "response_type": "code", "client_id": settings["client_id"], "redirect_uri": oidc_redirect_uri(settings),
            "scope": settings["scopes"], "state": state, "nonce": pending.nonce,
            "code_challenge": challenge, "code_challenge_method": "S256",
        })
        endpoint = metadata["authorization_endpoint"]
        return {"url": f"{endpoint}{'&' if '?' in endpoint else '?'}{query}", "browser": browser}

    async def finish(self, settings: Mapping[str, Any], client_secret: str, answer: Mapping[str, str]) -> tuple[str, str]:
        """Checks the provider's answer; returns the user it let in and the page to open."""
        pending = self._pending.pop(answer.get("state", ""), None)
        # The cookie ties the answer to the browser that started: a callback
        # link made by someone else must not sign this browser in.
        if (not pending or pending.expires < time.time()
                or not hmac.compare_digest(pending.browser.encode(), answer.get("browser", "").encode())):
            raise OidcError("this sign-in expired or was started in another browser; try again")
        if answer.get("error"):
            raise OidcError(f"the provider refused: {answer.get('error_description') or answer['error']}")
        metadata = await self._provider(settings)
        if answer.get("iss") and answer["iss"] != metadata["issuer"]:
            raise OidcError("the answer came from another provider")
        if not answer.get("code"):
            raise OidcError("the provider sent no code")

        async with _http(settings) as http:
            tokens = await self._exchange(http, settings, client_secret, metadata, answer["code"], pending.verifier)
            jwks = await _get_json(http, metadata["jwks_uri"], "signing keys")
            claims = verify_id_token(str(tokens.get("id_token", "")), jwks, settings, client_secret,
                                     metadata["issuer"], pending.nonce)
            claims = await self._add_userinfo(http, settings, metadata, tokens, claims)
        return allowed_user(settings, claims), pending.next

    async def _exchange(self, http: httpx.AsyncClient, settings: Mapping[str, Any], client_secret: str,
                        metadata: Mapping[str, Any], code: str, verifier: str) -> dict[str, Any]:
        client_id = str(settings["client_id"])
        form = {"grant_type": "authorization_code", "code": code, "redirect_uri": oidc_redirect_uri(settings),
                "code_verifier": verifier}
        headers = {"accept": "application/json"}
        methods = metadata.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
        if client_secret and "client_secret_basic" in methods:
            pair = f"{quote(client_id, safe='')}:{quote(client_secret, safe='')}"
            headers["authorization"] = "Basic " + base64.b64encode(pair.encode()).decode()
        else:
            form["client_id"] = client_id
            if client_secret:
                form["client_secret"] = client_secret
        try:
            response = await http.post(metadata["token_endpoint"], data=form, headers=headers)
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise OidcError(f"the provider's token endpoint failed: {exc or type(exc).__name__}") from exc
        if response.status_code != 200 or not isinstance(data, dict):
            reason = (data.get("error_description") or data.get("error")) if isinstance(data, dict) else ""
            raise OidcError(f"the provider rejected the code (HTTP {response.status_code}): {reason or 'no reason given'}")
        return data

    async def _add_userinfo(self, http: httpx.AsyncClient, settings: Mapping[str, Any], metadata: Mapping[str, Any],
                            tokens: Mapping[str, Any], claims: dict[str, Any]) -> dict[str, Any]:
        """Some providers (Authelia) put names and groups only in the userinfo answer."""
        wanted = [settings["user_claim"]] + ([settings["groups_claim"]] if settings["allowed_groups"] else [])
        endpoint, token = str(metadata.get("userinfo_endpoint") or ""), tokens.get("access_token")
        if all(name in claims for name in wanted) or not token or not is_safe_url(endpoint):
            return claims
        info = await _get_json(http, endpoint, "user info", {"authorization": f"Bearer {token}"})
        if info.get("sub") != claims["sub"]:
            raise OidcError("the provider's user info is about someone else")
        return {**info, **claims}


def verify_id_token(token: str, jwks: Mapping[str, Any], settings: Mapping[str, Any], client_secret: str,
                    issuer: str, nonce: str) -> dict[str, Any]:
    client_id = str(settings["client_id"])
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") in SHARED_SECRET_ALGORITHMS:
            # Authentik signs with the client secret when no signing key is chosen.
            if not client_secret:
                raise OidcError("the ID token is signed with a client secret, but none is set")
            key, algorithms = client_secret, SHARED_SECRET_ALGORITHMS
        else:
            key, algorithms = _signing_key(jwks, header.get("kid")), PUBLIC_KEY_ALGORITHMS
        claims = jwt.decode(token, key, algorithms=algorithms, audience=client_id, issuer=issuer,
                            leeway=CLOCK_SKEW_SECONDS, options={"require": ["exp", "iat", "iss", "aud", "sub"]})
    except jwt.PyJWTError as exc:
        raise OidcError(f"the provider's ID token is not valid: {exc}") from exc
    if claims.get("azp", client_id) != client_id:
        raise OidcError("the ID token was issued to another client")
    if not hmac.compare_digest(str(claims.get("nonce", "")).encode(), nonce.encode()):
        raise OidcError("the ID token belongs to another sign-in")
    return claims


def _signing_key(jwks: Mapping[str, Any], key_id: str | None) -> Any:
    keys = [k for k in jwt.PyJWKSet.from_dict(dict(jwks)).keys if k.public_key_use in (None, "sig")]
    matching = [k for k in keys if k.key_id == key_id] if key_id else keys
    if len(matching) != 1:
        raise OidcError("the provider's signing keys don't include the one this ID token names")
    return matching[0]


def allowed_user(settings: Mapping[str, Any], claims: Mapping[str, Any]) -> str:
    """The user name to show, if this person is on the list; a valid login alone is not enough."""
    names = {str(claims["sub"])}
    email = str(claims.get("email") or "")
    if email and claims.get("email_verified") is True:
        names.add(email)
    # An address the provider says is unverified could be anyone's.
    chosen = str(claims.get(settings["user_claim"]) or "")
    if chosen and not (settings["user_claim"] == "email" and claims.get("email_verified") is False):
        names.add(chosen)
    groups = claims.get(settings["groups_claim"]) or []
    if isinstance(groups, str):
        groups = [g.strip() for g in groups.split(",")]

    shown = chosen or email or str(claims["sub"])
    wanted = {str(u).casefold() for u in settings["allowed_users"]}
    if wanted & {n.casefold() for n in names} or set(settings["allowed_groups"]) & {str(g) for g in groups}:
        return shown
    raise OidcError(f"{shown} is not on the Hub's list of allowed users or groups")
