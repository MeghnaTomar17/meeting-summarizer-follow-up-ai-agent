"""Long-running Meeting Service-owned outbox dispatcher process.

Run with ``python -m app.outbox_dispatcher`` in the Meeting Service runtime.
The API and Worker Service do not start or own this dispatcher.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import sys
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable

from app.config.settings import MeetingSettings, get_settings
from app.database import shutdown_database, startup_database
from app.services.job_outbox_dispatcher import OutboxPollingDispatcher
from app.services.job_outbox_runtime import (
    OneShotOutboxResult,
    create_one_shot_outbox_runtime,
)
from shared.middleware.request_logging import resolve_request_id

logger = logging.getLogger("meeting.outbox_dispatcher")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


async def _dispatch_one(settings: MeetingSettings) -> OneShotOutboxResult:
    runtime = create_one_shot_outbox_runtime(
        settings=settings,
        request_id=resolve_request_id(None),
    )
    locked_until = _utc_now() + timedelta(
        seconds=settings.processing_job_lease_seconds
    )
    return await runtime.run_once(locked_until=locked_until)


def _install_shutdown_handlers(
    loop: asyncio.AbstractEventLoop, stop_event: asyncio.Event
) -> Callable[[], None]:
    installed: list[tuple[signal.Signals, bool, object | None]] = []
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
            installed.append((sig, True, None))
        except (NotImplementedError, OSError, RuntimeError, ValueError):
            # Windows event loops do not expose add_signal_handler. The
            # dispatcher is deployed in the Linux container; this fallback
            # still supports console shutdown in local Windows execution.
            previous = signal.getsignal(sig)
            def request_stop(_signum, _frame):
                loop.call_soon_threadsafe(stop_event.set)

            try:
                signal.signal(sig, request_stop)
                installed.append((sig, False, previous))
            except (OSError, ValueError):
                continue

    def remove_handlers() -> None:
        for sig, loop_handler, previous in installed:
            if loop_handler:
                try:
                    loop.remove_signal_handler(sig)
                except (NotImplementedError, RuntimeError, ValueError):
                    pass
            else:
                try:
                    signal.signal(sig, previous)
                except (OSError, ValueError):
                    pass

    return remove_handlers


async def run_outbox_dispatcher(
    *,
    settings: MeetingSettings | None = None,
    stop_event: asyncio.Event | None = None,
    dispatch_once: Callable[[], Awaitable[OneShotOutboxResult]] | None = None,
) -> None:
    """Initialize DB resources, run polling, then always dispose the engine."""
    settings = settings or get_settings()
    install_signal_handlers = stop_event is None
    primary_error: BaseException | None = None
    remove_handlers: Callable[[], None] = lambda: None
    try:
        await startup_database(settings)
        loop = asyncio.get_running_loop()
        stop_event = stop_event or asyncio.Event()
        if install_signal_handlers:
            remove_handlers = _install_shutdown_handlers(loop, stop_event)
        ready = False

        async def callback() -> OneShotOutboxResult:
            nonlocal ready
            result = await (dispatch_once() if dispatch_once else _dispatch_one(settings))
            if not ready:
                logger.info("outbox_dispatcher_ready")
                ready = True
            return result
        dispatcher = OutboxPollingDispatcher(
            dispatch_once=callback,
            poll_interval_seconds=settings.outbox_dispatch_poll_interval_seconds,
            batch_size=settings.outbox_dispatch_batch_size,
        )
        await dispatcher.run(stop_event=stop_event)
    except BaseException as error:
        primary_error = error
        raise
    finally:
        remove_handlers()
        try:
            await shutdown_database()
        except BaseException as cleanup_error:
            if primary_error is None:
                raise
            primary_error.add_note(
                "Meeting Service database shutdown also failed "
                f"({type(cleanup_error).__name__})."
            )
            logger.error(
                "outbox_dispatch_database_shutdown_failed",
                extra={"error_type": type(cleanup_error).__name__},
            )


def main() -> int:
    """Start the Meeting Service-owned polling process."""
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(run_outbox_dispatcher())
    except Exception as error:
        logger.error(
            "outbox_dispatcher_stopped_with_error",
            extra={"error_type": type(error).__name__},
        )
        print(
            f"Outbox dispatcher stopped ({type(error).__name__}); see service logs.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
