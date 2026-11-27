"""Static schema/migration checks; these do not apply migrations."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

from shared.database.models.job_outbox_event import JobOutboxEvent
from shared.database.models.transcript_index_cleanup_job import TranscriptIndexCleanupJobRecord

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "versions" / "0013_typed_transcript_index_outbox.py"


class TranscriptIndexOutboxMigrationTests(unittest.TestCase):
    def test_migration_follows_index_job_foundation_and_backfills_ai_rows(self):
        spec = importlib.util.spec_from_file_location("migration_0013", MIGRATION)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.revision, "0013_transcript_index_outbox")
        self.assertEqual(module.down_revision, "0012_transcript_index_jobs")
        source = MIGRATION.read_text(encoding="utf-8")
        self.assertIn(
            "UPDATE job_outbox_events SET processing_job_id = job_id",
            source,
        )
        self.assertIn("ck_job_outbox_events_typed_job", source)
        self.assertIn("fk_job_outbox_events_transcript_index_job_id", source)
        self.assertIn(
            "DELETE FROM job_outbox_events WHERE event_type = 'transcript.indexing.requested.v1'",
            source,
        )

    def test_model_has_exactly_one_typed_reference_constraint(self):
        table = JobOutboxEvent.__table__
        self.assertIn("processing_job_id", table.c)
        self.assertIn("transcript_index_job_id", table.c)
        check = next(
            constraint
            for constraint in table.constraints
            if constraint.name == "ck_job_outbox_events_typed_job"
        )
        sql = str(check.sqltext)
        self.assertIn("processing_job_id IS NOT NULL", sql)
        self.assertIn("transcript_index_job_id IS NOT NULL", sql)
        self.assertIn("transcript.indexing.requested.v1", sql)

    def test_meeting_deletion_tombstone_migration_is_nullable_and_append_only(self):
        path = ROOT / "migrations" / "versions" / "0014_meeting_soft_delete_tombstone.py"
        spec = importlib.util.spec_from_file_location("migration_0014", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        source = path.read_text(encoding="utf-8")
        self.assertEqual(module.revision, "0014_meeting_tombstone")
        self.assertEqual(module.down_revision, "0013_transcript_index_outbox")
        self.assertIn('sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)', source)
        self.assertIn('"ix_meetings_deleted_at_id"', source)
        self.assertIn('op.drop_column("meetings", "deleted_at")', source)

        from shared.database.models.meeting import Meeting

        self.assertIn("deleted_at", Meeting.__table__.c)
        self.assertTrue(Meeting.__table__.c.deleted_at.nullable)

    def test_cleanup_job_migration_extends_typed_outbox_without_applying_schema(self):
        path = ROOT / "migrations" / "versions" / "0015_transcript_index_cleanup_jobs.py"
        spec = importlib.util.spec_from_file_location("migration_0015", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        source = path.read_text(encoding="utf-8")
        self.assertEqual(module.revision, "0015_transcript_cleanup_jobs")
        self.assertEqual(module.down_revision, "0014_meeting_tombstone")
        self.assertIn('op.create_table(\n        "transcript_index_cleanup_jobs"', source)
        self.assertIn("fk_job_outbox_events_cleanup_job_id", source)
        self.assertIn("transcript.index.cleanup.requested.v1", source)
        self.assertIn("Downgrade removes cleanup intent", source)

        table = TranscriptIndexCleanupJobRecord.__table__
        self.assertEqual(
            next(iter(table.c.meeting_id.foreign_keys)).ondelete, "RESTRICT"
        )
        self.assertTrue(table.c.transcript_id.nullable)
        outbox_check = next(
            constraint for constraint in JobOutboxEvent.__table__.constraints
            if constraint.name == "ck_job_outbox_events_typed_job"
        )
        self.assertIn("cleanup_job_id IS NOT NULL", str(outbox_check.sqltext))

    def test_reconciliation_indexes_follow_cleanup_jobs_and_match_models(self):
        path = ROOT / "migrations" / "versions" / "0016_transcript_work_reconciliation_indexes.py"
        spec = importlib.util.spec_from_file_location("migration_0016", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        source = path.read_text(encoding="utf-8")
        self.assertEqual(module.revision, "0016_transcript_work_indexes")
        self.assertEqual(module.down_revision, "0015_transcript_cleanup_jobs")
        for name in (
            "ix_transcript_index_jobs_pending_due",
            "ix_transcript_index_jobs_expired_lease",
            "ix_transcript_index_cleanup_jobs_pending_due",
            "ix_transcript_index_cleanup_jobs_expired_lease",
        ):
            with self.subTest(index=name):
                self.assertIn(name, source)

        from shared.database.models.transcript_index_job import TranscriptIndexJobRecord

        model_indexes = {
            index.name
            for table in (TranscriptIndexJobRecord.__table__, TranscriptIndexCleanupJobRecord.__table__)
            for index in table.indexes
        }
        self.assertTrue(
            {
                "ix_transcript_index_jobs_pending_due",
                "ix_transcript_index_jobs_expired_lease",
                "ix_transcript_index_cleanup_jobs_pending_due",
                "ix_transcript_index_cleanup_jobs_expired_lease",
            }.issubset(model_indexes)
        )

    def test_every_migration_revision_fits_alembics_default_version_column(self):
        versions = ROOT / "migrations" / "versions"
        for migration_path in sorted(versions.glob("*.py")):
            with self.subTest(migration=migration_path.name):
                spec = importlib.util.spec_from_file_location(
                    f"migration_{migration_path.stem}", migration_path
                )
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                self.assertLessEqual(len(module.revision), 32)


if __name__ == "__main__":
    unittest.main()
