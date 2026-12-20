"""Celery entrypoint for purpose-signed transcript indexing jobs."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Protocol

from pydantic import ValidationError

from shared.schemas.outbox_publication import AuthorizedTranscriptIndexingJobMessage
from shared.security.transcript_indexing_authorization import (
    TranscriptIndexingAuthorizationError,
    verify_transcript_indexing_authorization,
)
from worker_queue.celery_app import celery_app

logger = logging.getLogger("worker.transcript_indexing")


class TranscriptIndexingRuntime(Protocol):
    verification_key: str
    async def execute(self, envelope, owner_id, authorization: str) -> dict[str, str]: ...


class TranscriptIndexingRuntimeUnavailable(RuntimeError):
    """Transient runtime/persistence boundary failure; safe for Celery retry."""


class TranscriptIndexingConfigurationError(RuntimeError):
    """Missing or invalid worker configuration; operator action is required."""


_runtime: TranscriptIndexingRuntime | None = None


def configure_transcript_indexing_runtime(runtime: TranscriptIndexingRuntime | None) -> None:
    global _runtime
    _runtime = runtime


def is_transcript_indexing_runtime_configured() -> bool:
    return _runtime is not None


def _parse_message(payload: object) -> AuthorizedTranscriptIndexingJobMessage:
    try:
        return AuthorizedTranscriptIndexingJobMessage.model_validate_json(
            json.dumps(payload, allow_nan=False, separators=(",", ":"))
        )
    except (TypeError, ValueError, ValidationError):
        raise ValueError("The transcript indexing queue message is invalid.") from None


def execute_transcript_index_job(payload: object) -> dict[str, str]:
    message = _parse_message(payload)
    runtime = _runtime
    if runtime is None:
        try:
            from app.config.settings import get_settings
            from jobs.transcript_indexing_runtime import TranscriptIndexingWorkerRuntime

            runtime = TranscriptIndexingWorkerRuntime(get_settings())
        except Exception:
            raise TranscriptIndexingConfigurationError(
                "Transcript indexing worker configuration is invalid."
            ) from None
    try:
        owner_id = verify_transcript_indexing_authorization(
            message.authorization,
            message.envelope,
            public_key=runtime.verification_key,
        )
    except (TranscriptIndexingAuthorizationError, ValueError):
        logger.warning(
            "transcript_indexing_authorization_rejected",
            extra={
                "event": "transcript_indexing_authorization_rejected",
                "job_id": str(message.envelope.job_id),
                "event_id": str(message.envelope.event_id),
            },
        )
        raise ValueError("The transcript indexing authorization is invalid.") from None
    try:
        logger.info("index_execution_started job_id=%s", message.envelope.job_id)
        result = asyncio.run(runtime.execute(message.envelope, owner_id, message.authorization))
        logger.info("index_execution_finished job_id=%s outcome=%s", message.envelope.job_id, result.get("outcome"))
        return result
    except Exception:
        logger.error(
            "transcript_indexing_runtime_failed",
            extra={
                "event": "transcript_indexing_runtime_failed",
                "job_id": str(message.envelope.job_id),
                "event_id": str(message.envelope.event_id),
                "failure_category": "runtime_unavailable",
            },
        )
        raise TranscriptIndexingRuntimeUnavailable(
            "Transcript indexing runtime is unavailable."
        ) from None


@celery_app.task(
    name="mannerai.index_transcript_job",
    ignore_result=True,
    serializer="json",
    bind=True,
)
def index_transcript_job(task, payload: object) -> dict[str, str]:
    try:
        result = execute_transcript_index_job(payload)
    except TranscriptIndexingRuntimeUnavailable:
        # Durable job claims and leases remain authoritative; Celery provides
        # bounded-delay redelivery scheduling, not additional job attempts.
        raise task.retry(countdown=2, max_retries=None)
    if result.get("outcome") == "deferred":
        raise task.retry(
            countdown=float(result["retry_after_seconds"]),
            max_retries=None,
        )
    return result


__all__ = [
    "configure_transcript_indexing_runtime",
    "is_transcript_indexing_runtime_configured",
    "execute_transcript_index_job",
    "TranscriptIndexingRuntimeUnavailable",
    "TranscriptIndexingConfigurationError",
    "index_transcript_job",
]
