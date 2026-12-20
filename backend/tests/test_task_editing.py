"""Gate C: task edit contract, migration parity and gateway passthrough (no database).

The same rules run against real PostgreSQL in
test_task_editing_postgres_integration.py (opt-in).
"""

from __future__ import annotations

import importlib
import sys
import unittest
import uuid
from datetime import date, datetime, time, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient
from pydantic import ValidationError

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from shared.schemas.task import TaskDue, TaskInDB, TaskUpdate  # noqa: E402


class TaskUpdateContractTests(unittest.TestCase):
    def test_content_edits_require_the_version_they_were_made_against(self) -> None:
        for fields in (
            {"title": "New"},
            {"description": "d"},
            {"description": None},
            {"assignee_id": None},
            {"assignee_participant_id": None},
            {"assignee_participant_id": str(uuid.uuid4())},
            {"due": None},
            {"due": {"day": "2026-12-23"}},
            {"due_at": "2026-12-23T00:00:00Z"},
        ):
            with self.subTest(fields=list(fields)), self.assertRaises(ValidationError):
                TaskUpdate(**fields)
            TaskUpdate(**fields, expected_version=1)

    def test_status_only_changes_stay_versionless_for_existing_clients(self) -> None:
        self.assertEqual(TaskUpdate(status="done").status.value, "done")

    def test_explicit_null_is_a_clear_and_distinct_from_not_sent(self) -> None:
        cleared = TaskUpdate(assignee_participant_id=None, due=None, expected_version=3)
        self.assertEqual(cleared.model_dump(exclude_unset=True),
                         {"assignee_participant_id": None, "due": None, "expected_version": 3})
        self.assertNotIn("due", TaskUpdate(title="x", expected_version=1).model_fields_set)

    def test_invalid_values_are_rejected(self) -> None:
        bad = (
            {"title": "   "}, {"title": "x" * 301}, {"title": None},
            {"description": "x" * 2001}, {"expected_version": 0},
            {"due": {"day": "2026-12-23", "at": "17:00:30"}},
            {"due": {"day": "2026-12-23", "at": "17:00:00+05:30"}},
            {"due": {"day": "not-a-date"}}, {"owner_edits": {}}, {"version": 2},
        )
        for fields in bad:
            with self.subTest(fields=list(fields)), self.assertRaises(ValidationError):
                TaskUpdate(**{"expected_version": 1, **fields})

    def test_due_and_due_at_together_are_ambiguous(self) -> None:
        with self.assertRaises(ValidationError):
            TaskUpdate(due={"day": "2026-12-23"}, due_at="2026-12-23T00:00:00Z", expected_version=1)

    def test_text_is_trimmed_and_blank_description_means_none(self) -> None:
        update = TaskUpdate(title="  Fix webhooks ", description="   ", expected_version=1)
        self.assertEqual((update.title, update.description), ("Fix webhooks", None))

    def test_due_input_is_whole_minute_local_time(self) -> None:
        self.assertEqual(TaskDue(day=date(2026, 12, 22), at=time(17, 0)).at, time(17, 0))
        self.assertIsNone(TaskDue(day=date(2026, 12, 22)).at)

    def test_response_exposes_provenance_without_inventing_identity(self) -> None:
        now = datetime.now(timezone.utc)
        task = TaskInDB(id="t", meeting_id="m", title="x", created_at=now, updated_at=now)
        self.assertEqual((task.version, task.owner_edited_fields, task.assignee_participant_id,
                          task.assignee_participant_name, task.assignee_id), (1, [], None, None, None))


class MigrationParityTests(unittest.TestCase):
    def test_0021_matches_the_model_and_is_reversible(self) -> None:
        import shared.database.models  # noqa: F401
        from shared.database.models.task import Task

        source = (BACKEND_ROOT / "migrations" / "versions" / "0021_task_owner_edit_tracking.py").read_text(
            encoding="utf-8")
        self.assertIn('down_revision: Union[str, None] = "0020_meeting_participants"', source)
        for column in ("version", "owner_edits"):
            self.assertIn(column, {c.name for c in Task.__table__.columns})
            self.assertRegex(source, rf'"{column}"')
        self.assertIn("ck_tasks_version", {c.name for c in Task.__table__.constraints})
        down = source.split("def downgrade()")[1]
        for fragment in ("ck_tasks_version", "owner_edits", "version"):
            self.assertIn(fragment, down)
        self.assertFalse(Task.__table__.c.version.nullable)
        self.assertFalse(Task.__table__.c.owner_edits.nullable)


class GatewayTaskUpdatePassthroughTests(unittest.TestCase):
    def setUp(self) -> None:
        for key in list(sys.modules):
            if key == "app" or key.startswith("app."):
                del sys.modules[key]
        sys.path[:] = [p for p in sys.path if not p.endswith(("meeting-service", "ai-service"))]
        sys.path.insert(0, str(BACKEND_ROOT / "gateway-service"))
        main = importlib.import_module("app.main")
        routes = importlib.import_module("app.routes.meeting_results")
        auth = importlib.import_module("app.auth.dependencies")
        self.app = main.app
        self.user = SimpleNamespace(id=uuid.uuid4())
        self.stub = MagicMock()
        self.stub.update_task = AsyncMock()
        self.app.dependency_overrides[routes.get_meeting_client] = lambda: self.stub
        self.app.dependency_overrides[auth.get_current_user] = lambda: self.user
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.url = f"/api/v1/meetings/{uuid.uuid4()}/tasks/{uuid.uuid4()}"

    def tearDown(self) -> None:
        self.client.close()
        self.app.dependency_overrides.clear()

    def _ok(self) -> None:
        now = datetime.now(timezone.utc)
        self.stub.update_task.return_value = TaskInDB(
            id="t", meeting_id="m", title="x", version=2, assignee_participant_id="p",
            assignee_participant_name="Dev", owner_edited_fields=["assignee"],
            created_at=now, updated_at=now)

    def test_versioned_assignment_and_deadline_reach_the_meeting_service_and_come_back(self) -> None:
        self._ok()
        participant = str(uuid.uuid4())
        response = self.client.patch(self.url, json={
            "assignee_participant_id": participant, "due": {"day": "2026-12-22", "at": "17:00"},
            "expected_version": 1})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual((body["assignee_participant_name"], body["version"], body["owner_edited_fields"]),
                         ("Dev", 2, ["assignee"]))
        payload = self.stub.update_task.await_args.args[2]
        self.assertEqual(payload.assignee_participant_id, participant)
        self.assertEqual(payload.due.at, time(17, 0))
        self.assertEqual(self.stub.update_task.await_args.kwargs["user_id"], self.user.id)

    def test_unversioned_content_edits_and_forged_fields_are_rejected_at_the_gateway(self) -> None:
        for body in (
            {"title": "x"},
            {"assignee_participant_id": None},
            {"expected_version": 1, "version": 9},
            {"expected_version": 1, "owner_edits": {"title": {}}},
            {"expected_version": 1, "meeting_id": str(uuid.uuid4())},
        ):
            with self.subTest(body=list(body)):
                self.assertEqual(self.client.patch(self.url, json=body).status_code, 422)
        self.stub.update_task.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
