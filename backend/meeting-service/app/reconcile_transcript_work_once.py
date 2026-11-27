"""One-shot, bounded transcript indexing/cleanup reconciliation command.

Run from the Meeting Service runtime with:
    python -m app.reconcile_transcript_work_once --batch-size 10

Pass --published-before with an ISO-8601 UTC timestamp only when explicitly
recovering a published delivery that has never been claimed by a Worker.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time
from datetime import datetime

from app.config.settings import get_settings
from app.database import shutdown_database, startup_database
from app.services.transcript_work_reconciliation import (
    TranscriptWorkReconciliationService,
)
from shared.database.session import get_session_factory

logger = logging.getLogger("meeting.transcript_work_reconciliation")


def _parse_timestamp(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise argparse.ArgumentTypeError("Timestamp must be ISO-8601 with a timezone.") from None
    if result.tzinfo is None or result.utcoffset() is None:
        raise argparse.ArgumentTypeError("Timestamp must include a timezone.")
    return result


def _arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=None, help="Maximum jobs to reconcile (1-100).")
    parser.add_argument(
        "--published-before",
        type=_parse_timestamp,
        default=None,
        help="Explicit cutoff for never-claimed published deliveries, ISO-8601 with timezone.",
    )
    return parser.parse_args(argv)


async def run_reconciliation_once(
    *, batch_size: int, published_before: datetime | None = None
):
    settings = get_settings()
    if type(batch_size) is not int or not 1 <= batch_size <= 100:
        raise ValueError("Reconciliation batch size must be between 1 and 100.")
    primary_error: BaseException | None = None
    try:
        await startup_database(settings)
        session_factory = get_session_factory()
        if session_factory is None:
            raise RuntimeError("Meeting Service database session factory is unavailable.")
        return await TranscriptWorkReconciliationService(session_factory).run_once(
            batch_size=batch_size,
            published_before=published_before,
        )
    except BaseException as error:
        primary_error = error
        raise
    finally:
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
                "transcript_work_reconciliation_shutdown_failed",
                extra={"error_type": type(cleanup_error).__name__},
            )


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    settings = get_settings()
    batch_size = (
        settings.outbox_dispatch_batch_size
        if args.batch_size is None
        else args.batch_size
    )
    started = time.perf_counter()
    try:
        result = asyncio.run(
            run_reconciliation_once(
                batch_size=batch_size,
                published_before=args.published_before,
            )
        )
    except Exception as error:
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        logger.error(
            "transcript_work_reconciliation_failed",
            extra={
                "failure_category": "reconciliation_failed",
                "error_type": type(error).__name__,
                "duration_ms": duration_ms,
            },
        )
        print(
            f"Transcript work reconciliation failed ({type(error).__name__}); see service logs.",
            file=sys.stderr,
        )
        return 1
    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    logger.info(
        "transcript_work_reconciliation_completed",
        extra={
            "examined": result.examined,
            "indexing_requeued": result.indexing_requeued,
            "cleanup_requeued": result.cleanup_requeued,
            "outbox_events_repaired": result.outbox_events_repaired,
            "terminalized": result.terminalized,
            "duration_ms": duration_ms,
        },
    )
    print(
        "Transcript work reconciliation complete: "
        f"examined={result.examined} indexing_requeued={result.indexing_requeued} "
        f"cleanup_requeued={result.cleanup_requeued} "
        f"outbox_events_repaired={result.outbox_events_repaired} "
        f"terminalized={result.terminalized} duration_ms={duration_ms}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
