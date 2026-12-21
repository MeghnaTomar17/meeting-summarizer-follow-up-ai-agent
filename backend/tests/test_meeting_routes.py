"""Route tests for the internal meeting-service Meeting API slice."""

from __future__ import annotations

from fastapi.routing import iter_route_contexts

import importlib
import sys
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND_ROOT / "meeting-service"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _load_meeting_app() -> tuple[FastAPI, object]:
    for key in list(sys.modules):
        if key == "app" or key.startswith("app."):
            del sys.modules[key]
    while str(MEETING_ROOT) in sys.path:
        sys.path.remove(str(MEETING_ROOT))
    sys.path.insert(0, str(MEETING_ROOT))

    main_module = importlib.import_module("app.main")
    routes_module = importlib.import_module("app.routes.meetings")
    return main_module.app, routes_module.get_meeting_service


class MeetingRouteTestCase(unittest.TestCase):
    def setUp(self) -> None:
        from shared.config.base import AppEnv
        from shared.utils.logger import configure_logging

        configure_logging(
            service_name="meeting-service",
            log_level="INFO",
            app_env=AppEnv.DEVELOPMENT,
        )
        self.app, self.service_dependency = _load_meeting_app()
        from app.auth.dependencies import get_authenticated_user_id

        self.authenticated_user_id = uuid.uuid4()
        self.service = MagicMock()
        self.service.create_meeting = AsyncMock()
        self.service.submit_meeting = AsyncMock()
        self.service.get_meeting = AsyncMock()
        self.service.list_meetings = AsyncMock()
        self.service.list_owned_meetings = AsyncMock()
        self.service.update_meeting = AsyncMock()
        self.service.update_meeting_status = AsyncMock()
        self.service.list_meeting_insights = AsyncMock()
        self.service.get_processing_status = AsyncMock()
        self.app.dependency_overrides[self.service_dependency] = lambda: self.service
        self.app.dependency_overrides[get_authenticated_user_id] = lambda: self.authenticated_user_id
        self.client = TestClient(self.app, raise_server_exceptions=False)

    def tearDown(self) -> None:
        self.client.close()
        self.app.dependency_overrides.clear()

    @staticmethod
    def _meeting_payload() -> dict[str, object]:
        return {
            "organization_id": str(uuid.uuid4()),
            "title": "Planning meeting",
            "description": "Quarterly planning",
            "participants": ["alice@example.com"],
        }

    @staticmethod
    def _meeting_public(meeting_id: uuid.UUID | None = None):
        from shared.schemas.meeting import MeetingPublic, MeetingStatus

        now = datetime.now(timezone.utc)
        return MeetingPublic(
            id=str(meeting_id or uuid.uuid4()),
            title="Planning meeting",
            description="Quarterly planning",
            participants=["alice@example.com"],
            status=MeetingStatus.PENDING,
            created_at=now,
            updated_at=now,
        )

    def test_meetings_router_is_mounted(self) -> None:
        paths = [route.path for route in iter_route_contexts(self.app.routes)]
        self.assertIn("/meetings", paths)
        self.assertIn("/meetings/{meeting_id}", paths)
        self.assertIn("/meetings/{meeting_id}/status", paths)
        self.assertIn("/meetings/{meeting_id}/insights", paths)
        self.assertIn("/meetings/{meeting_id}/processing-status", paths)
        self.assertIn("/organizations/personal", paths)

    def test_personal_organization_route_uses_verified_internal_user(self) -> None:
        from app.auth.dependencies import get_authenticated_user_id
        from app.routes.organizations import get_organization_service
        from shared.schemas.organization import PersonalOrganizationResponse

        self.service.get_personal_organization = AsyncMock(
            return_value=PersonalOrganizationResponse(
                id=str(uuid.uuid4()),
                name="Personal workspace",
                role="owner",
                created_at=datetime.now(timezone.utc),
            )
        )
        self.app.dependency_overrides[get_organization_service] = lambda: self.service
        response = self.client.get("/organizations/personal")
        self.assertEqual(response.status_code, 200, response.text)
        self.service.get_personal_organization.assert_awaited_once_with(
            self.authenticated_user_id
        )
        self.app.dependency_overrides.pop(get_authenticated_user_id)
        response = self.client.get("/organizations/personal")
        self.assertEqual(response.status_code, 401)

    def test_details_resources_require_owned_meeting_before_repository_read(self) -> None:
        from shared.exceptions.common import ForbiddenError
        meeting_id = uuid.uuid4()
        self.service.list_meeting_insights.side_effect = ForbiddenError()
        response = self.client.get(f"/meetings/{meeting_id}/insights")
        self.assertEqual(response.status_code, 403)
        self.service.list_meeting_insights.assert_awaited_once_with(
            str(meeting_id), self.authenticated_user_id, page=1, page_size=20
        )

        from shared.schemas.processing_status import MeetingProcessingStatus
        self.service.get_processing_status.return_value = MeetingProcessingStatus(meeting_id=meeting_id)
        response = self.client.get(f"/meetings/{meeting_id}/processing-status")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()["status"])
        self.service.get_processing_status.assert_awaited_once_with(str(meeting_id), self.authenticated_user_id)

    def test_missing_internal_principal_is_unauthorized(self) -> None:
        from app.auth.dependencies import get_authenticated_user_id

        self.app.dependency_overrides.pop(get_authenticated_user_id)
        response = self.client.get(f"/meetings/{uuid.uuid4()}")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "UNAUTHORIZED")
        self.assertEqual(self.client.get("/meetings/owned").status_code, 401)
        self.service.list_owned_meetings.assert_not_awaited()
        self.service.get_meeting.assert_not_called()

    def test_future_occurrence_rejected_before_create_submission_or_edit(self):
        now = datetime(2026, 12, 20, 0, 30, tzinfo=timezone.utc)
        with patch("shared.schemas.meeting._utc_now", return_value=now):
            for stamp in ("2026-12-19T16:30:00.001-08:00", "2026-12-20T16:00:00-08:00"):
                fields = {"scheduled_at": stamp, "timezone_name": "America/Los_Angeles"}
                meeting = {**self._meeting_payload(), **fields}
                for response in (
                    self.client.post("/meetings", json=meeting),
                    self.client.patch(f"/meetings/{uuid.uuid4()}", json=fields),
                    self.client.post("/meetings/submit", headers={"Idempotency-Key": "future-1"}, json={
                        "meeting": meeting, "transcript": {"language": "en", "segments": [{"index": 0, "text": "Notes"}]},
                        "requested_operations": ["summary"],
                    }),
                ):
                    self.assertEqual(response.status_code, 422, response.text)
                    error = response.json()["error"]["details"][0]
                    self.assertTrue(error["field"].endswith("scheduled_at"))
                    self.assertEqual(error["type"], "future_meeting")
                    self.assertEqual(error["message"], "Meeting date and time cannot be in the future.")
        self.service.create_meeting.assert_not_called()
        self.service.submit_meeting.assert_not_called()
        self.service.update_meeting.assert_not_called()

    def test_occurrence_accepts_past_and_equal_instants_on_create_and_edit(self):
        self.service.update_meeting.return_value = self.service.create_meeting.return_value = self._meeting_public()
        now = datetime(2026, 12, 20, 0, 30, tzinfo=timezone.utc)
        with patch("shared.schemas.meeting._utc_now", return_value=now):
            for stamp in ("2026-12-19T23:59:00+05:30", "2026-12-20T05:59:00+05:30", "2026-12-20T06:00:00+05:30"):
                fields = {"scheduled_at": stamp, "timezone_name": "Asia/Kolkata"}
                self.assertEqual(self.client.post("/meetings", json={**self._meeting_payload(), **fields}).status_code, 201)
                self.assertEqual(self.client.patch(f"/meetings/{uuid.uuid4()}", json=fields).status_code, 200)
                self.assertEqual(self.service.update_meeting.await_args.args[1].scheduled_at, datetime.fromisoformat(stamp))

    def test_future_deadlines_and_read_models_are_unrestricted(self):
        from shared.schemas.task import TaskCreate, TaskUpdate
        from shared.schemas.followup import FollowupInDB
        from shared.schemas.meeting import MeetingPublic, MeetingUpdate
        now = datetime(2026, 12, 20, tzinfo=timezone.utc)
        later = datetime(2026, 12, 22, tzinfo=timezone.utc)
        with patch("shared.schemas.meeting._utc_now", return_value=now):
            self.assertEqual(TaskCreate(title="Notes", due_at=later).due_at, later)
            self.assertEqual(TaskUpdate(due_at=later, expected_version=1).due_at, later)
            followup = FollowupInDB(
                id=str(uuid.uuid4()), meeting_id=str(uuid.uuid4()), subject="Notes", body_html="Notes",
                recipients=[], created_at=now, scheduled_at=later, status="scheduled",
            )
            self.assertEqual(followup.scheduled_at, later)
            with self.assertRaisesRegex(ValueError, "supported UTC range"):
                MeetingUpdate(scheduled_at="9999-12-31T23:59:00-08:00")
            existing = self._meeting_public().model_dump()
            existing["scheduled_at"] = later
            self.assertEqual(MeetingPublic.model_validate(existing).scheduled_at, later)
            self.assertNotIn("scheduled_at", MeetingUpdate(title="Notes").model_fields_set)
            with self.assertRaisesRegex(ValueError, "UTC offset"):
                MeetingUpdate(scheduled_at="2026-12-20T00:00:00")

    def test_create_meeting_returns_created_dto_from_service(self) -> None:
        created = self._meeting_public()
        self.service.create_meeting.return_value = created
        payload = self._meeting_payload()

        response = self.client.post("/meetings", json=payload)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["id"], created.id)
        self.assertEqual(response.json()["status"], "pending")
        submitted = self.service.create_meeting.await_args.args[0]
        self.assertEqual(submitted.model_dump(exclude_none=True), payload)
        self.service.get_meeting.assert_not_called()

    def test_atomic_submission_uses_verified_owner_and_header_key(self) -> None:
        from shared.schemas.meeting_submission import MeetingSubmissionReceipt

        receipt = MeetingSubmissionReceipt(
            meeting_id=uuid.uuid4(),
            transcript_id=uuid.uuid4(),
            processing_status="queued",
        )
        self.service.submit_meeting.return_value = receipt
        response = self.client.post(
            "/meetings/submit",
            headers={"Idempotency-Key": "meeting-submit-1"},
            json={
                "meeting": {"organization_id": str(uuid.uuid4()), "title": "Planning"},
                "transcript": {"language": "en", "segments": [{"index": 0, "text": "Review plan."}]},
                "requested_operations": ["summary"],
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        args = self.service.submit_meeting.await_args
        self.assertEqual(args.args[1], self.authenticated_user_id)
        self.assertEqual(args.args[2], "meeting-submit-1")

        rejected = self.client.post(
            "/meetings/submit",
            headers={"Idempotency-Key": "meeting-submit-2"},
            json={
                "meeting": {"organization_id": str(uuid.uuid4()), "title": "Planning"},
                "owner_id": str(uuid.uuid4()),
                "transcript": {"language": "en", "segments": [{"index": 0, "text": "Review plan."}]},
                "requested_operations": ["summary"],
            },
        )
        self.assertEqual(rejected.status_code, 422)
        self.assertEqual(self.service.submit_meeting.await_count, 1)

    def test_get_meeting_returns_dto_from_service(self) -> None:
        meeting_id = uuid.uuid4()
        meeting = self._meeting_public(meeting_id)
        self.service.get_meeting.return_value = meeting

        response = self.client.get(f"/meetings/{meeting_id}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], str(meeting_id))
        self.service.get_meeting.assert_awaited_once_with(str(meeting_id), self.authenticated_user_id)
        self.service.create_meeting.assert_not_called()

    def test_list_meetings_returns_paginated_dtos_and_forwards_pagination(self) -> None:
        from shared.schemas.pagination import build_paginated_response

        organization_id = uuid.uuid4()
        meetings = [self._meeting_public(), self._meeting_public()]
        self.service.list_meetings.return_value = build_paginated_response(
            meetings,
            page=2,
            page_size=2,
            total=5,
        )

        response = self.client.get(
            "/meetings",
            params={
                "organization_id": str(organization_id),
                "page": 2,
                "page_size": 2,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["id"] for item in response.json()["items"]], [
            meeting.id for meeting in meetings
        ])
        self.assertEqual(
            response.json()["pagination"],
            {"page": 2, "page_size": 2, "total": 5, "total_pages": 3},
        )
        self.service.list_meetings.assert_awaited_once_with(
            str(organization_id),
            page=2,
            limit=2,
            offset=2,
        )
        self.service.create_meeting.assert_not_called()
        self.service.get_meeting.assert_not_called()

    def test_list_meetings_returns_empty_page(self) -> None:
        from shared.schemas.pagination import build_paginated_response

        self.service.list_meetings.return_value = build_paginated_response(
            [],
            page=1,
            page_size=20,
            total=0,
        )

        response = self.client.get(
            "/meetings",
            params={"organization_id": str(uuid.uuid4())},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["items"], [])
        self.assertEqual(
            response.json()["pagination"],
            {"page": 1, "page_size": 20, "total": 0, "total_pages": 0},
        )

    def test_owned_meeting_list_uses_internal_principal_and_bounded_pagination(self) -> None:
        from shared.jobs.lifecycle import JobStatus
        from shared.schemas.meeting import MeetingCollectionItem
        from shared.schemas.pagination import build_paginated_response

        now = datetime.now(timezone.utc)
        item = MeetingCollectionItem(
            id=str(uuid.uuid4()), title="Planning", scheduled_at=now, status="ready",
            created_at=now, updated_at=now, processing_status=JobStatus.COMPLETED,
        )
        self.service.list_owned_meetings.return_value = build_paginated_response(
            [item], page=2, page_size=3, total=4
        )
        response = self.client.get("/meetings/owned?page=2&page_size=3&owner_id=" + str(uuid.uuid4()))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["items"][0]["processing_status"], "completed")
        self.service.list_owned_meetings.assert_awaited_once_with(
            self.authenticated_user_id, page=2, limit=3, offset=3
        )
        self.assertEqual(self.client.get("/meetings/owned?page_size=101").status_code, 422)
        self.assertEqual(self.service.list_owned_meetings.await_count, 1)

    def test_list_meetings_invalid_organization_id_uses_standard_validation_response(
        self,
    ) -> None:
        from shared.exceptions.common import ValidationError

        self.service.list_meetings.side_effect = ValidationError(
            "Invalid organization ID."
        )

        response = self.client.get(
            "/meetings",
            params={"organization_id": "not-a-uuid"},
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "VALIDATION_ERROR")
        self.assertEqual(
            response.json()["error"]["message"], "Invalid organization ID."
        )

    def test_list_meetings_rejects_invalid_pagination_before_calling_service(self) -> None:
        response = self.client.get(
            "/meetings",
            params={"organization_id": str(uuid.uuid4()), "page": 0},
        )

        self.assertEqual(response.status_code, 422)
        self.service.list_meetings.assert_not_called()

    def test_missing_meeting_uses_standard_not_found_response(self) -> None:
        from shared.exceptions.common import NotFoundError

        self.service.get_meeting.side_effect = NotFoundError("Meeting not found.")

        response = self.client.get(f"/meetings/{uuid.uuid4()}")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "NOT_FOUND")
        self.assertEqual(response.json()["error"]["message"], "Meeting not found.")
        self.assertIn("X-Request-ID", response.headers)

    def test_invalid_meeting_id_uses_standard_validation_response(self) -> None:
        from shared.exceptions.common import ValidationError

        self.service.get_meeting.side_effect = ValidationError("Invalid meeting ID.")

        response = self.client.get("/meetings/not-a-uuid")

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "VALIDATION_ERROR")
        self.assertEqual(response.json()["error"]["message"], "Invalid meeting ID.")

    def test_update_meeting_returns_dto_from_service(self) -> None:
        meeting_id = uuid.uuid4()
        updated = self._meeting_public(meeting_id)
        updated.title = "Updated planning meeting"
        self.service.update_meeting.return_value = updated
        payload = {"title": "Updated planning meeting"}

        response = self.client.patch(f"/meetings/{meeting_id}", json=payload)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], str(meeting_id))
        self.assertEqual(response.json()["title"], "Updated planning meeting")
        submitted = self.service.update_meeting.await_args.args
        self.assertEqual(submitted[0], str(meeting_id))
        self.assertEqual(submitted[1].model_dump(exclude_unset=True), payload)
        self.service.create_meeting.assert_not_called()
        self.service.get_meeting.assert_not_called()
        self.service.list_meetings.assert_not_called()

    def test_update_missing_meeting_uses_standard_not_found_response(self) -> None:
        from shared.exceptions.common import NotFoundError

        self.service.update_meeting.side_effect = NotFoundError("Meeting not found.")

        response = self.client.patch(
            f"/meetings/{uuid.uuid4()}",
            json={"title": "Updated planning meeting"},
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "NOT_FOUND")
        self.assertEqual(response.json()["error"]["message"], "Meeting not found.")

    def test_update_invalid_meeting_id_uses_standard_validation_response(self) -> None:
        from shared.exceptions.common import ValidationError

        self.service.update_meeting.side_effect = ValidationError("Invalid meeting ID.")

        response = self.client.patch(
            "/meetings/not-a-uuid",
            json={"title": "Updated planning meeting"},
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "VALIDATION_ERROR")
        self.assertEqual(response.json()["error"]["message"], "Invalid meeting ID.")

    def test_update_rejects_null_title_before_calling_service(self) -> None:
        response = self.client.patch(
            f"/meetings/{uuid.uuid4()}",
            json={"title": None},
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "VALIDATION_ERROR")
        self.service.update_meeting.assert_not_called()

    def test_update_rejects_null_participants_before_calling_service(self) -> None:
        response = self.client.patch(
            f"/meetings/{uuid.uuid4()}",
            json={"participants": None},
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "VALIDATION_ERROR")
        self.service.update_meeting.assert_not_called()

    def test_update_unexpected_error_uses_safe_standard_response(self) -> None:
        self.service.update_meeting.side_effect = RuntimeError("database failed")

        response = self.client.patch(
            f"/meetings/{uuid.uuid4()}",
            json={"title": "Updated planning meeting"},
        )

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "INTERNAL_SERVER_ERROR")

    def test_update_status_returns_dto_and_forwards_status(self) -> None:
        from shared.schemas.meeting import MeetingStatus

        meeting_id = uuid.uuid4()
        updated = self._meeting_public(meeting_id)
        updated.status = MeetingStatus.PROCESSING
        self.service.update_meeting_status.return_value = updated

        response = self.client.patch(
            f"/meetings/{meeting_id}/status",
            json={"status": "processing"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "processing")
        self.service.update_meeting_status.assert_awaited_once_with(
            str(meeting_id),
            MeetingStatus.PROCESSING,
            self.authenticated_user_id,
        )
        self.service.update_meeting.assert_not_called()

    def test_update_status_accepts_every_defined_status(self) -> None:
        from shared.schemas.meeting import MeetingStatus

        meeting_id = uuid.uuid4()
        self.service.update_meeting_status.return_value = self._meeting_public(meeting_id)

        for status_value in MeetingStatus:
            with self.subTest(status=status_value.value):
                self.service.update_meeting_status.reset_mock()
                response = self.client.patch(
                    f"/meetings/{meeting_id}/status",
                    json={"status": status_value.value},
                )

                self.assertEqual(response.status_code, 200)
                self.service.update_meeting_status.assert_awaited_once_with(
                    str(meeting_id),
                    status_value,
                    self.authenticated_user_id,
                )

    def test_update_status_rejects_invalid_status_before_calling_service(self) -> None:
        response = self.client.patch(
            f"/meetings/{uuid.uuid4()}/status",
            json={"status": "invalid"},
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "VALIDATION_ERROR")
        self.service.update_meeting_status.assert_not_called()

    def test_update_status_rejects_unexpected_request_fields(self) -> None:
        response = self.client.patch(
            f"/meetings/{uuid.uuid4()}/status",
            json={"status": "ready", "title": "Not allowed"},
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "VALIDATION_ERROR")
        self.service.update_meeting_status.assert_not_called()

    def test_update_status_missing_meeting_uses_standard_not_found_response(self) -> None:
        from shared.exceptions.common import NotFoundError

        self.service.update_meeting_status.side_effect = NotFoundError("Meeting not found.")

        response = self.client.patch(
            f"/meetings/{uuid.uuid4()}/status",
            json={"status": "ready"},
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "NOT_FOUND")
        self.assertIn("X-Request-ID", response.headers)

    def test_update_status_unexpected_error_uses_safe_standard_response(self) -> None:
        self.service.update_meeting_status.side_effect = RuntimeError("database failed")

        response = self.client.patch(
            f"/meetings/{uuid.uuid4()}/status",
            json={"status": "ready"},
        )

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "INTERNAL_SERVER_ERROR")
        self.assertNotIn("database failed", response.text)


if __name__ == "__main__":
    unittest.main()
