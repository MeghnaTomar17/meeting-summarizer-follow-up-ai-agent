"""Explicit Google sign-in and separately authorized Gmail delivery."""
import base64
from email.message import EmailMessage
from email.policy import SMTP
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Request
from shared.database.session import get_db_session
from app.services import gmail
from app.services import active_deliveries

from app.auth.dependencies import get_current_user
from app.routes.auth import get_authentication_service
from app.routes.meetings import get_meeting_client, _request_id
from app.schemas.auth import TokenResponse
from app.services.google_oauth import Callback, exchange, start
from shared.exceptions.common import ServiceUnavailableError
from shared.schemas.followup import ReviewedMessage, DeliveryReceipt, FollowupInDB

router = APIRouter(tags=["integrations"])


@router.post("/auth/google/start")
async def google_start():
    return start()


@router.post("/auth/google", response_model=TokenResponse)
async def google_login(callback: Callback, service=Depends(get_authentication_service)):
    subject, email, _ = await exchange(callback)
    return await service.google_login(subject, email)


@router.post("/integrations/gmail/start")
async def gmail_start(user=Depends(get_current_user)):
    return start(user.id)


@router.post("/integrations/gmail/authorize")
async def gmail_authorize(callback: Callback, user=Depends(get_current_user), session=Depends(get_db_session)):
    identity = await exchange(callback, user.id)
    user = await gmail.locked_user(session, user)
    user.gmail_refresh_encrypted = gmail.protect(user, identity)
    await session.commit()
    return {"connected": True}


@router.get("/integrations/gmail")
async def gmail_status(user=Depends(get_current_user)):
    return {"connected": bool(user.gmail_refresh_encrypted)}


@router.post("/integrations/gmail/disconnect")
async def gmail_disconnect(user=Depends(get_current_user), session=Depends(get_db_session)):
    return await gmail.disconnect(session, user)


async def deliver(access_token, sender, reviewed):
    message = EmailMessage(policy=SMTP)
    message["From"] = sender
    message["To"] = ", ".join(reviewed.recipients)
    message["Subject"] = reviewed.subject
    message.set_content(reviewed.body)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    async with httpx.AsyncClient(timeout=20, trust_env=False) as http:
        response = await http.post(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
            headers={"Authorization": "Bearer " + access_token}, json={"raw": raw},
        )
        if response.status_code in (400, 401, 403):
            return DeliveryReceipt(rejected=True)
        response.raise_for_status()
        return DeliveryReceipt(message_id=response.json()["id"])


@router.post("/integrations/gmail/{meeting}/{draft}/send", response_model=FollowupInDB)
async def send_message(meeting: UUID, draft: UUID, payload: ReviewedMessage, request: Request, session=Depends(get_db_session),
                       user=Depends(get_current_user), client=Depends(get_meeting_client)):
    access_token = await gmail.access(session, user)
    reviewed = payload
    context = dict(user_id=user.id, request_id=_request_id(request))
    attempt = await client.claim_delivery(meeting, draft, reviewed, **context)
    active_deliveries.start(user.id, meeting, draft)
    try:
        receipt = await deliver(access_token, user.email, reviewed)
        return await client.confirm_delivery(meeting, draft, attempt, receipt, **context)
    except Exception:
        # A timeout may follow a successful provider send. Never replay it.
        raise ServiceUnavailableError("Delivery unconfirmed. Check Gmail Sent before taking any action.") from None
    finally:
        active_deliveries.finish(user.id, meeting, draft)
