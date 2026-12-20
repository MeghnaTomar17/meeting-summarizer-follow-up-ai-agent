"""Durable worker orchestration for authorized transcript indexing jobs."""

from __future__ import annotations

import httpx
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID
import math

from shared.jobs.outbox_policy import outbox_retry_delay
from shared.exceptions.common import ForbiddenError, NotFoundError
from shared.schemas.transcript_indexing import (
    TranscriptIndexingExecutionRequest,
    TranscriptIndexingResult,
)
from shared.schemas.transcript_indexing_job import TranscriptIndexingJobEnvelope
from shared.security.transcript_indexing_authorization import (
    verify_transcript_indexing_authorization,
)


class TranscriptIndexingWorkerRuntime:
    """Claim transaction, trusted source read, Search request, fenced completion."""

    def __init__(
        self,
        settings: Any,
        *,
        repository_factory: Callable[[Any], Any] | None = None,
        source_provider_factory: Callable[[Any], Any] | None = None,
        client_factory: Callable[..., Any] = httpx.AsyncClient,
        engine_factory: Callable[..., Any] | None = None,
        session_factory_factory: Callable[[Any], Any] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._settings = settings
        configured_key = settings.background_job_verification_public_key
        self.verification_key = (
            configured_key.get_secret_value().replace("\\n", "\n")
            if configured_key is not None
            else ""
        )
        self._repository_factory = repository_factory
        self._source_provider_factory = source_provider_factory
        self._client_factory = client_factory
        self._engine_factory = engine_factory
        self._session_factory_factory = session_factory_factory
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    async def execute(
        self,
        envelope: TranscriptIndexingJobEnvelope,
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
                    "app.repositories.transcript_index_job_repository": (
                        "TranscriptIndexJobRepository",
                    )
                },
            )["TranscriptIndexJobRepository"]
        try:
            async with session_factory() as session:
                async with session.begin():
                    claim = await repository_factory(session).claim(
                        envelope=envelope,
                        owner_id=owner_id,
                        now=self._clock(),
                    )
            if claim is None:
                return {"job_id": str(envelope.job_id), "status": "unchanged", "outcome": "no_work"}
            if hasattr(claim, "retry_after_seconds"):
                return {
                    "job_id": str(envelope.job_id),
                    "status": claim.status,
                    "outcome": "deferred",
                    "retry_after_seconds": str(max(1.0, math.ceil(claim.retry_after_seconds))),
                }

            try:
                source = await self._load_source(envelope, owner_id)
            except (ForbiddenError, NotFoundError):
                return await self._record_failure(
                    session_factory,
                    repository_factory,
                    claim,
                    category="indexing_invalid",
                    retryable=False,
                )
            except Exception:
                return await self._record_failure(
                    session_factory,
                    repository_factory,
                    claim,
                    category="source_unavailable",
                    retryable=True,
                )

            try:
                request = TranscriptIndexingExecutionRequest(
                    envelope=envelope,
                    source=source,
                )
            except Exception:
                return await self._record_failure(
                    session_factory, repository_factory, claim,
                    category="indexing_invalid", retryable=False,
                )
            try:
                async with self._client_factory(
                    base_url=self._settings.search_service_url,
                    timeout=getattr(self._settings, "index_request_timeout_seconds", 60.0),
                ) as client:
                    response = await client.post(
                        "/search/internal/transcript-indexing/jobs",
                        json=request.model_dump(mode="json"),
                        headers={"Authorization": f"Bearer {authorization}"},
                    )
                if response.status_code in {408, 429} or response.status_code >= 500:
                    # A transcript that cannot be embedded inside its signed authorization window
                    # is a different problem from an outage; label it, but retry exactly as before.
                    return await self._record_failure(
                        session_factory, repository_factory, claim,
                        category=(
                            "authorization_window_exceeded"
                            if self._is_window_error(response) else "search_unavailable"
                        ),
                        retryable=True,
                    )
                if not 200 <= response.status_code < 300:
                    return await self._record_failure(
                        session_factory, repository_factory, claim,
                        category="indexing_invalid", retryable=False,
                    )
                result = TranscriptIndexingResult.model_validate(response.json())
                if (
                    result.meeting_id != envelope.meeting_id
                    or result.transcript_id != envelope.transcript_id
                ):
                    return await self._record_failure(
                        session_factory, repository_factory, claim,
                        category="indexing_invalid", retryable=False,
                    )
            except httpx.HTTPError:
                return await self._record_failure(
                    session_factory, repository_factory, claim,
                    category="search_unavailable", retryable=True,
                )
            except Exception:
                return await self._record_failure(
                    session_factory, repository_factory, claim,
                    category="indexing_invalid", retryable=False,
                )

            async with session_factory() as session:
                async with session.begin():
                    completed = await repository_factory(session).complete(
                        job_id=envelope.job_id,
                        lease_token=claim.lease_token,
                        completed_at=self._clock(),
                    )
            return {
                "job_id": str(envelope.job_id),
                "status": "completed" if completed else "superseded_or_stale",
                "outcome": "completed" if completed else "stale_attempt",
            }
        finally:
            await engine.dispose()

    async def _load_source(self, envelope: TranscriptIndexingJobEnvelope, owner_id: UUID):
        if self._source_provider_factory is not None:
            return await self._source_provider_factory(self._settings).get_source(envelope, owner_id)
        from jobs.runtime import _load_service_types

        types = _load_service_types()
        from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
        from sqlalchemy.pool import NullPool
        from sqlalchemy.ext.asyncio import create_async_engine

        engine = create_async_engine(
            self._settings.database_url,
            pool_pre_ping=True,
            echo=self._settings.database_echo,
            poolclass=NullPool,
        )
        factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        try:
            async with factory() as session:
                service = types["MeetingService"](
                    session,
                    types["MeetingRepository"](session),
                    types["TranscriptRepository"](session),
                )
                return await service.get_transcript_index_source_revision(
                    str(envelope.meeting_id), envelope.transcript_id, owner_id
                )
        finally:
            await engine.dispose()

    @staticmethod
    def _is_window_error(response) -> bool:
        try:
            body = response.json()
            return body["error"]["code"] == "INDEX_AUTHORIZATION_WINDOW"
        except Exception:  # noqa: BLE001 - any shape other than the expected one is "not it"
            return False

    async def _record_failure(
        self, session_factory, repository_factory, claim, *, category: str, retryable: bool
    ) -> dict[str, str]:
        async with session_factory() as session:
            async with session.begin():
                repository = repository_factory(session)
                updated = await repository.fail(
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
                {"retry_after_seconds": str(outbox_retry_delay(claim.record.attempt_count, base_seconds=2, maximum_seconds=60))}
                if updated and retry else {}
            ),
        }


__all__ = ["TranscriptIndexingWorkerRuntime"]
