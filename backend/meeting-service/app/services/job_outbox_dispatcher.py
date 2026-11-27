"""Bounded periodic polling around the existing one-shot outbox runtime."""

from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass
from typing import Awaitable, Callable

from app.services.job_outbox_runtime import OneShotOutboxResult, OneShotOutboxStatus

logger = logging.getLogger("meeting.outbox_dispatcher")

MIN_BATCH_SIZE = 1
MAX_BATCH_SIZE = 100
MAX_POLL_INTERVAL_SECONDS = 300.0


@dataclass(frozen=True)
class OutboxPollSummary:
    attempted: int = 0
    published: int = 0
    stopped_events: int = 0
    failures: int = 0
    no_work: bool = False


class OutboxPollingDispatcher:
    """Poll through the existing one-event runtime with bounded work per cycle.

    This class owns scheduling only. Claiming, eligibility, leases, retries,
    publication, and acknowledgment remain in the established runtime/repo.
    """

    def __init__(
        self,
        *,
        dispatch_once: Callable[[], Awaitable[OneShotOutboxResult]],
        poll_interval_seconds: float,
        batch_size: int,
    ) -> None:
        if (
            isinstance(poll_interval_seconds, bool)
            or not isinstance(poll_interval_seconds, (int, float))
            or not math.isfinite(poll_interval_seconds)
            or not 0 < poll_interval_seconds <= MAX_POLL_INTERVAL_SECONDS
        ):
            raise ValueError("Outbox polling interval is invalid.")
        if (
            type(batch_size) is not int
            or not MIN_BATCH_SIZE <= batch_size <= MAX_BATCH_SIZE
        ):
            raise ValueError("Outbox polling batch size is invalid.")
        self._dispatch_once = dispatch_once
        self._poll_interval_seconds = float(poll_interval_seconds)
        self._batch_size = batch_size

    async def poll_once(
        self, *, stop_event: asyncio.Event | None = None
    ) -> OutboxPollSummary:
        """Run at most the configured number of one-shot claims."""
        attempted = published = stopped_events = failures = 0
        no_work = False
        for _ in range(self._batch_size):
            if stop_event is not None and stop_event.is_set():
                break
            attempted += 1
            try:
                result = await self._dispatch_once()
            except Exception as error:
                # Do not log exception text: provider/database details may
                # contain credentials or URLs. The relay records safe policy
                # metadata before this boundary returns publication failures.
                failures += 1
                logger.error(
                    "outbox_dispatch_iteration_failed",
                    extra={"error_type": type(error).__name__},
                )
                # Yield until the next interval instead of hammering a failed
                # database or broker for the remainder of this batch.
                break

            if result.status == OneShotOutboxStatus.NO_WORK:
                no_work = True
                break
            if result.status == OneShotOutboxStatus.PUBLISHED:
                published += 1
            else:
                # Exhaustion transitions are bounded work and should not
                # prevent other eligible events in this poll from proceeding.
                stopped_events += 1

        summary = OutboxPollSummary(
            attempted=attempted,
            published=published,
            stopped_events=stopped_events,
            failures=failures,
            no_work=no_work,
        )
        log = logger.debug if summary.no_work and summary.published == 0 else logger.info
        log(
            "outbox_dispatch_poll_completed",
            extra={
                "attempted": summary.attempted,
                "published": summary.published,
                "stopped_events": summary.stopped_events,
                "failures": summary.failures,
                "no_work": summary.no_work,
            },
        )
        return summary

    async def run(self, *, stop_event: asyncio.Event) -> None:
        """Poll immediately, then wait interruptibly between bounded cycles."""
        while not stop_event.is_set():
            await self.poll_once(stop_event=stop_event)
            if stop_event.is_set():
                break
            try:
                await asyncio.wait_for(
                    stop_event.wait(), timeout=self._poll_interval_seconds
                )
            except TimeoutError:
                continue


__all__ = ["OutboxPollSummary", "OutboxPollingDispatcher"]
