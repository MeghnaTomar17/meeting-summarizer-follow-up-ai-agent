"""Meeting timezone schema and migration contract tests."""

from __future__ import annotations

import importlib.util
import io
import unittest
from datetime import datetime, timezone
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from pydantic import ValidationError

BACKEND_ROOT = Path(__file__).resolve().parents[1]


class MeetingTimezoneSchemaAndMigrationTests(unittest.TestCase):
    def test_meeting_timezone_column_is_nullable_and_has_no_inferred_default(self) -> None:
        from shared.database.models.meeting import Meeting

        column = Meeting.__table__.c.timezone_name
        self.assertTrue(column.nullable)
        self.assertEqual(column.type.length, 128)
        self.assertIsNone(column.server_default)

    def test_api_contracts_accept_null_and_reject_unknown_timezone(self) -> None:
        from shared.schemas.meeting import MeetingCreateRequest, MeetingUpdate

        create = MeetingCreateRequest(
            organization_id="00000000-0000-0000-0000-000000000001",
            title="Legacy meeting",
        )
        self.assertIsNone(create.timezone_name)
        self.assertIsNone(MeetingUpdate(timezone_name=None).timezone_name)
        with self.assertRaises(ValidationError):
            MeetingCreateRequest(
                organization_id="00000000-0000-0000-0000-000000000001",
                title="Invalid timezone",
                timezone_name="Mars/Olympus_Mons",
            )
        with self.assertRaises(ValidationError):
            MeetingUpdate(timezone_name="Mars/Olympus_Mons")

    def test_transcript_processing_dto_preserves_nullable_trusted_timezone(self) -> None:
        from shared.schemas.transcript import TranscriptInDB

        now = datetime(2026, 10, 2, tzinfo=timezone.utc)
        base = dict(
            id="00000000-0000-0000-0000-000000000002",
            meeting_id="00000000-0000-0000-0000-000000000001",
            segments=[{"index": 0, "text": "Plan."}],
            created_at=now,
            updated_at=now,
        )
        self.assertIsNone(TranscriptInDB(**base).timezone_name)
        self.assertEqual(
            TranscriptInDB(**base, timezone_name="Asia/Kolkata").timezone_name,
            "Asia/Kolkata",
        )
        with self.assertRaises(ValidationError):
            TranscriptInDB(**base, timezone_name="Mars/Olympus_Mons")

    def test_migration_adds_nullable_column_and_downgrades_cleanly(self) -> None:
        path = BACKEND_ROOT / "migrations" / "versions" / "0011_meeting_timezone.py"
        spec = importlib.util.spec_from_file_location("meeting_timezone_migration", path)
        self.assertIsNotNone(spec)
        migration = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(migration)
        self.assertEqual(migration.revision, "0011_meeting_timezone")
        self.assertEqual(migration.down_revision, "0010_outbox_ambiguous_recovery")

        output = io.StringIO()
        context = MigrationContext.configure(
            dialect_name="postgresql",
            opts={"as_sql": True, "output_buffer": output},
        )
        with Operations.context(context):
            migration.upgrade()
        with Operations.context(context):
            migration.downgrade()
        ddl = output.getvalue()
        self.assertIn("ALTER TABLE meetings ADD COLUMN timezone_name VARCHAR(128)", ddl)
        self.assertIn("ALTER TABLE meetings DROP COLUMN timezone_name", ddl)
        self.assertNotIn("DEFAULT", ddl.upper())


if __name__ == "__main__":
    unittest.main()
