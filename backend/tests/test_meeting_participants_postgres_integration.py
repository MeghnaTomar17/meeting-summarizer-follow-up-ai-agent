"""Opt-in PostgreSQL checks for owner-managed meeting participants (Gate B).

Runs the real MeetingService and ParticipantService against an explicitly
approved, migrated (head 0020), disposable PostgreSQL target. Skipped unless
RUN_POSTGRES_INTEGRATION=1 and the dedicated test-target variables are set.
"""

from __future__ import annotations

import asyncio
import os
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock

from backend.tests.integration_target_safety import validate_postgres_target

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND_ROOT / "meeting-service"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


@unittest.skipUnless(
    os.environ.get("RUN_POSTGRES_INTEGRATION") == "1",
    "Set RUN_POSTGRES_INTEGRATION=1 to run PostgreSQL integration tests",
)
class MeetingParticipantsPostgresTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        for key in list(sys.modules):
            if key == "app" or key.startswith("app."):
                del sys.modules[key]
        while str(MEETING_ROOT) in sys.path:
            sys.path.remove(str(MEETING_ROOT))
        sys.path.insert(0, str(MEETING_ROOT))
        from shared.config.base import get_base_settings
        from shared.database.session import get_session_factory, init_database

        settings = get_base_settings()
        test_database_url, _ = validate_postgres_target(
            test_url=os.environ.get("POSTGRES_INTEGRATION_TEST_DATABASE_URL"),
            application_url=os.environ.get("DATABASE_URL"),
            expected_host=os.environ.get("POSTGRES_TEST_EXPECTED_HOST"),
            expected_port=os.environ.get("POSTGRES_TEST_EXPECTED_PORT"),
            expected_database=os.environ.get("POSTGRES_TEST_EXPECTED_DATABASE"),
        )
        await init_database(
            test_database_url,
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout,
            pool_recycle=settings.database_pool_recycle,
            echo=False,
        )
        self.session_factory = get_session_factory()
        self.owner, self.other_owner = uuid.uuid4(), uuid.uuid4()
        self.org = uuid.uuid4()
        self.meeting_ids: list[str] = []

    async def asyncTearDown(self) -> None:
        from shared.database.models.meeting import Meeting
        from shared.database.session import close_database
        from sqlalchemy import delete

        try:
            async with self.session_factory() as session:
                if self.meeting_ids:
                    await session.execute(
                        delete(Meeting).where(
                            Meeting.id.in_([uuid.UUID(i) for i in self.meeting_ids])
                        )
                    )
                    await session.commit()
        finally:
            await close_database()

    # ---- helpers ----------------------------------------------------------
    def _services(self, session):
        from app.repositories.meeting_repository import MeetingRepository
        from app.repositories.participant_repository import ParticipantRepository
        from app.repositories.transcript_repository import TranscriptRepository
        from app.services.meeting_service import MeetingService
        from app.services.participant_service import ParticipantService

        meetings = MeetingService(
            session, MeetingRepository(session), TranscriptRepository(session)
        )
        meetings._organization_authorization = AsyncMock()
        return meetings, ParticipantService(
            session, ParticipantRepository(session), meetings
        )

    async def _meeting(self, names, owner=None) -> str:
        from shared.schemas.meeting import MeetingCreateRequest

        async with self.session_factory() as session:
            meetings, _ = self._services(session)
            created = await meetings.create_meeting(
                MeetingCreateRequest(
                    organization_id=str(self.org),
                    title="Atlas",
                    participants=names,
                ),
                owner or self.owner,
            )
        self.meeting_ids.append(created.id)
        return created.id

    async def _call(self, method, *args, user=None, **kwargs):
        async with self.session_factory() as session:
            _, participants = self._services(session)
            return await getattr(participants, method)(*args, user or self.owner, **kwargs)

    async def _list(self, meeting_id, user=None):
        async with self.session_factory() as session:
            _, participants = self._services(session)
            return (await participants.list_participants(meeting_id, user or self.owner)).items

    async def _meeting_names(self, meeting_id) -> list[str]:
        from shared.database.models.meeting import Meeting

        async with self.session_factory() as session:
            row = await session.get(Meeting, uuid.UUID(meeting_id))
            return list(row.participants)

    async def _task(self, meeting_id, participant_id=None) -> uuid.UUID:
        from shared.database.models.task import Task

        task_id = uuid.uuid4()
        async with self.session_factory() as session:
            session.add(
                Task(
                    id=task_id,
                    meeting_id=uuid.UUID(meeting_id),
                    title="Fix webhooks",
                    suggested_assignee_name="Priya",
                    assignee_participant_id=(
                        uuid.UUID(participant_id) if participant_id else None
                    ),
                )
            )
            await session.commit()
        return task_id

    async def _task_assignee(self, task_id):
        from shared.database.models.task import Task

        async with self.session_factory() as session:
            row = await session.get(Task, task_id)
            return row.assignee_participant_id, row.suggested_assignee_name

    # ---- tests ------------------------------------------------------------
    async def test_creation_normalizes_listed_names_into_unconfirmed_entries(self) -> None:
        meeting_id = await self._meeting(["Priya Mehta", " priya mehta ", "", "Aarav"])
        items = await self._list(meeting_id)
        self.assertEqual(sorted(i.display_name for i in items), ["Aarav", "Priya Mehta"])
        for item in items:
            self.assertEqual(item.identity_state, "unconfirmed")
            self.assertEqual(item.source, "meeting_form")
            self.assertEqual(item.original_name, item.display_name)
            self.assertIsNone(item.email)
            self.assertEqual(item.version, 1)
        self.assertEqual(sorted(await self._meeting_names(meeting_id)), ["Aarav", "Priya Mehta"])

    async def test_edit_confirm_and_email_rules_persist_across_sessions(self) -> None:
        from shared.schemas.participant import ParticipantCreate, ParticipantUpdate

        meeting_id = await self._meeting(["Priya"])
        (priya,) = await self._list(meeting_id)
        edited = await self._call(
            "update_participant", meeting_id, priya.id,
            ParticipantUpdate(expected_version=1, display_name="Priya Mehta"),
        )
        self.assertEqual((edited.display_name, edited.original_name, edited.version), ("Priya Mehta", "Priya", 2))
        self.assertIsNotNone(edited.name_corrected_at)
        self.assertEqual(await self._meeting_names(meeting_id), ["Priya Mehta"])

        confirmed = await self._call(
            "update_participant", meeting_id, priya.id,
            ParticipantUpdate(expected_version=2, email="Priya.Mehta@Example.com", confirmed=True),
        )
        self.assertEqual(confirmed.email, "priya.mehta@example.com")
        self.assertEqual(confirmed.identity_state, "confirmed")

        changed = await self._call(
            "update_participant", meeting_id, priya.id,
            ParticipantUpdate(expected_version=3, email="priya@other.example"),
        )
        self.assertEqual(changed.identity_state, "unconfirmed")
        self.assertIsNone(changed.confirmed_at)

        cleared = await self._call(
            "update_participant", meeting_id, priya.id,
            ParticipantUpdate(expected_version=4, email=None),
        )
        self.assertIsNone(cleared.email)

        added = await self._call(
            "add_participant", meeting_id,
            ParticipantCreate(display_name="Neha Verma", email="neha@example.com"),
        )
        self.assertEqual((added.source, added.identity_state), ("owner_added", "unconfirmed"))
        reloaded = {i.display_name: i for i in await self._list(meeting_id)}
        self.assertEqual(reloaded["Neha Verma"].email, "neha@example.com")
        self.assertEqual(reloaded["Priya Mehta"].version, 5)

    async def test_stale_duplicate_and_invalid_edits_are_rejected(self) -> None:
        from shared.exceptions.common import ConflictError, ValidationError
        from shared.schemas.participant import ParticipantCreate, ParticipantUpdate

        meeting_id = await self._meeting(["Priya", "Aarav"])
        items = {i.display_name: i for i in await self._list(meeting_id)}
        with self.assertRaises(ConflictError):  # stale version
            await self._call("update_participant", meeting_id, items["Priya"].id,
                             ParticipantUpdate(expected_version=9, display_name="P"))
        with self.assertRaises(ConflictError):  # duplicate name, any case
            await self._call("update_participant", meeting_id, items["Priya"].id,
                             ParticipantUpdate(expected_version=1, display_name="AARAV"))
        with self.assertRaises(ConflictError):
            await self._call("add_participant", meeting_id, ParticipantCreate(display_name="aarav"))
        await self._call("update_participant", meeting_id, items["Aarav"].id,
                         ParticipantUpdate(expected_version=1, email="aarav@example.com"))
        with self.assertRaises(ConflictError):  # duplicate email
            await self._call("update_participant", meeting_id, items["Priya"].id,
                             ParticipantUpdate(expected_version=1, email="AARAV@example.com"))
        with self.assertRaises(ValidationError):
            await self._call("update_participant", meeting_id, items["Priya"].id,
                             ParticipantUpdate(expected_version=1))
        with self.assertRaises(ValueError):  # pydantic: invalid email shape
            ParticipantUpdate(expected_version=1, email="not an email")
        # nothing changed
        after = {i.display_name: i for i in await self._list(meeting_id)}
        self.assertEqual(after["Priya"].version, 1)

    async def test_concurrent_edits_with_the_same_version_let_exactly_one_win(self) -> None:
        from shared.exceptions.common import ConflictError
        from shared.schemas.participant import ParticipantUpdate

        meeting_id = await self._meeting(["Priya"])
        (priya,) = await self._list(meeting_id)

        async def edit(name):
            try:
                await self._call("update_participant", meeting_id, priya.id,
                                 ParticipantUpdate(expected_version=1, display_name=name))
                return "ok"
            except ConflictError:
                return "conflict"

        results = await asyncio.gather(*(edit(f"Priya {i}") for i in range(4)))
        self.assertEqual(sorted(results), ["conflict"] * 3 + ["ok"])
        (final,) = await self._list(meeting_id)
        self.assertEqual(final.version, 2)

    async def test_other_owner_and_other_meeting_ids_are_denied(self) -> None:
        from shared.exceptions.common import ForbiddenError, NotFoundError
        from shared.schemas.participant import ParticipantCreate, ParticipantUpdate

        mine = await self._meeting(["Priya"])
        theirs = await self._meeting(["Priya"], owner=self.other_owner)
        (mine_p,) = await self._list(mine)
        (their_p,) = await self._list(theirs, user=self.other_owner)
        with self.assertRaises(ForbiddenError):
            await self._list(theirs)
        with self.assertRaises(ForbiddenError):
            await self._call("add_participant", theirs, ParticipantCreate(display_name="Eve"))
        # A participant id from another owner's meeting, addressed through my meeting.
        with self.assertRaises(NotFoundError):
            await self._call("update_participant", mine, their_p.id,
                             ParticipantUpdate(expected_version=1, display_name="Hijack"))
        with self.assertRaises(NotFoundError):
            await self._call("impact", mine, their_p.id)
        with self.assertRaises(NotFoundError):
            await self._call("remove_participant", mine, their_p.id, confirm_unassign=True, expected_version=1)
        with self.assertRaises(NotFoundError):
            await self._call("update_participant", mine, "not-a-uuid",
                             ParticipantUpdate(expected_version=1, display_name="X"))
        self.assertEqual((await self._list(theirs, user=self.other_owner))[0].display_name, "Priya")
        self.assertEqual(mine_p.display_name, "Priya")

    async def test_removal_shows_impact_and_unassigns_only_with_confirmation(self) -> None:
        from shared.exceptions.common import ConflictError

        meeting_id = await self._meeting(["Priya", "Aarav"])
        items = {i.display_name: i for i in await self._list(meeting_id)}
        task_id = await self._task(meeting_id, items["Priya"].id)
        impact = await self._call("impact", meeting_id, items["Priya"].id)
        self.assertEqual(impact.assigned_tasks, 1)
        with self.assertRaises(ConflictError):
            await self._call("remove_participant", meeting_id, items["Priya"].id, confirm_unassign=False, expected_version=1)
        self.assertEqual((await self._task_assignee(task_id))[0], uuid.UUID(items["Priya"].id))

        removal = await self._call("remove_participant", meeting_id, items["Priya"].id, confirm_unassign=True, expected_version=1)
        self.assertEqual(removal.unassigned_tasks, 1)
        assignee, suggested = await self._task_assignee(task_id)
        self.assertIsNone(assignee)
        self.assertIsNone(suggested)  # the confirmed removal is authoritative; the suggestion lives on in owner_edits
        self.assertEqual([i.display_name for i in await self._list(meeting_id)], ["Aarav"])
        self.assertEqual(await self._meeting_names(meeting_id), ["Aarav"])
        # An unreferenced participant needs no acknowledgement.
        (aarav,) = await self._list(meeting_id)
        done = await self._call("remove_participant", meeting_id, aarav.id, confirm_unassign=False, expected_version=1)
        self.assertEqual(done.unassigned_tasks, 0)

    async def test_merge_moves_task_references_keeps_provenance_and_guards_emails(self) -> None:
        from shared.exceptions.common import ConflictError
        from shared.schemas.participant import ParticipantMerge, ParticipantUpdate

        meeting_id = await self._meeting(["Priya", "Priya M", "Rohan"])
        items = {i.display_name: i for i in await self._list(meeting_id)}
        task_id = await self._task(meeting_id, items["Priya M"].id)
        await self._call("update_participant", meeting_id, items["Priya M"].id,
                         ParticipantUpdate(expected_version=1, email="priya@example.com", confirmed=True))
        await self._call("update_participant", meeting_id, items["Rohan"].id,
                         ParticipantUpdate(expected_version=1, email="rohan@example.com"))

        with self.assertRaises(ConflictError):  # different emails never merge silently
            await self._call("merge_participants", meeting_id, items["Priya M"].id,
                             ParticipantMerge(into_participant_id=items["Rohan"].id,
                                              expected_version=2, target_expected_version=2))
        with self.assertRaises(ConflictError):  # stale target version
            await self._call("merge_participants", meeting_id, items["Priya M"].id,
                             ParticipantMerge(into_participant_id=items["Priya"].id,
                                              expected_version=2, target_expected_version=7))

        merged = await self._call("merge_participants", meeting_id, items["Priya M"].id,
                                  ParticipantMerge(into_participant_id=items["Priya"].id,
                                                   expected_version=2, target_expected_version=1))
        self.assertEqual(merged.reassigned_tasks, 1)
        self.assertEqual(merged.participant.display_name, "Priya")
        self.assertEqual(merged.participant.aliases, ["Priya M"])
        self.assertEqual(merged.participant.email, "priya@example.com")
        self.assertEqual(merged.participant.identity_state, "unconfirmed")  # needs fresh confirmation
        self.assertEqual((await self._task_assignee(task_id))[0], uuid.UUID(items["Priya"].id))
        self.assertEqual(sorted(i.display_name for i in await self._list(meeting_id)), ["Priya", "Rohan"])
        self.assertEqual(sorted(await self._meeting_names(meeting_id)), ["Priya", "Rohan"])

    async def test_meeting_update_cannot_bypass_participant_management(self) -> None:
        from shared.exceptions.common import ValidationError
        from shared.schemas.meeting import MeetingUpdate

        meeting_id = await self._meeting(["Priya", "Aarav"])
        async with self.session_factory() as session:
            meetings, _ = self._services(session)
            same = await meetings.update_meeting(
                meeting_id, MeetingUpdate(participants=["aarav", "PRIYA"]), self.owner
            )
            self.assertEqual(sorted(same.participants), ["Aarav", "Priya"])
        async with self.session_factory() as session:
            meetings, _ = self._services(session)
            with self.assertRaises(ValidationError):
                await meetings.update_meeting(
                    meeting_id, MeetingUpdate(participants=["Eve"]), self.owner
                )
        self.assertEqual(
            sorted(i.display_name for i in await self._list(meeting_id)), ["Aarav", "Priya"]
        )

    async def test_database_refuses_a_task_assigned_to_another_meetings_participant(self) -> None:
        from sqlalchemy.exc import IntegrityError

        first = await self._meeting(["Priya"])
        second = await self._meeting(["Priya"])
        (foreign,) = await self._list(second)
        with self.assertRaises(IntegrityError):
            await self._task(first, foreign.id)


if __name__ == "__main__":
    unittest.main()
