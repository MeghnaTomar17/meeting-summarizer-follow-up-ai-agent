"""Worker settings tests that do not require an asyncio event loop."""

from __future__ import annotations

import importlib
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
WORKER_ROOT = BACKEND_ROOT / "worker-service"
OTHER_SERVICE_ROOTS = (
    BACKEND_ROOT / "ai-service",
    BACKEND_ROOT / "gateway-service",
    BACKEND_ROOT / "meeting-service",
    BACKEND_ROOT / "search-service",
)


class WorkerSettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        for name in tuple(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
        roots = (str(WORKER_ROOT), *(str(path) for path in OTHER_SERVICE_ROOTS), str(BACKEND_ROOT))
        for root in roots:
            while root in sys.path:
                sys.path.remove(root)
        sys.path[:0] = [str(WORKER_ROOT), str(BACKEND_ROOT)]
        self.settings_type = importlib.import_module("app.config.settings").WorkerSettings

    def tearDown(self) -> None:
        for name in tuple(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
        for root in (str(WORKER_ROOT), str(BACKEND_ROOT)):
            while root in sys.path:
                sys.path.remove(root)

    def test_reliability_settings_default_to_true(self) -> None:
        settings = self.settings_type(_env_file=None)
        self.assertIs(settings.celery_task_acks_late, True)
        self.assertIs(settings.celery_task_reject_on_worker_lost, True)

    def test_environment_accepts_true_and_rejects_false(self) -> None:
        with patch.dict(
            os.environ,
            {
                "CELERY_TASK_ACKS_LATE": "True",
                "CELERY_TASK_REJECT_ON_WORKER_LOST": "true",
            },
        ):
            settings = self.settings_type(_env_file=None)
        self.assertIs(settings.celery_task_acks_late, True)
        self.assertIs(settings.celery_task_reject_on_worker_lost, True)

        for variable in ("CELERY_TASK_ACKS_LATE", "CELERY_TASK_REJECT_ON_WORKER_LOST"):
            with self.subTest(variable=variable), patch.dict(
                os.environ,
                {
                    "CELERY_TASK_ACKS_LATE": "true",
                    "CELERY_TASK_REJECT_ON_WORKER_LOST": "true",
                    variable: "false",
                },
            ):
                with self.assertRaises(ValueError):
                    self.settings_type(_env_file=None)


if __name__ == "__main__":
    unittest.main()
