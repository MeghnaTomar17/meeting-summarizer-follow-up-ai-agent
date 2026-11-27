"""Celery entry point for AI-signed transcript-vector cleanup jobs."""

from __future__ import annotations

import asyncio
import json
import logging

from pydantic import ValidationError

from shared.schemas.outbox_publication import AuthorizedTranscriptIndexCleanupJobMessage
from shared.security.transcript_index_cleanup_authorization import (
    TranscriptIndexCleanupAuthorizationError,
    verify_transcript_index_cleanup_authorization,
)
from worker_queue.celery_app import celery_app

logger = logging.getLogger("worker.transcript_cleanup")


class TranscriptCleanupRuntimeUnavailable(RuntimeError):
    """Transient database or Search boundary failure; safe for task redelivery."""


class TranscriptCleanupConfigurationError(RuntimeError):
    """Worker cleanup configuration is missing or invalid."""


_runtime = None


def configure_transcript_cleanup_runtime(runtime) -> None:
    global _runtime
    _runtime = runtime


def is_transcript_cleanup_runtime_configured() -> bool:
    return _runtime is not None


def _parse_message(payload: object) -> AuthorizedTranscriptIndexCleanupJobMessage:
    try:
        return AuthorizedTranscriptIndexCleanupJobMessage.model_validate_json(
            json.dumps(payload, allow_nan=False, separators=(",", ":"))
        )
    except (TypeError, ValueError, ValidationError):
        raise ValueError("The transcript cleanup queue message is invalid.") from None


def execute_transcript_cleanup_job(payload: object) -> dict[str, str]:
    message = _parse_message(payload)
    runtime = _runtime
    if runtime is None:
        try:
            from app.config.settings import get_settings
            from jobs.transcript_cleanup_runtime import TranscriptCleanupWorkerRuntime

            runtime = TranscriptCleanupWorkerRuntime(get_settings())
        except Exception:
            raise TranscriptCleanupConfigurationError(
                "Transcript cleanup worker configuration is invalid."
            ) from None
    try:
        owner_id = verify_transcript_index_cleanup_authorization(
            message.authorization,
            message.envelope,
            public_key=runtime.verification_key,
        )
    except (TranscriptIndexCleanupAuthorizationError, ValueError):
        logger.warning(
            "transcript_cleanup_authorization_rejected",
            extra={
                "event": "transcript_cleanup_authorization_rejected",
                "job_id": str(message.envelope.job_id),
                "event_id": str(message.envelope.event_id),
            },
        )
        raise ValueError("The transcript cleanup authorization is invalid.") from None
    try:
        return asyncio.run(
            runtime.execute(message.envelope, owner_id, message.authorization)
        )
    except Exception:
        logger.error(
            "transcript_cleanup_runtime_failed",
            extra={
                "event": "transcript_cleanup_runtime_failed",
                "job_id": str(message.envelope.job_id),
                "event_id": str(message.envelope.event_id),
                "failure_category": "runtime_unavailable",
            },
        )
        raise TranscriptCleanupRuntimeUnavailable(
            "Transcript cleanup runtime is unavailable."
        ) from None


@celery_app.task(
    name="mannerai.cleanup_transcript_index_job",
    ignore_result=True,
    serializer="json",
    bind=True,
)
def cleanup_transcript_index_job(task, payload: object) -> dict[str, str]:
    try:
        result = execute_transcript_cleanup_job(payload)
    except TranscriptCleanupRuntimeUnavailable:
        raise task.retry(countdown=2, max_retries=None)
    if result.get("outcome") == "deferred":
        raise task.retry(
            countdown=float(result.get("retry_after_seconds", "2")),
            max_retries=None,
        )
    if result.get("outcome") == "stale_attempt":
        raise task.retry(countdown=2, max_retries=None)
    return result


__all__ = [
    "configure_transcript_cleanup_runtime",
    "is_transcript_cleanup_runtime_configured",
    "execute_transcript_cleanup_job",
    "TranscriptCleanupRuntimeUnavailable",
    "TranscriptCleanupConfigurationError",
    "cleanup_transcript_index_job",
]
