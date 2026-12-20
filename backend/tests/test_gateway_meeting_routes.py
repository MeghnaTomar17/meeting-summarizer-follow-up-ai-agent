"""Gateway Meeting facade tests using mocked authenticated service calls."""

from __future__ import annotations

import asyncio
import importlib
import sys
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import SecretStr

BACKEND_ROOT = Path(__file__).resolve().parents[1]
GATEWAY_ROOT = BACKEND_ROOT / "gateway-service"


def _load_gateway_app() -> tuple[FastAPI, object, object]:
    for key in list(sys.modules):
        if key == "app" or key.startswith("app."):
            del sys.modules[key]
    while str(GATEWAY_ROOT) in sys.path:
        sys.path.remove(str(GATEWAY_ROOT))
    if str(BACKEND_ROOT) not in sys.path:
        sys.path.insert(0, str(BACKEND_ROOT))
    sys.path.insert(0, str(GATEWAY_ROOT))
    main = importlib.import_module("app.main")
    routes = importlib.import_module("app.routes.meetings")
    auth = importlib.import_module("app.auth.dependencies")
    return main.app, routes.get_meeting_client, auth.get_current_user


class GatewayMeetingRoutesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.app, client_dependency, self.auth_dependency = _load_gateway_app()
        from shared.database.models.user import User

        now = datetime.now(timezone.utc)
        self.user = User(id=uuid.uuid4(), email="owner@example.com", password_hash="hash", created_at=now, updated_at=now)
        self.meeting_client = MagicMock()
        self.meeting_client.create_meeting = AsyncMock()
        self.meeting_client.submit_meeting = AsyncMock()
        self.meeting_client.get_meeting = AsyncMock()
        self.meeting_client.list_owned_meetings = AsyncMock()
        self.meeting_client.get_personal_organization = AsyncMock()
        self.app.dependency_overrides[client_dependency] = lambda: self.meeting_client
        self.app.dependency_overrides[self.auth_dependency] = lambda: self.user
        self.client = TestClient(self.app, raise_server_exceptions=False)

    def tearDown(self) -> None:
        self.client.close()
        self.app.dependency_overrides.clear()

    def _meeting(self):
        from shared.schemas.meeting import MeetingPublic

        now = datetime.now(timezone.utc)
        return MeetingPublic(id=str(uuid.uuid4()), title="Planning", participants=[], status="pending", created_at=now, updated_at=now)

    def test_gateway_rejects_future_occurrence_before_forwarding(self):
        now = datetime(2026, 12, 20, 0, 30, tzinfo=timezone.utc)
        fields = {"scheduled_at": "2026-12-20T06:01:00+05:30", "timezone_name": "Asia/Kolkata"}
        with patch("shared.schemas.meeting._utc_now", return_value=now):
            create = self.client.post("/api/v1/meetings", json={
                **fields, "organization_id": str(uuid.uuid4()), "title": "Planning",
            })
            edit = self.client.patch(f"/api/v1/meetings/{uuid.uuid4()}", json=fields)
        for response in (create, edit):
            self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(response.json()["error"]["details"][0]["type"], "future_meeting")
        self.meeting_client.create_meeting.assert_not_called()
        self.meeting_client.update_meeting.assert_not_called()

    def test_public_meeting_create_derives_owner_from_gateway_user(self) -> None:
        meeting = self._meeting()
        self.meeting_client.create_meeting.return_value = meeting
        response = self.client.post(
            "/api/v1/meetings",
            json={"organization_id": str(uuid.uuid4()), "title": "Planning", "created_by": str(uuid.uuid4())},
            headers={"X-Request-ID": "gateway-meeting-create"},
        )

        self.assertEqual(response.status_code, 422)
        self.meeting_client.create_meeting.assert_not_called()
        response = self.client.post(
            "/api/v1/meetings",
            json={"organization_id": str(uuid.uuid4()), "title": "Planning"},
            headers={"X-Request-ID": "gateway-meeting-create"},
        )
        self.assertEqual(response.status_code, 201)
        submitted = self.meeting_client.create_meeting.await_args.args[0]
        self.assertEqual(submitted.title, "Planning")
        self.assertEqual(self.meeting_client.create_meeting.await_args.kwargs["user_id"], self.user.id)
        self.assertEqual(self.meeting_client.create_meeting.await_args.kwargs["request_id"], "gateway-meeting-create")

    def test_atomic_submission_forwards_idempotency_key_and_authenticated_owner(self) -> None:
        from shared.schemas.meeting_submission import MeetingSubmissionReceipt

        receipt = MeetingSubmissionReceipt(
            meeting_id=uuid.uuid4(),
            transcript_id=uuid.uuid4(),
            processing_status="queued",
        )
        self.meeting_client.submit_meeting.return_value = receipt
        body = {
            "meeting": {"organization_id": str(uuid.uuid4()), "title": "Planning"},
            "transcript": {"language": "en", "segments": [{"index": 0, "text": "Review plan."}]},
            "requested_operations": ["summary"],
        }
        response = self.client.post(
            "/api/v1/meetings/submit",
            json=body,
            headers={"Idempotency-Key": "submission-1", "X-Request-ID": "atomic-submit"},
        )
        self.assertEqual(response.status_code, 201, response.text)
        args = self.meeting_client.submit_meeting.await_args
        self.assertEqual(args.kwargs["idempotency_key"], "submission-1")
        self.assertEqual(args.kwargs["user_id"], self.user.id)
        self.assertEqual(args.kwargs["request_id"], "atomic-submit")

        body["owner_id"] = str(uuid.uuid4())
        rejected = self.client.post(
            "/api/v1/meetings/submit",
            json=body,
            headers={"Idempotency-Key": "submission-2"},
        )
        self.assertEqual(rejected.status_code, 422)

    def test_gateway_forwards_owner_and_preserves_forbidden_response(self) -> None:
        from shared.exceptions.common import ForbiddenError

        self.meeting_client.get_meeting.side_effect = ForbiddenError()
        response = self.client.get(f"/api/v1/meetings/{uuid.uuid4()}")

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"]["message"], "Forbidden.")
        self.assertNotIn(str(self.user.id), response.text)

    def test_missing_external_bearer_token_is_unauthorized(self) -> None:
        from shared.database.session import get_db_session

        self.app.dependency_overrides.pop(self.auth_dependency)
        self.app.dependency_overrides[get_db_session] = lambda: MagicMock()

        response = self.client.get(f"/api/v1/meetings/{uuid.uuid4()}")

        self.assertEqual(response.status_code, 401)
        self.meeting_client.get_meeting.assert_not_called()
        self.assertEqual(self.client.get("/api/v1/meetings").status_code, 401)
        self.meeting_client.list_owned_meetings.assert_not_awaited()

    def test_personal_organization_route_forwards_authenticated_user(self) -> None:
        from shared.schemas.organization import PersonalOrganizationResponse

        organization = PersonalOrganizationResponse(
            id=str(uuid.uuid4()),
            name="Personal workspace",
            role="owner",
            created_at=datetime.now(timezone.utc),
        )
        self.meeting_client.get_personal_organization.return_value = organization
        response = self.client.get(
            "/api/v1/organizations/personal",
            headers={"X-Request-ID": "personal-org-read"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.meeting_client.get_personal_organization.assert_awaited_once_with(
            user_id=self.user.id, request_id="personal-org-read"
        )

    def test_personal_organization_requires_gateway_authentication(self) -> None:
        from shared.database.session import get_db_session

        self.app.dependency_overrides.pop(self.auth_dependency)
        self.app.dependency_overrides[get_db_session] = lambda: MagicMock()
        response = self.client.get("/api/v1/organizations/personal")
        self.assertEqual(response.status_code, 401)
        self.meeting_client.get_personal_organization.assert_not_awaited()

    def test_gateway_meeting_collection_forwards_owner_pagination_and_request_id(self) -> None:
        from shared.schemas.meeting import MeetingCollectionItem
        from shared.schemas.pagination import build_paginated_response
        now = datetime.now(timezone.utc)
        row = MeetingCollectionItem(
            id=str(uuid.uuid4()), title="Planning", scheduled_at=now, status="ready",
            created_at=now, updated_at=now, processing_status="completed",
        )
        self.meeting_client.list_owned_meetings.return_value = build_paginated_response(
            [row], page=2, page_size=4, total=5
        )
        response = self.client.get(
            "/api/v1/meetings?page=2&page_size=4&owner_id=" + str(uuid.uuid4()),
            headers={"X-Request-ID": "meeting-list-request"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["items"][0]["processing_status"], "completed")
        self.meeting_client.list_owned_meetings.assert_awaited_once_with(
            page=2, page_size=4, user_id=self.user.id, request_id="meeting-list-request"
        )
        self.assertEqual(self.client.get("/api/v1/meetings?page_size=101").status_code, 422)
        self.assertEqual(self.meeting_client.list_owned_meetings.await_count, 1)

    def test_gateway_meeting_collection_sanitizes_downstream_error(self) -> None:
        from shared.exceptions.common import ServiceUnavailableError

        self.meeting_client.list_owned_meetings.side_effect = ServiceUnavailableError(
            "Meeting service is unavailable."
        )
        response = self.client.get("/api/v1/meetings")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(str(self.user.id), response.text)

    def test_client_sends_signed_internal_principal_and_request_id(self) -> None:
        client_module = importlib.import_module("app.services.meeting_client")
        from shared.security.internal_principal import verify_internal_principal

        key_pair = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        private_key = key_pair.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
        public_key = key_pair.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()

        settings = SimpleNamespace(
            meeting_service_url="http://meeting-service:8001",
            internal_principal_private_key=SecretStr(private_key),
            internal_principal_algorithm="RS256",
            internal_principal_issuer="gateway-service",
            internal_principal_expire_seconds=60,
        )
        service_client = client_module.MeetingServiceClient(settings)
        response = client_module.httpx.Response(200, json={"ok": True})
        transport = MagicMock()
        transport.request = AsyncMock(return_value=response)
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=transport)
        context.__aexit__ = AsyncMock(return_value=None)

        with patch.object(client_module.httpx, "AsyncClient", return_value=context):
            result = asyncio.run(
                service_client._request(
                    "GET",
                    "/meetings/example",
                    None,
                    self.user.id,
                    "correlation-id",
                )
            )

        self.assertEqual(result, {"ok": True})
        headers = transport.request.await_args.kwargs["headers"]
        self.assertEqual(headers["X-Request-ID"], "correlation-id")
        token = headers["Authorization"].removeprefix("Bearer ")
        self.assertEqual(
            verify_internal_principal(
                token,
                public_key=public_key,
                algorithm="RS256",
                issuer="gateway-service",
                audience="meeting-service",
            ),
            self.user.id,
        )

    def test_meeting_client_forwards_idempotency_key_with_signed_principal(self) -> None:
        from app.config.settings import GatewaySettings
        from app.services.meeting_client import MeetingServiceClient
        from shared.schemas.meeting_submission import MeetingSubmissionRequest
        from shared.security.internal_principal import verify_internal_principal

        settings = GatewaySettings(_env_file=None)
        private_key = serialization.load_pem_private_key(
            settings.internal_principal_private_key.get_secret_value().encode(), password=None
        )
        public_key = private_key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        ).decode()
        request_payload = MeetingSubmissionRequest.model_validate(
            {
                "meeting": {"organization_id": str(uuid.uuid4()), "title": "Planning"},
                "transcript": {"language": "en", "segments": [{"index": 0, "text": "Review plan."}]},
                "requested_operations": ["summary"],
            }
        )
        expected = {
            "meeting_id": str(uuid.uuid4()),
            "transcript_id": str(uuid.uuid4()),
            "processing_status": "queued",
        }
        transport = MagicMock()
        transport.request = AsyncMock(
            return_value=importlib.import_module("app.services.meeting_client").httpx.Response(
                201, json=expected
            )
        )
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=transport)
        context.__aexit__ = AsyncMock(return_value=False)
        service_client = MeetingServiceClient(settings)

        with patch.object(importlib.import_module("app.services.meeting_client").httpx, "AsyncClient", return_value=context):
            result = asyncio.run(
                service_client.submit_meeting(
                    request_payload,
                    idempotency_key="owner-key-1",
                    user_id=self.user.id,
                    request_id="submit-correlation",
                )
            )

        self.assertEqual(str(result.meeting_id), expected["meeting_id"])
        args = transport.request.await_args.args
        kwargs = transport.request.await_args.kwargs
        self.assertEqual(args[0:2], ("POST", "/meetings/submit"))
        self.assertEqual(kwargs["headers"]["Idempotency-Key"], "owner-key-1")
        self.assertEqual(kwargs["headers"]["X-Request-ID"], "submit-correlation")
        principal = kwargs["headers"]["Authorization"].removeprefix("Bearer ")
        self.assertEqual(
            verify_internal_principal(
                principal,
                public_key=public_key,
                algorithm=settings.internal_principal_algorithm,
                issuer=settings.internal_principal_issuer,
                audience="meeting-service",
            ),
            self.user.id,
        )

    def test_client_lists_owned_meetings_with_typed_response_and_signed_owner(self) -> None:
        from shared.security.internal_principal import verify_internal_principal
        from app.config.settings import GatewaySettings

        settings = GatewaySettings(_env_file=None)
        private_key = serialization.load_pem_private_key(
            settings.internal_principal_private_key.get_secret_value().encode(), password=None
        )
        public_key = private_key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        ).decode()
        client_module = importlib.import_module("app.services.meeting_client")
        now = datetime.now(timezone.utc).isoformat()
        transport = MagicMock()
        transport.request = AsyncMock(return_value=client_module.httpx.Response(200, json={
            "items": [{
                "id": str(uuid.uuid4()), "title": "Planning", "description": None,
                "scheduled_at": now, "participants": [], "status": "ready",
                "created_at": now, "updated_at": now, "processing_status": "completed",
            }],
            "pagination": {"page": 1, "page_size": 5, "total": 1, "total_pages": 1},
        }))
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=transport)
        context.__aexit__ = AsyncMock(return_value=False)
        service_client = client_module.MeetingServiceClient(settings)

        async def invoke():
            with patch.object(client_module.httpx, "AsyncClient", return_value=context):
                return await service_client.list_owned_meetings(
                    page=1, page_size=5, user_id=self.user.id, request_id="owned-meetings-id"
                )

        result = asyncio.run(invoke())
        self.assertEqual(result.items[0].processing_status, "completed")
        args, kwargs = transport.request.await_args
        self.assertEqual(args, ("GET", "/meetings/owned?page=1&page_size=5"))
        self.assertEqual(kwargs["headers"]["X-Request-ID"], "owned-meetings-id")
        principal = kwargs["headers"]["Authorization"].removeprefix("Bearer ")
        self.assertEqual(
            verify_internal_principal(
                principal, public_key=public_key,
                algorithm=settings.internal_principal_algorithm,
                issuer=settings.internal_principal_issuer, audience="meeting-service",
            ),
            self.user.id,
        )

    def test_personal_organization_client_uses_signed_meeting_audience_and_request_id(self) -> None:
        from app.config.settings import GatewaySettings
        from shared.security.internal_principal import verify_internal_principal

        settings = GatewaySettings(_env_file=None)
        private_key = serialization.load_pem_private_key(
            settings.internal_principal_private_key.get_secret_value().encode(),
            password=None,
        )
        public_key = private_key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()
        client_module = importlib.import_module("app.services.meeting_client")
        response = client_module.httpx.Response(
            200,
            json={
                "id": str(uuid.uuid4()),
                "name": "Personal workspace",
                "role": "owner",
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        transport = MagicMock()
        transport.request = AsyncMock(return_value=response)
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=transport)
        context.__aexit__ = AsyncMock(return_value=False)
        service_client = client_module.MeetingServiceClient(settings)

        async def invoke():
            with patch.object(client_module.httpx, "AsyncClient", return_value=context):
                return await service_client.get_personal_organization(
                    user_id=self.user.id, request_id="personal-org-signed"
                )

        result = asyncio.run(invoke())
        self.assertEqual(result.role, "owner")
        args, kwargs = transport.request.await_args
        self.assertEqual(args, ("GET", "/organizations/personal"))
        self.assertEqual(kwargs["headers"]["X-Request-ID"], "personal-org-signed")
        token = kwargs["headers"]["Authorization"].removeprefix("Bearer ")
        self.assertEqual(
            verify_internal_principal(
                token,
                public_key=public_key,
                algorithm=settings.internal_principal_algorithm,
                issuer=settings.internal_principal_issuer,
                audience="meeting-service",
            ),
            self.user.id,
        )
