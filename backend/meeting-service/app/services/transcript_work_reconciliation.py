"""One-shot transaction boundary for transcript work reconciliation."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories.transcript_work_reconciliation_repository import (
    TranscriptWorkReconciliationRepository,
    TranscriptWorkReconciliationResult,
)


class TranscriptWorkReconciliationService:
    """Reconcile one bounded page while preserving caller-owned DB semantics."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        repository_factory=TranscriptWorkReconciliationRepository,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._repository_factory = repository_factory
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    async def run_once(
        self,
        *,
        batch_size: int,
        published_before: datetime | None = None,
    ) -> TranscriptWorkReconciliationResult:
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Reconciliation clock must be timezone-aware.")
        async with self._session_factory() as session:
            async with session.begin():
                repository = self._repository_factory(session)
                return await repository.reconcile_once(
                    now=now,
                    batch_size=batch_size,
                    published_before=published_before,
                )


__all__ = ["TranscriptWorkReconciliationService"]
