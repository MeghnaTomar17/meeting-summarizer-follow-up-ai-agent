"""Short-lived PKCE and nonce state for the single local Gateway."""
import asyncio
import base64
import hashlib
import secrets
import time
from urllib.parse import urlencode
from uuid import UUID

import httpx
from google.auth.transport.requests import Request
from google.oauth2.id_token import verify_oauth2_token
from pydantic import BaseModel, ConfigDict, EmailStr, Field, TypeAdapter

from app.config.settings import get_settings
from shared.exceptions.common import ServiceUnavailableError, UnauthorizedError

SEND = "https://www.googleapis.com/auth/gmail.send"
_pending = {}



class Callback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=4096)
    state: str = Field(min_length=40, max_length=128)
    binding: str = Field(min_length=40, max_length=128)


def _store(cache, value, seconds):
    now = time.monotonic()
    for key, entry in list(cache.items()):
        if entry[0] <= now:
            cache.pop(key, None)
    if len(cache) >= 128:
        raise ServiceUnavailableError("Please try again later.")
    key = secrets.token_urlsafe(32)
    cache[key] = (now + seconds, value)
    return key


def _take(cache, key):
    entry = cache.pop(key, None)
    if not entry or entry[0] <= time.monotonic():
        raise UnauthorizedError("Authorization expired. Start again.")
    return entry[1]


def start(owner: UUID | None = None):
    settings = get_settings()
    if not settings.google_client_id or not settings.google_client_secret.get_secret_value():
        raise ServiceUnavailableError("Google OAuth credentials are missing.")
    verifier, nonce, binding = (secrets.token_urlsafe(32) for _ in range(3))
    state = _store(_pending, (owner, verifier, nonce, binding), 300)
    query = urlencode(dict(
        client_id=settings.google_client_id, redirect_uri=settings.google_redirect_uri,
        response_type="code", scope="openid email" + (" " + SEND if owner else ""),
        state=state, nonce=nonce, prompt="consent select_account" if owner else "select_account",
        access_type="offline" if owner else "online",
        code_challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("="),
        code_challenge_method="S256",
    ))
    return {"url": "https://accounts.google.com/o/oauth2/v2/auth?" + query,
            "state": state, "binding": binding}


async def exchange(callback: Callback, owner: UUID | None = None):
    expected, verifier, nonce, binding = _take(_pending, callback.state)
    if expected != owner or not secrets.compare_digest(binding.encode(), callback.binding.encode()):
        raise UnauthorizedError("Google authorization did not match this session.")
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
            response = await client.post("https://oauth2.googleapis.com/token", data={
                "code": callback.code, "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret.get_secret_value(),
                "redirect_uri": settings.google_redirect_uri, "code_verifier": verifier,
                "grant_type": "authorization_code",
            })
            response.raise_for_status()
            tokens = response.json()
        def verify():
            request = Request()
            try:
                return verify_oauth2_token(tokens["id_token"], request, settings.google_client_id)
            finally:
                request.session.close()
        claims = await asyncio.wait_for(asyncio.to_thread(verify), timeout=15)
        subject = claims["sub"]
        if (claims.get("nonce") != nonce or claims.get("email_verified") is not True
                or not isinstance(subject, str) or not 1 <= len(subject) <= 255
                or claims.get("azp", settings.google_client_id) != settings.google_client_id):
            raise ValueError()
        email = TypeAdapter(EmailStr).validate_python(claims["email"]).lower()
        if owner and SEND not in tokens.get("scope", "").split():
            raise ValueError()
        refresh = tokens.get("refresh_token")
        if owner and (not isinstance(refresh, str) or not refresh):
            raise ValueError()
        return subject, email, refresh
    except Exception:
        raise UnauthorizedError("Google verification failed. Authorize again.") from None
