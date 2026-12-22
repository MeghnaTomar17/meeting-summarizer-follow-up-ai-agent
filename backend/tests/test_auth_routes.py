"""Route tests for Gateway public authentication endpoints."""

from __future__ import annotations

from fastapi.routing import iter_route_contexts

import importlib
import sys
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]
GATEWAY_ROOT = BACKEND_ROOT / "gateway-service"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _load_gateway_app() -> tuple[FastAPI, object]:
    for key in list(sys.modules):
        if key == "app" or key.startswith("app."):
            del sys.modules[key]
    while str(GATEWAY_ROOT) in sys.path:
        sys.path.remove(str(GATEWAY_ROOT))
    sys.path.insert(0, str(GATEWAY_ROOT))

    main_module = importlib.import_module("app.main")
    auth_module = importlib.import_module("app.routes.auth")
    return main_module.app, auth_module.get_authentication_service


class AuthenticationRouteTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.app, self.service_dependency = _load_gateway_app()
        self.service = MagicMock()
        self.service.signup = AsyncMock()
        self.service.login = AsyncMock()
        self.service.refresh = AsyncMock()
        self.service.logout = AsyncMock()
        self.app.dependency_overrides[self.service_dependency] = lambda: self.service
        self.client = TestClient(self.app, raise_server_exceptions=False)

        from app.schemas.auth import TokenResponse
        from shared.exceptions.common import ConflictError, UnauthorizedError
        from shared.schemas.user import UserPublic

        self.TokenResponse = TokenResponse
        self.ConflictError = ConflictError
        self.UnauthorizedError = UnauthorizedError
        self.UserPublic = UserPublic

    def tearDown(self) -> None:
        self.app.dependency_overrides.clear()

    def _user_public(self) -> object:
        return self.UserPublic(
            id=str(uuid.uuid4()),
            email="user@example.com",
            created_at=datetime.now(timezone.utc),
        )

    def test_auth_router_is_mounted_under_api_v1(self) -> None:
        paths = {route.path for route in iter_route_contexts(self.app.routes)}
        self.assertNotIn("/api/v1/auth/signup", paths)
        self.assertNotIn("/api/v1/auth/login", paths)
        self.assertIn("/api/v1/auth/google", paths)
        self.assertIn("/api/v1/auth/refresh", paths)
        self.assertIn("/api/v1/auth/logout", paths)

    def test_password_grants_are_closed(self):
        for path in ("login", "signup"):
            response = self.client.post("/api/v1/auth/" + path, json={
                "email": "owner@example.com", "password": "placeholder",
            })
            self.assertEqual(response.status_code, 404)
        self.service.login.assert_not_called()
        self.service.signup.assert_not_called()

    def test_google_login_rejects_missing_state_without_exchanging_code(self):
        response = self.client.post("/api/v1/auth/google", json={"code": "secret"})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("secret", response.text)

    def test_refresh_uses_refresh_body_without_access_authorization(self) -> None:
        from app.schemas.auth import RefreshRequest

        self.service.refresh.return_value = self.TokenResponse(
            access_token="new-access", refresh_token="new-refresh"
        )
        response = self.client.post(
            "/api/v1/auth/refresh", json={"refresh_token": "opaque-refresh"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["refresh_token"], "new-refresh")
        self.assertEqual(
            self.service.refresh.await_args.args[0],
            RefreshRequest(refresh_token="opaque-refresh"),
        )

    def test_refresh_and_logout_reject_extra_request_fields(self) -> None:
        for endpoint in ("refresh", "logout"):
            with self.subTest(endpoint=endpoint):
                response = self.client.post(
                    f"/api/v1/auth/{endpoint}",
                    json={"refresh_token": "opaque-refresh", "user_id": "attacker"},
                )
                self.assertEqual(response.status_code, 422)
        for token in ("", "x" * 513):
            with self.subTest(token_length=len(token)):
                response = self.client.post(
                    "/api/v1/auth/refresh", json={"refresh_token": token}
                )
                self.assertEqual(response.status_code, 422)
        self.service.refresh.assert_not_called()

    def test_google_unexpected_service_error_uses_safe_500_response(self):
        from unittest.mock import patch
        with patch("app.routes.integrations.exchange", new=AsyncMock(side_effect=RuntimeError("private"))):
            response = self.client.post("/api/v1/auth/google", json={
                "code": "private", "state": "x"*43, "binding": "y"*43,
            })
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("private", response.text)

    def test_state_is_bound_to_purpose_and_single_use(self):
        from app.services import google_oauth as oauth
        from types import SimpleNamespace
        from unittest.mock import patch
        from pydantic import SecretStr
        import asyncio
        with patch.object(oauth, "get_settings", return_value=SimpleNamespace(
            google_client_id="id", google_client_secret=SecretStr("secret"),
            google_redirect_uri="http://127.0.0.1:5173/google-callback.html",
        )):
            begin = oauth.start()
            self.assertNotIn("secret", begin["url"])
            self.assertNotIn("gmail.send", begin["url"])
            self.assertIn("code_challenge_method=S256", begin["url"])
            callback = oauth.Callback(code="code", state=begin["state"], binding=begin["binding"])
            with self.assertRaises(self.UnauthorizedError):
                asyncio.run(oauth.exchange(callback, uuid.uuid4()))
            with self.assertRaises(self.UnauthorizedError):
                asyncio.run(oauth.exchange(callback))

    def test_gmail_refresh_is_encrypted_and_owner_bound(self):
        from app.services import gmail
        from types import SimpleNamespace
        from unittest.mock import patch
        from cryptography.fernet import Fernet
        from pydantic import SecretStr
        user = SimpleNamespace(id=uuid.uuid4(), google_sub="subject", email="owner@example.com")
        with patch.object(gmail, "get_settings", return_value=SimpleNamespace(
            gmail_encryption_key=SecretStr(Fernet.generate_key().decode())
        )):
            with self.assertRaises(self.UnauthorizedError):
                gmail.protect(user, ("wrong", user.email, "token"))
            user.gmail_refresh_encrypted = gmail.protect(user, ("subject", user.email, "private grant"))
            self.assertNotIn("private grant", user.gmail_refresh_encrypted)
            self.assertEqual(gmail.reveal(user), "private grant")
            user.id = uuid.uuid4()
            with self.assertRaises(self.ConflictError):
                gmail.reveal(user)

    def test_gmail_requires_review_and_rejects_header_injection(self):
        from shared.schemas.followup import ReviewedMessage
        from pydantic import ValidationError
        valid = dict(recipients=["owner@example.com"], subject="Test", body="Notes", confirmed=True)
        for invalid in [{"confirmed":False}, {"subject":"Hi\r\nBcc: x@example.com"},
                        {"recipients":["multiple@example.com, other@example.com"]},
                        {"recipients":["x@example.com", "X@example.com"]}, {"recipients": []}, {"body":" "}]:
            with self.assertRaises(ValidationError):
                ReviewedMessage.model_validate({**valid, **invalid})

    def test_mock_google_exchange_requires_nonce_verified_email_and_scope(self):
        import asyncio
        from app.services import google_oauth as oauth
        from unittest.mock import patch
        from urllib.parse import parse_qs, urlsplit
        from types import SimpleNamespace
        from pydantic import SecretStr
        config = SimpleNamespace(google_client_id="client", google_client_secret=SecretStr("private"),
                                  google_redirect_uri="http://127.0.0.1:5173/google-callback.html")
        owner = uuid.uuid4()
        with (patch.object(oauth, "get_settings", return_value=config),
              patch.object(oauth.httpx, "AsyncClient") as client,
              patch.object(oauth, "verify_oauth2_token") as verify):
            response = MagicMock()
            client.return_value.__aenter__.return_value.post = AsyncMock(return_value=response)
            for failure in ("nonce", "email", "scope", None):
                start = oauth.start(owner)
                query = parse_qs(urlsplit(start["url"]).query)
                self.assertEqual(query["access_type"], ["offline"])
                callback = oauth.Callback(state=start["state"], binding=start["binding"], code="test-code")
                response.json.return_value = dict(id_token="signed", scope="" if failure == "scope" else oauth.SEND,
                                                  refresh_token="private-grant")
                verify.return_value = dict(email_verified=failure != "email", email="user@example.com", sub="sub",
                                           nonce="wrong" if failure == "nonce" else query["nonce"][0])
                if failure:
                    with self.assertRaises(self.UnauthorizedError):
                        asyncio.run(oauth.exchange(callback, owner))
                else:
                    self.assertEqual(asyncio.run(oauth.exchange(callback, owner)), ("sub","user@example.com","private-grant"))
                    self.assertEqual(verify.call_args.args[2], "client")

    def test_mock_gmail_refresh_revocation_and_disconnect(self):
        import asyncio
        from app.services import gmail
        from unittest.mock import patch
        from types import SimpleNamespace
        from pydantic import SecretStr
        config = SimpleNamespace(google_client_id="client", google_client_secret=SecretStr("private"))
        session = AsyncMock()
        user = SimpleNamespace(gmail_refresh_encrypted="encrypted")
        with (patch.object(gmail, "get_settings", return_value=config),
              patch.object(gmail, "locked_user", new=AsyncMock(return_value=user)),
              patch.object(gmail, "reveal", return_value="refresh"),
              patch.object(gmail.httpx, "AsyncClient") as client):
            response = MagicMock()
            http = client.return_value.__aenter__.return_value
            http.post = AsyncMock(return_value=response)
            response.json.return_value = {"access_token":"temporary", "scope":gmail.SEND}
            self.assertEqual(asyncio.run(gmail.access(session, user)), "temporary")
            self.assertEqual(http.post.call_args.kwargs["data"]["grant_type"], "refresh_token")
            response.json.return_value = {"error":"invalid_grant"}
            with self.assertRaises(self.ConflictError):
                asyncio.run(gmail.access(session, user))
            self.assertIsNone(user.gmail_refresh_encrypted)
            user.gmail_refresh_encrypted = "encrypted"
            response.status_code = 200
            self.assertTrue(asyncio.run(gmail.disconnect(session, user))["revoked"])
            self.assertIsNone(user.gmail_refresh_encrypted)
            self.assertEqual(http.post.call_args.args[0], "https://oauth2.googleapis.com/revoke")

    def test_mock_gmail_mime_and_ambiguous_send_never_replays(self):
        import asyncio
        import base64
        from app.routes import integrations
        from shared.schemas.followup import ReviewedMessage
        from shared.exceptions.common import ServiceUnavailableError
        from email import policy
        from email.parser import BytesParser
        from types import SimpleNamespace
        from unittest.mock import patch
        message = ReviewedMessage(subject="Notes", body="<p>Plain text only</p>", recipients=["test@example.com"], confirmed=True)
        with patch.object(integrations.httpx, "AsyncClient") as client:
            reply = MagicMock()
            reply.json.return_value = {"id":"gmail-id"}
            http = client.return_value.__aenter__.return_value
            http.post = AsyncMock(return_value=reply)
            receipt = asyncio.run(integrations.deliver("private", "owner@example.com", message))
            self.assertEqual(receipt.message_id, "gmail-id")
            raw = base64.urlsafe_b64decode(http.post.call_args.kwargs["json"]["raw"])
            mail = BytesParser(policy=policy.default).parsebytes(raw)
            self.assertEqual(mail["To"], "test@example.com")
            self.assertEqual(mail.get_content_type(), "text/plain")
            self.assertNotIn(b"private", raw)
            reply.status_code = 403
            failure = asyncio.run(integrations.deliver("private", "owner@example.com", message))
            self.assertTrue(failure.rejected)
            self.assertIsNone(failure.message_id)
        meeting = AsyncMock()
        user = SimpleNamespace(id=uuid.uuid4(), email="owner@example.com")
        with (patch.object(integrations.gmail, "access", new=AsyncMock(return_value="token")),
              patch.object(integrations, "_request_id", return_value=None),
              patch.object(integrations, "deliver", new=AsyncMock(side_effect=TimeoutError("private"))) as send):
            with self.assertRaises(ServiceUnavailableError) as caught:
                asyncio.run(integrations.send_message(uuid.uuid4(), uuid.uuid4(), message, None, None, user, meeting))
            self.assertNotIn("private", str(caught.exception))
            send.assert_awaited_once()
            meeting.claim_delivery.assert_awaited_once()
            meeting.confirm_delivery.assert_not_called()
            from app.services import active_deliveries
            self.assertEqual(active_deliveries.for_owner(user.id), set())
