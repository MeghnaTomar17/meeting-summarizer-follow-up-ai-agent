"""Meeting Service periodic outbox dispatch loop tests."""

from __future__ import annotations

import asyncio
import importlib
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

BACKEND = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND / "meeting-service"
WORKER_ROOT = BACKEND / "worker-service"


def _load_meeting_service() -> None:
    for name in list(sys.modules):
        if name == "app" or name.startswith("app.") or name == "worker_queue" or name.startswith("worker_queue."):
            del sys.modules[name]
    for root in (str(MEETING_ROOT), str(WORKER_ROOT), str(BACKEND)):
        while root in sys.path:
            sys.path.remove(root)
    sys.path[:0] = [str(MEETING_ROOT), str(BACKEND)]


def _drive(coroutine):
    return asyncio.run(coroutine)


class MeetingOutboxDispatcherTests(unittest.TestCase):
    def setUp(self) -> None:
        _load_meeting_service()
        self.dispatch_module = importlib.import_module(
            "app.services.job_outbox_dispatcher"
        )
        runtime = importlib.import_module("app.services.job_outbox_runtime")
        self.status = runtime.OneShotOutboxStatus
        self.result = runtime.OneShotOutboxResult
        self.dispatcher_type = self.dispatch_module.OutboxPollingDispatcher

    def _dispatcher(self, run_once, *, interval=5, batch_size=3):
        return self.dispatcher_type(
            dispatch_once=run_once,
            poll_interval_seconds=interval,
            batch_size=batch_size,
        )

    def test_local_capacity_defers_for_visible_or_reserved_deliveries(self):
        from unittest.mock import MagicMock
        module = importlib.import_module("app.outbox_dispatcher")
        broker = MagicMock()
        pipe = MagicMock()
        broker.pipeline.return_value.__aenter__.return_value = pipe
        for index in range(7):
            counts = [int(i == index) for i in range(6)]
            pipe.execute = AsyncMock(return_value=counts)
            self.assertEqual(_drive(module._local_delivery_in_flight(broker)), any(counts))
        self.assertEqual(pipe.llen.call_count, 28)
        pipe.hlen.assert_called_with("unacked")

    def test_pending_event_is_discovered_through_existing_one_shot_runtime(self):
        calls = []

        async def dispatch_once():
            calls.append("claimed")
            if len(calls) == 1:
                return self.result(self.status.PUBLISHED)
            return self.result(self.status.NO_WORK)

        summary = _drive(self._dispatcher(dispatch_once).poll_once())

        self.assertEqual(calls, ["claimed", "claimed"])
        self.assertEqual(summary.published, 1)
        self.assertTrue(summary.no_work)

    def test_ineligible_event_is_not_published_and_empty_poll_is_normal(self):
        calls = []

        async def dispatch_once():
            calls.append("one-shot")
            return self.result(self.status.NO_WORK)

        summary = _drive(self._dispatcher(dispatch_once).poll_once())

        self.assertEqual(calls, ["one-shot"])
        self.assertEqual(summary.published, 0)
        self.assertTrue(summary.no_work)

    def test_poll_processes_no_more_than_configured_batch_size(self):
        calls = []

        async def dispatch_once():
            calls.append(None)
            return self.result(self.status.PUBLISHED)

        summary = _drive(
            self._dispatcher(dispatch_once, batch_size=2).poll_once()
        )

        self.assertEqual(len(calls), 2)
        self.assertEqual(summary.published, 2)
        self.assertFalse(summary.no_work)

    def test_next_poll_runs_after_transient_runtime_failure(self):
        calls = []

        async def dispatch_once():
            calls.append(None)
            if len(calls) == 1:
                raise RuntimeError("sanitized fake broker failure")
            if len(calls) == 2:
                return self.result(self.status.PUBLISHED)
            return self.result(self.status.NO_WORK)

        dispatcher = self._dispatcher(dispatch_once)
        first = _drive(dispatcher.poll_once())
        second = _drive(dispatcher.poll_once())

        self.assertEqual(first.failures, 1)
        self.assertEqual(first.attempted, 1)
        self.assertEqual(first.published, 0)
        self.assertEqual(second.published, 1)
        self.assertTrue(second.no_work)

    def test_repeated_polling_stops_gracefully_when_requested(self):
        calls = []
        stop_event = asyncio.Event()

        async def dispatch_once():
            calls.append(None)
            if len(calls) == 4:
                stop_event.set()
            if len(calls) in {1, 3}:
                return self.result(self.status.PUBLISHED)
            return self.result(self.status.NO_WORK)

        dispatcher = self._dispatcher(dispatch_once, interval=0.001)
        _drive(dispatcher.run(stop_event=stop_event))

        self.assertEqual(len(calls), 4)
        self.assertTrue(stop_event.is_set())

    def test_two_dispatchers_use_the_shared_one_shot_claim_boundary(self):
        calls = []
        available = [True]
        lock = asyncio.Lock()

        async def shared_claim():
            async with lock:
                calls.append(None)
                if available:
                    available.pop()
                    return self.result(self.status.PUBLISHED)
                return self.result(self.status.NO_WORK)

        first = self._dispatcher(shared_claim, batch_size=1)
        second = self._dispatcher(shared_claim, batch_size=1)
        async def run_both():
            return await asyncio.gather(first.poll_once(), second.poll_once())

        summaries = _drive(run_both())

        self.assertEqual(sum(summary.published for summary in summaries), 1)
        self.assertEqual(sum(summary.no_work for summary in summaries), 1)
        self.assertEqual(len(calls), 2)

    def test_command_lifecycle_closes_database_after_graceful_stop(self):
        module = importlib.import_module("app.outbox_dispatcher")
        settings = type(
            "Settings",
            (),
            {"outbox_dispatch_poll_interval_seconds": 5, "outbox_dispatch_batch_size": 10},
        )()
        stop_event = asyncio.Event()
        startup = AsyncMock()
        shutdown = AsyncMock()
        calls = []

        async def dispatch_once():
            calls.append(None)
            stop_event.set()
            return self.result(self.status.NO_WORK)

        async def run():
            with patch.object(module, "startup_database", startup), patch.object(
                module, "shutdown_database", shutdown
            ):
                await module.run_outbox_dispatcher(
                    settings=settings,
                    stop_event=stop_event,
                    dispatch_once=dispatch_once,
                )

        _drive(run())
        startup.assert_awaited_once_with(settings)
        shutdown.assert_awaited_once()
        self.assertEqual(len(calls), 1)

    def test_periodic_reconciliation_continues_after_empty_pass(self):
        from datetime import datetime, timedelta, timezone
        from types import SimpleNamespace
        module = importlib.import_module("app.outbox_dispatcher")
        now = datetime.now(timezone.utc)
        stop = asyncio.Event()
        calls = []

        async def reconcile(**kwargs):
            calls.append(kwargs)
            if len(calls) == 2:
                stop.set()
            return SimpleNamespace(examined=0)

        settings = SimpleNamespace(
            transcript_work_reconciliation_enabled=True,
            transcript_work_reconciliation_grace_seconds=1800,
            transcript_work_reconciliation_interval_seconds=0.001,
            outbox_dispatch_poll_interval_seconds=1, outbox_dispatch_batch_size=10,
        )
        with patch.object(module, "startup_database", AsyncMock()), patch.object(
            module, "shutdown_database", AsyncMock()
        ), patch.object(module, "get_session_factory", return_value=object()), patch.object(
            module, "TranscriptWorkReconciliationService", return_value=SimpleNamespace(run_once=reconcile)
        ), patch.object(module, "_utc_now", return_value=now):
            _drive(module.run_outbox_dispatcher(
                settings=settings, stop_event=stop,
                dispatch_once=AsyncMock(return_value=self.result(self.status.NO_WORK))))
        self.assertEqual(calls, [dict(batch_size=10, published_before=now - timedelta(seconds=1800))] * 2)

    def test_dispatcher_settings_are_bounded(self):
        from app.config.settings import MeetingSettings

        defaults = MeetingSettings(_env_file=None)
        self.assertEqual(defaults.outbox_dispatch_poll_interval_seconds, 5)
        self.assertEqual(defaults.outbox_dispatch_batch_size, 10)
        self.assertFalse(defaults.transcript_work_reconciliation_enabled)
        self.assertEqual(defaults.transcript_work_reconciliation_grace_seconds, 1800)
        for kwargs in (
            {"outbox_dispatch_poll_interval_seconds": 0},
            {"outbox_dispatch_poll_interval_seconds": 301},
            {"outbox_dispatch_batch_size": 0},
            {"outbox_dispatch_batch_size": 101},
            {"transcript_work_reconciliation_interval_seconds": 301},
            {"transcript_work_reconciliation_grace_seconds": 899},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                MeetingSettings(_env_file=None, **kwargs)


if __name__ == "__main__":
    unittest.main()
