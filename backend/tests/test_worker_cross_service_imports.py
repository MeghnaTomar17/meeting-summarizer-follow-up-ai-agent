"""Regression tests: the Celery worker must load Meeting Service repositories.

Every backend service owns a top-level ``app`` package. Inside a real worker
process ``app`` is the Worker Service package, so a plain
``from app.repositories... import`` of a Meeting Service module fails. These
tests run in a subprocess laid out exactly like ``celery -A worker_queue...``
started from ``backend/worker-service``.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
WORKER_ROOT = BACKEND_ROOT / "worker-service"


def _run_in_worker_layout(source: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(WORKER_ROOT), str(BACKEND_ROOT)])
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(source)],
        cwd=WORKER_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


class WorkerCrossServiceImportTests(unittest.TestCase):
    def test_meeting_repositories_load_and_worker_app_is_restored(self) -> None:
        result = _run_in_worker_layout(
            """
            import app.config.settings as worker_settings
            from jobs.runtime import load_service_attributes

            loaded = load_service_attributes(
                "meeting-service",
                {
                    "app.repositories.transcript_index_job_repository": (
                        "TranscriptIndexJobRepository",
                    ),
                    "app.repositories.transcript_index_cleanup_job_repository": (
                        "TranscriptIndexCleanupJobRepository",
                    ),
                },
            )
            assert loaded["TranscriptIndexJobRepository"].__name__ == "TranscriptIndexJobRepository"
            assert loaded["TranscriptIndexCleanupJobRepository"].__name__ == "TranscriptIndexCleanupJobRepository"
            import sys
            assert sys.modules["app.config.settings"] is worker_settings
            assert hasattr(worker_settings, "WorkerSettings")
            print("ok")
            """
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ok", result.stdout)

    def test_plain_app_import_of_meeting_repository_fails_in_worker_layout(self) -> None:
        # Documents why the isolated loader is required.
        result = _run_in_worker_layout(
            "from app.repositories.transcript_index_job_repository import TranscriptIndexJobRepository"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ModuleNotFoundError", result.stderr)


if __name__ == "__main__":
    unittest.main()
