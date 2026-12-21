"""Gate B: participant normalization, contracts, service rules and gateway proxying.

These run without a database. The same rules are exercised against real
PostgreSQL in test_meeting_participants_postgres_integration.py (opt-in).
"""

from __future__ import annotations

import asyncio
import importlib
import re
import sys
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient
from pydantic import ValidationError

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from shared.schemas.meeting import MeetingCreateRequest, MeetingUpdate  # noqa: E402
from shared.schemas.participant import (  # noqa: E402
    ParticipantCreate,
    ParticipantMerge,
    ParticipantUpdate,
)
from shared.utils.participants import (  # noqa: E402
    MAX_PARTICIPANTS_PER_MEETING,
    name_key,
    normalize_display_name,
    normalize_email,
    normalize_participant_names,
)


class NormalizationTests(unittest.TestCase):
    def test_names_are_trimmed_and_deduplicated_ignoring_case_in_entry_order(self) -> None:
        self.assertEqual(
            normalize_participant_names(["  Mira ", "mira", "", "   ", "Jonah", "JONAH ", "Kai"]),
            ["Mira", "Jonah", "Kai"],
        )

    def test_invalid_names_are_rejected_not_silently_fixed(self) -> None:
        for bad in ("", "   ", "x" * 201, "line\nbreak", "tab\there", "nul\x00"):
            with self.subTest(bad=bad[:12]), self.assertRaises(ValueError):
                normalize_display_name(bad)
        with self.assertRaises(ValueError):
            normalize_participant_names(["x" * 201])
        with self.assertRaises(ValueError):
            normalize_participant_names([f"p{i}" for i in range(MAX_PARTICIPANTS_PER_MEETING + 1)])

    def test_name_key_matches_the_database_uniqueness_rule(self) -> None:
        self.assertEqual(name_key("  Priya Mehta "), name_key("priya mehta"))
        self.assertNotEqual(name_key("Priya"), name_key("Priya M"))

    def test_email_is_validated_lowercased_and_never_derived(self) -> None:
        self.assertEqual(normalize_email(" Priya.Mehta@Example.COM "), "priya.mehta@example.com")
        for bad in ("", "priya", "priya@", "@example.com", "a b@example.com", "a@b", "x" * 250 + "@e.co"):
            with self.subTest(bad=bad[:15]), self.assertRaises(ValueError):
                normalize_email(bad)


class ContractTests(unittest.TestCase):
    def test_create_defaults_to_unconfirmed_and_forbids_unknown_fields(self) -> None:
        payload = ParticipantCreate(display_name=" Neha ")
        self.assertEqual((payload.display_name, payload.email, payload.confirmed), ("Neha", None, False))
        with self.assertRaises(ValidationError):
            ParticipantCreate(display_name="Neha", identity_state="confirmed")
        with self.assertRaises(ValidationError):
            ParticipantCreate(display_name="Neha", email="not-an-email")
        with self.assertRaises(ValidationError):
            ParticipantCreate(display_name="Neha", meeting_id=str(uuid.uuid4()))

    def test_update_requires_a_version_and_distinguishes_clear_from_unset(self) -> None:
        with self.assertRaises(ValidationError):
            ParticipantUpdate(display_name="Neha")
        with self.assertRaises(ValidationError):
            ParticipantUpdate(expected_version=0, display_name="Neha")
        cleared = ParticipantUpdate(expected_version=1, email=None)
        self.assertIn("email", cleared.model_fields_set)
        self.assertNotIn("email", ParticipantUpdate(expected_version=1, display_name="N").model_fields_set)

    def test_merge_needs_both_versions(self) -> None:
        with self.assertRaises(ValidationError):
            ParticipantMerge(into_participant_id=str(uuid.uuid4()), expected_version=1)

    def test_meeting_write_payloads_normalize_participants_but_reads_stay_lenient(self) -> None:
        created = MeetingCreateRequest(
            organization_id=str(uuid.uuid4()), title="T", participants=[" Mira", "mira ", "Kai", ""]
        )
        self.assertEqual(created.participants, ["Mira", "Kai"])
        self.assertEqual(MeetingUpdate(participants=["A", "a"]).participants, ["A"])
        self.assertNotIn("participants", MeetingUpdate(title="x").model_fields_set)
        with self.assertRaises(ValidationError):
            MeetingCreateRequest(organization_id=str(uuid.uuid4()), title="T", participants=["x" * 201])


class MigrationParityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source = (BACKEND_ROOT / "migrations" / "versions" / "0020_meeting_participants.py").read_text(
            encoding="utf-8"
        )

    def test_chain_and_every_model_constraint_and_index_appear_in_the_migration(self) -> None:
        import shared.database.models  # noqa: F401
        from shared.database.models.meeting_participant import MeetingParticipant
        from shared.database.models.task import Task

        self.assertIn('revision: str = "0020_meeting_participants"', self.source)
        self.assertIn('down_revision: Union[str, None] = "0019_google_delivery"', self.source)
        names = {c.name for c in MeetingParticipant.__table__.constraints if c.name}
        names |= {i.name for i in MeetingParticipant.__table__.indexes}
        names |= {"fk_tasks_assignee_participant_same_meeting", "ix_tasks_assignee_participant"}
        for name in names:
            with self.subTest(name=name):
                self.assertIn(name, self.source)
        columns = {c.name for c in MeetingParticipant.__table__.columns}
        for column in columns:
            self.assertRegex(self.source, rf'"{column}"')
        self.assertIn("assignee_participant_id", {c.name for c in Task.__table__.columns})

    def test_the_task_reference_clears_only_the_participant_column_on_delete(self) -> None:
        self.assertRegex(
            self.source,
            re.compile(r"ON DELETE SET NULL \(assignee_participant_id\)"),
        )

    def test_downgrade_removes_what_upgrade_added(self) -> None:
        down = self.source.split("def downgrade()")[1]
        for fragment in ("fk_tasks_assignee_participant_same_meeting", "ix_tasks_assignee_participant",
                         "assignee_participant_id", "meeting_participants"):
            self.assertIn(fragment, down)

    def test_launcher_pins_the_current_head(self) -> None:
        root = BACKEND_ROOT.parent / "scripts"
        for name in ("task06.py", "task06_stack.py"):
            self.assertIn("0021_task_owner_edit_tracking", (root / name).read_text(encoding="utf-8"), name)


# ---- service rules with an in-memory repository -------------------------------

OWNER = uuid.uuid4()


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    async def flush(self) -> None: ...
    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None: ...
    async def refresh(self, _row) -> None: ...
    def expunge(self, _row) -> None: ...


class FakeRepository:
    def __init__(self) -> None:
        self.rows: dict[uuid.UUID, object] = {}
        self.assigned: dict[uuid.UUID, int] = {}

    def _stamp(self, row):
        now = datetime.now(timezone.utc)
        row.id = row.id or uuid.uuid4()
        row.created_at = row.created_at or now
        row.updated_at = now
        return row

    async def list_for_meeting(self, meeting_id):
        return sorted((r for r in self.rows.values() if r.meeting_id == meeting_id),
                      key=lambda r: (r.created_at, r.display_name.lower()))

    async def get(self, meeting_id, participant_id):
        row = self.rows.get(participant_id)
        return row if row is not None and row.meeting_id == meeting_id else None

    async def find_by_name_key(self, meeting_id, key, *, exclude_id=None):
        return next((r for r in self.rows.values() if r.meeting_id == meeting_id
                     and r.id != exclude_id and r.display_name.strip().lower() == key), None)

    async def find_by_email(self, meeting_id, email, *, exclude_id=None):
        return next((r for r in self.rows.values() if r.meeting_id == meeting_id
                     and r.id != exclude_id and r.email == email), None)

    async def add(self, row):
        self.rows[self._stamp(row).id] = row
        return row

    async def delete(self, row):
        self.rows.pop(row.id, None)

    async def count_assigned_tasks(self, meeting_id, participant_id):
        return self.assigned.get(participant_id, 0)

    async def reassign_tasks(self, meeting_id, from_id, to_id):
        moved = self.assigned.pop(from_id, 0)
        if to_id is not None and moved:
            self.assigned[to_id] = self.assigned.get(to_id, 0) + moved
        return moved


class ParticipantServiceRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        sys.path[:] = [p for p in sys.path if not p.endswith(("gateway-service", "ai-service"))]
        sys.path.insert(0, str(BACKEND_ROOT / "meeting-service"))
        for key in list(sys.modules):
            if key == "app" or key.startswith("app."):
                del sys.modules[key]
        service_module = importlib.import_module("app.services.participant_service")
        from shared.exceptions.common import ForbiddenError

        self.errors = importlib.import_module("shared.exceptions.common")
        self.meeting = SimpleNamespace(id=uuid.uuid4(), participants=[], created_by=OWNER)
        meetings = MagicMock()

        async def require_owned(meeting_id, user_id, *, for_update=False):
            if user_id != OWNER:
                raise ForbiddenError()
            return self.meeting

        meetings.require_owned_meeting = require_owned
        self.repo = FakeRepository()
        self.session = FakeSession()
        self.service = service_module.ParticipantService(self.session, self.repo, meetings)
        self.run = asyncio.run

    def _add(self, name, **kwargs):
        return self.run(self.service.add_participant(
            str(self.meeting.id), ParticipantCreate(display_name=name, **kwargs), OWNER))

    def _update(self, participant, **kwargs):
        return self.run(self.service.update_participant(
            str(self.meeting.id), participant.id,
            ParticipantUpdate(expected_version=participant.version, **kwargs), OWNER))

    def test_add_is_owner_added_unconfirmed_and_mirrors_names(self) -> None:
        added = self._add("Neha Verma", email="Neha@Example.com")
        self.assertEqual((added.source, added.identity_state, added.email, added.version),
                         ("owner_added", "unconfirmed", "neha@example.com", 1))
        self.assertEqual(self.meeting.participants, ["Neha Verma"])

    def test_non_owner_is_forbidden_everywhere(self) -> None:
        added = self._add("Neha")
        stranger = uuid.uuid4()
        for call in (
            self.service.list_participants(str(self.meeting.id), stranger),
            self.service.add_participant(str(self.meeting.id), ParticipantCreate(display_name="X"), stranger),
            self.service.impact(str(self.meeting.id), added.id, stranger),
            self.service.remove_participant(str(self.meeting.id), added.id, stranger, confirm_unassign=True, expected_version=1),
        ):
            with self.assertRaises(self.errors.ForbiddenError):
                self.run(call)
        self.assertEqual(len(self.repo.rows), 1)

    def test_participant_of_another_meeting_or_malformed_id_is_not_found(self) -> None:
        foreign = SimpleNamespace(id=uuid.uuid4(), meeting_id=uuid.uuid4(), display_name="Eve",
                                  original_name="Eve", email=None, source="owner_added",
                                  confirmed_at=None, name_corrected_at=None, aliases=[], version=1,
                                  created_at=None, updated_at=None)
        self.repo.rows[foreign.id] = foreign
        for identifier in (str(foreign.id), "not-a-uuid", str(uuid.uuid4())):
            with self.assertRaises(self.errors.NotFoundError):
                self.run(self.service.impact(str(self.meeting.id), identifier, OWNER))

    def test_email_change_withdraws_confirmation_but_reconfirming_in_the_same_request_keeps_it(self) -> None:
        participant = self._add("Neha", email="neha@example.com", confirmed=True)
        self.assertEqual(participant.identity_state, "confirmed")
        changed = self._update(participant, email="neha@other.example")
        self.assertEqual(changed.identity_state, "unconfirmed")
        reconfirmed = self._update(changed, email="neha@third.example", confirmed=True)
        self.assertEqual(reconfirmed.identity_state, "confirmed")
        renamed = self._update(reconfirmed, display_name="Neha V")
        self.assertEqual(renamed.identity_state, "confirmed")  # spelling fix keeps confirmation
        self.assertIsNotNone(renamed.name_corrected_at)
        self.assertEqual(renamed.original_name, "Neha")

    def test_version_conflict_duplicates_and_empty_edits(self) -> None:
        first, second = self._add("Priya"), self._add("Aarav", email="aarav@example.com")
        with self.assertRaises(self.errors.ConflictError):
            self.run(self.service.update_participant(
                str(self.meeting.id), first.id,
                ParticipantUpdate(expected_version=5, display_name="P"), OWNER))
        with self.assertRaises(self.errors.ConflictError):
            self._update(first, display_name="aarav")
        with self.assertRaises(self.errors.ConflictError):
            self._update(first, email="aarav@example.com")
        with self.assertRaises(self.errors.ValidationError):
            self.run(self.service.update_participant(
                str(self.meeting.id), first.id, ParticipantUpdate(expected_version=1), OWNER))
        same = self._update(first, display_name="Priya")  # no-op keeps the version
        self.assertEqual(same.version, 1)
        self.assertEqual(second.version, 1)

    def test_removal_needs_acknowledgement_when_tasks_reference_the_participant(self) -> None:
        participant = self._add("Priya")
        self.repo.assigned[uuid.UUID(participant.id)] = 2
        impact = self.run(self.service.impact(str(self.meeting.id), participant.id, OWNER))
        self.assertEqual(impact.assigned_tasks, 2)
        with self.assertRaises(self.errors.ConflictError):
            self.run(self.service.remove_participant(
                str(self.meeting.id), participant.id, OWNER, confirm_unassign=False, expected_version=1))
        self.assertEqual(len(self.repo.rows), 1)
        removed = self.run(self.service.remove_participant(
            str(self.meeting.id), participant.id, OWNER, confirm_unassign=True, expected_version=1))
        self.assertEqual(removed.unassigned_tasks, 2)

    def test_removing_a_participant_changed_since_the_dialog_opened_is_refused(self) -> None:
        participant = self._add("Priya")
        self._update(participant, display_name="Priya Mehta")  # another session edits it: version 2
        with self.assertRaises(self.errors.ConflictError):
            self.run(self.service.remove_participant(
                str(self.meeting.id), participant.id, OWNER, confirm_unassign=False, expected_version=1))
        self.assertEqual(len(self.repo.rows), 1)
        self.run(self.service.remove_participant(
            str(self.meeting.id), participant.id, OWNER, confirm_unassign=False, expected_version=2))
        self.assertEqual(len(self.repo.rows), 0)
        self.assertEqual(self.meeting.participants, [])

    def test_merge_is_explicit_moves_references_and_guards_emails(self) -> None:
        keep, fold = self._add("Priya"), self._add("Priya M", email="priya@example.com", confirmed=True)
        other = self._add("Rohan", email="rohan@example.com")
        self.repo.assigned[uuid.UUID(fold.id)] = 1
        with self.assertRaises(self.errors.ConflictError):
            self.run(self.service.merge_participants(
                str(self.meeting.id), fold.id,
                ParticipantMerge(into_participant_id=other.id, expected_version=1, target_expected_version=1), OWNER))
        with self.assertRaises(self.errors.ValidationError):
            self.run(self.service.merge_participants(
                str(self.meeting.id), fold.id,
                ParticipantMerge(into_participant_id=fold.id, expected_version=1, target_expected_version=1), OWNER))
        result = self.run(self.service.merge_participants(
            str(self.meeting.id), fold.id,
            ParticipantMerge(into_participant_id=keep.id, expected_version=1, target_expected_version=1), OWNER))
        self.assertEqual(result.reassigned_tasks, 1)
        self.assertEqual(result.participant.aliases, ["Priya M"])
        self.assertEqual(result.participant.email, "priya@example.com")
        self.assertEqual(result.participant.identity_state, "unconfirmed")
        self.assertEqual(self.repo.assigned[uuid.UUID(keep.id)], 1)
        self.assertEqual(sorted(self.meeting.participants), ["Priya", "Rohan"])


