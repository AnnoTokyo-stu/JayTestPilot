"""Authorization Code + PKCE login for a configured OIDC issuer."""

import base64
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe
from urllib.parse import quote_plus, urlencode

import jwt
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.errors import AuthenticationRequired, ValidationFailed
from app.db import utcnow
from app.models import Account, DashboardSession, OidcChallenge
from app.security.access import token_digest
from app.security.upstream import UpstreamError, endpoint, json_request


def enabled() -> bool:
    settings = get_settings()
    return settings.access_mode == "enterprise" and bool(
        settings.oidc_issuer and settings.oidc_client_id and settings.oidc_redirect_uri
    )


def configuration():
    if not enabled():
        raise ValidationFailed("OIDC is not configured")
    settings = get_settings()
    issuer = endpoint(settings.oidc_issuer)
    callback = endpoint(settings.oidc_redirect_uri)
    if not callback.path.endswith("/api/v1/access/oidc/callback"):
        raise ValueError("OIDC callback path does not match")
    discovery = json_request("GET", settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration")
    if discovery.get("issuer") != settings.oidc_issuer:
        raise UpstreamError("OIDC issuer mismatch")
    for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        destination = endpoint(discovery[key])
        if (destination.scheme, destination.netloc) != (issuer.scheme, issuer.netloc):
            raise UpstreamError("OIDC endpoint is outside the configured issuer origin")
    return settings, discovery


def begin(session):
    try:
        settings, discovery = configuration()
    except (ValueError, KeyError, TypeError, UpstreamError):
        raise AuthenticationRequired("OIDC login is unavailable") from None
    state, browser, nonce, verifier = (token_urlsafe(32) for _ in range(4))
    session.execute(delete(OidcChallenge).where(OidcChallenge.expires_at <= utcnow()))
    session.add(OidcChallenge(
        state_hash=token_digest(state), browser_hash=token_digest(browser), nonce=nonce,
        verifier=verifier, expires_at=utcnow() + timedelta(minutes=5),
    ))
    session.commit()
    challenge = base64.urlsafe_b64encode(sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode()
    url = discovery["authorization_endpoint"] + "?" + urlencode({
        "client_id": settings.oidc_client_id, "redirect_uri": settings.oidc_redirect_uri,
        "response_type": "code", "scope": "openid", "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })
    return url, browser


def complete(session, state: str, browser: str | None, code: str):
    state_hash, browser_hash = token_digest(state), token_digest(browser)
    row = session.get(OidcChallenge, state_hash, with_for_update=True) if state_hash else None
    if row is None or not browser_hash or not compare_digest(row.browser_hash, browser_hash):
        raise AuthenticationRequired("Invalid OIDC login state")
    nonce, verifier = row.nonce, row.verifier
    session.delete(row)
    session.commit()
    if row.expires_at <= utcnow():
        raise AuthenticationRequired("OIDC login expired")
    try:
        settings, discovery = configuration()
        secret = settings.oidc_client_secret.get_secret_value()
        auth = (quote_plus(settings.oidc_client_id), quote_plus(secret)) if secret else None
        payload = json_request("POST", discovery["token_endpoint"], data={
            "grant_type": "authorization_code", "client_id": settings.oidc_client_id,
            "code": code, "redirect_uri": settings.oidc_redirect_uri, "code_verifier": verifier,
        }, auth=auth)
        encoded = payload["id_token"]
        header = jwt.get_unverified_header(encoded)
        keys = json_request("GET", discovery["jwks_uri"])
        matches = [key for key in keys["keys"] if isinstance(key, dict)
                   and header.get("kid") and key.get("kid") == header["kid"]]
        if len(matches) != 1 or matches[0].get("kty") != "RSA" or matches[0].get("use", "sig") != "sig":
            raise ValueError("OIDC signing key is unavailable")
        key = jwt.PyJWK.from_dict(matches[0], algorithm="RS256")
        claims = jwt.decode(encoded, key, algorithms=["RS256"], issuer=settings.oidc_issuer,
            audience=settings.oidc_client_id, options={"require": ["exp", "iat", "sub", "nonce", "iss", "aud"]})
        audiences = claims["aud"]
        azp = claims.get("azp")
        if claims["nonce"] != nonce or (azp is not None and azp != settings.oidc_client_id) or (
            isinstance(audiences, list) and len(audiences) > 1 and azp != settings.oidc_client_id
        ):
            raise ValueError("Invalid ID token party or nonce")
        expires = min(datetime.fromtimestamp(claims["exp"], UTC), utcnow() + timedelta(hours=8))
    except (jwt.PyJWTError, KeyError, TypeError, ValueError, OverflowError, UpstreamError):
        raise AuthenticationRequired("Unable to verify OIDC identity") from None
    account = session.scalar(select(Account).where(
        Account.kind == "human", Account.enabled.is_(True),
        Account.oidc_issuer == settings.oidc_issuer, Account.oidc_subject == claims["sub"],
    ).with_for_update())
    if account is None:
        raise AuthenticationRequired("OIDC identity has no enabled account")
    token = token_urlsafe(32)
    session.execute(delete(DashboardSession).where(DashboardSession.expires_at <= utcnow()))
    session.add(DashboardSession(
        token_hash=token_digest(token), account_id=account.id,
        issuer=settings.oidc_issuer, expires_at=expires,
    ))
    return token, expires, account
