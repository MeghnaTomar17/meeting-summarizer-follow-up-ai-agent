"""Durable cleanup worker: claim, request scoped Search deletion, then complete."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID, uuid4

import httpx

from shared.jobs.outbox_policy import outbox_retry_delay
from shared.schemas.transcript_index_cleanup_job import (
    TranscriptIndexCleanupEnvelope,
    TranscriptIndexCleanupExecutionRequest,
    TranscriptIndexCleanupResult,
)


class TranscriptCleanupWorkerRuntime:
    """Use Meeting's persisted lease state; Worker never connects to Qdrant."""

    def __init__(
        self,
        settings: Any,
        *,
        repository_factory: Callable[[Any], Any] | None = None,
        client_factory: Callable[..., Any] = httpx.AsyncClient,
        engine_factory: Callable[..., Any] | None = None,
        session_factory_factory: Callable[[Any], Any] | None = None,
        clock: Callable[[], datetime] | None = None,
        lease_token_factory: Callable[[], UUID] = uuid4,
    ) -> None:
        self._settings = settings
        key = settings.background_job_verification_public_key
        self.verification_key = (
            key.get_secret_value().replace("\\n", "\n") if key is not None else ""
        )
        self._repository_factory = repository_factory
        self._client_factory = client_factory
        self._engine_factory = engine_factory
        self._session_factory_factory = session_factory_factory
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._lease_token_factory = lease_token_factory

    async def execute(
        self,
        envelope: TranscriptIndexCleanupEnvelope,
        owner_id: UUID,
        authorization: str,
    ) -> dict[str, str]:
        from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
        from sqlalchemy.pool import NullPool

        engine_factory = self._engine_factory
        if engine_factory is None:
            from sqlalchemy.ext.asyncio import create_async_engine

            engine_factory = create_async_engine
        engine = engine_factory(
            self._settings.database_url,
            pool_pre_ping=True,
            echo=self._settings.database_echo,
            poolclass=NullPool,
        )
        session_factory = (
            self._session_factory_factory(engine)
            if self._session_factory_factory is not None
            else async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        )
        repository_factory = self._repository_factory
        if repository_factory is None:
            from jobs.runtime import load_service_attributes

            repository_factory = load_service_attributes(
                "meeting-service",
                {
                    "app.repositories.transcript_index_cleanup_job_repository": (
                        "TranscriptIndexCleanupJobRepository",
                    )
                },
            )["TranscriptIndexCleanupJobRepository"]
        try:
            async with session_factory() as session:
                async with session.begin():
                    claim = await repository_factory(session).claim(
                        envelope=envelope,
                        owner_id=owner_id,
                        now=self._clock(),
                        lease_token=self._lease_token_factory(),
                    )
            if claim is None:
                return {"job_id": str(envelope.job_id), "status": "unchanged", "outcome": "no_work"}
            if hasattr(claim, "retry_after_seconds"):
                return {
                    "job_id": str(envelope.job_id),
                    "status": "pending",
                    "outcome": "deferred",
                    "retry_after_seconds": str(
                        max(1.0, math.ceil(claim.retry_after_seconds))
                    ),
                }

            request = TranscriptIndexCleanupExecutionRequest(envelope=envelope)
            try:
                async with self._client_factory(
                    base_url=self._settings.search_service_url,
                    timeout=60.0,
                ) as client:
                    response = await client.post(
                        "/search/internal/transcript-index-cleanup/jobs",
                        json=request.model_dump(mode="json"),
                        headers={"Authorization": f"Bearer {authorization}"},
                    )
                if response.status_code in {408, 429} or response.status_code >= 500:
                    return await self._record_failure(
                        session_factory,
                        repository_factory,
                        claim,
                        category="search_unavailable",
                        retryable=True,
                    )
                if not 200 <= response.status_code < 300:
                    return await self._record_failure(
                        session_factory,
                        repository_factory,
                        claim,
                        category="cleanup_invalid",
                        retryable=False,
                    )
                try:
                    result = TranscriptIndexCleanupResult.model_validate(response.json())
                except Exception:
                    # Search may have completed deletion before its receipt was
                    # truncated or malformed. Retrying the same exact scope is
                    # safe and preserves at-least-once delivery semantics.
                    return await self._record_failure(
                        session_factory,
                        repository_factory,
                        claim,
                        category="search_unavailable",
                        retryable=True,
                    )
                if (
                    result.event_id != envelope.event_id
                    or result.job_id != envelope.job_id
                    or result.meeting_id != envelope.meeting_id
                    or result.transcript_id != envelope.transcript_id
                    or result.reason != envelope.reason
                ):
                    return await self._record_failure(
                        session_factory,
                        repository_factory,
                        claim,
                        category="search_unavailable",
                        retryable=True,
                    )
            except httpx.HTTPError:
                return await self._record_failure(
                    session_factory,
                    repository_factory,
                    claim,
                    category="search_unavailable",
                    retryable=True,
                )
            except Exception:
                return await self._record_failure(
                    session_factory,
                    repository_factory,
                    claim,
                    category="cleanup_invalid",
                    retryable=False,
                )

            async with session_factory() as session:
                async with session.begin():
                    completed = await repository_factory(session).complete(
                        job_id=envelope.job_id,
                        lease_token=claim.lease_token,
                        completed_at=self._clock(),
                    )
            if not completed:
                return {
                    "job_id": str(envelope.job_id),
                    "status": "stale_attempt",
                    "outcome": "stale_attempt",
                }
            return {
                "job_id": str(envelope.job_id),
                "status": "completed",
                "outcome": "completed",
            }
        finally:
            await engine.dispose()

    async def _record_failure(
        self,
        session_factory,
        repository_factory,
        claim,
        *,
        category: str,
        retryable: bool,
    ) -> dict[str, str]:
        async with session_factory() as session:
            async with session.begin():
                updated = await repository_factory(session).fail(
                    job_id=claim.record.job_id,
                    lease_token=claim.lease_token,
                    failed_at=self._clock(),
                    category=category,
                    retryable=retryable,
                )
        retry = retryable and claim.record.attempt_count < claim.record.max_attempts
        return {
            "job_id": str(claim.record.job_id),
            "status": "pending" if updated and retry else "failed" if updated else "stale_attempt",
            "outcome": "deferred" if updated and retry else "failed" if updated else "stale_attempt",
            **(
                {
                    "retry_after_seconds": str(
                        outbox_retry_delay(
                            claim.record.attempt_count,
                            base_seconds=2,
                            maximum_seconds=60,
                        )
                    )
                }
                if updated and retry
                else {}
            ),
        }


__all__ = ["TranscriptCleanupWorkerRuntime"]