class GatewayParticipantRouteTests(unittest.TestCase):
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
        for method in ("list_participants", "add_participant", "update_participant",
                       "participant_impact", "merge_participant", "remove_participant"):
            setattr(self.stub, method, AsyncMock())
        self.app.dependency_overrides[routes.get_meeting_client] = lambda: self.stub
        self.app.dependency_overrides[auth.get_current_user] = lambda: self.user
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.base = f"/api/v1/meetings/{uuid.uuid4()}/participants"

    def tearDown(self) -> None:
        self.client.close()
        self.app.dependency_overrides.clear()

    def test_routes_exist_and_reject_unknown_or_unversioned_bodies_before_proxying(self) -> None:
        paths = self.app.openapi()["paths"]
        self.assertTrue(any(p.endswith("/participants") for p in paths))
        pid = uuid.uuid4()
        for method, url, body in (
            ("post", self.base, {"display_name": "X", "meeting_id": "other"}),
            ("patch", f"{self.base}/{pid}", {"display_name": "X"}),
            ("patch", f"{self.base}/{pid}", {"expected_version": 1, "user_id": "other"}),
            ("post", f"{self.base}/{pid}/merge", {"into_participant_id": str(pid)}),
        ):
            with self.subTest(url=url):
                self.assertEqual(getattr(self.client, method)(url, json=body).status_code, 422)
        self.stub.add_participant.assert_not_awaited()
        self.stub.update_participant.assert_not_awaited()
        self.stub.merge_participant.assert_not_awaited()

    def test_delete_passes_the_explicit_acknowledgement_only_when_asked(self) -> None:
        from shared.schemas.participant import ParticipantRemoval

        pid = str(uuid.uuid4())
        self.stub.remove_participant.return_value = ParticipantRemoval(
            removed_participant_id=pid, unassigned_tasks=2)
        self.assertEqual(self.client.delete(f"{self.base}/{pid}").status_code, 422)  # a version is required
        self.assertEqual(self.client.delete(f"{self.base}/{pid}?expected_version=0").status_code, 422)
        self.assertEqual(self.client.delete(f"{self.base}/{pid}?expected_version=1").status_code, 200)
        self.assertFalse(self.stub.remove_participant.await_args.kwargs["confirm_unassign"])
        self.assertEqual(self.stub.remove_participant.await_args.kwargs["expected_version"], 1)
        self.assertEqual(self.client.delete(f"{self.base}/{pid}?expected_version=3&confirm_unassign=true").status_code, 200)
        self.assertTrue(self.stub.remove_participant.await_args.kwargs["confirm_unassign"])
        # Identity always comes from the authenticated user, never the request.
        self.assertEqual(self.stub.remove_participant.await_args.kwargs["user_id"], self.user.id)


if __name__ == "__main__":
    unittest.main()
