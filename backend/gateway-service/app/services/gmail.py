"""Owner-bound Gmail grants. Refresh on explicit send only."""
import json

import httpx
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.config.settings import get_settings
from app.services.google_oauth import SEND
from shared.database.models.user import User
from shared.exceptions.common import ConflictError, ServiceUnavailableError, UnauthorizedError


def protect(user, identity):
    subject, email, refresh = identity
    if subject != user.google_sub or email != user.email or not refresh:
        raise UnauthorizedError("Choose your signed-in Google account.")
    data = json.dumps([str(user.id), subject, refresh]).encode()
    return Fernet(get_settings().gmail_encryption_key.get_secret_value()).encrypt(data).decode()


def reveal(user):
    if not user.gmail_refresh_encrypted:
        raise ConflictError("Connect Gmail in Settings.", code="GMAIL_CONNECT")
    try:
        key = get_settings().gmail_encryption_key.get_secret_value()
        owner, subject, token = json.loads(Fernet(key).decrypt(user.gmail_refresh_encrypted.encode()))
        if owner != str(user.id) or subject != user.google_sub:
            raise ValueError()
        return token
    except Exception:
        raise ConflictError("Gmail connection unavailable. Reconnect in Settings.", code="GMAIL_CONNECT") from None


async def locked_user(session, user):
    current = await session.scalar(select(User).where(User.id == user.id, User.google_sub == user.google_sub)
                                .with_for_update().execution_options(populate_existing=True))
    if current is None:
        raise UnauthorizedError()
    return current


async def disconnect(session, user):
    user = await locked_user(session, user)
    revoked = True
    if user.gmail_refresh_encrypted:
        try:
            async with httpx.AsyncClient(timeout=10, trust_env=False) as http:
                reply = await http.post("https://oauth2.googleapis.com/revoke", data={"token": reveal(user)})
                revoked = reply.status_code == 200
        except Exception:
            revoked = False
        user.gmail_refresh_encrypted = None
        await session.commit()
    return {"connected": False, "revoked": revoked}


async def access(session, user):
    user = await locked_user(session, user)
    token = reveal(user)
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=12, trust_env=False) as http:
            response = await http.post("https://oauth2.googleapis.com/token", data={
                "grant_type": "refresh_token", "refresh_token": token,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret.get_secret_value(),
            })
        data = response.json()
        if data.get("error") == "invalid_grant" or (
            response.is_success and "scope" in data and SEND not in data["scope"].split()
        ):
            user.gmail_refresh_encrypted = None
            await session.commit()
            raise ConflictError("Gmail permission expired. Reconnect in Settings.", code="GMAIL_CONNECT")
        response.raise_for_status()
        bearer = data["access_token"]
        if not isinstance(bearer, str) or not bearer:
            raise ValueError()
        if data.get("refresh_token"):
            user.gmail_refresh_encrypted = protect(user, (user.google_sub, user.email, data["refresh_token"]))
        await session.commit()
        return bearer
    except ConflictError:
        raise
    except Exception:
        raise ServiceUnavailableError("Gmail authorization unavailable. No send attempted.", code="GMAIL_AUTH") from None
