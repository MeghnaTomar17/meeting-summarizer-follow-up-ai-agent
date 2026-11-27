"""Bounded revalidation of an AI-signed indexing source in Meeting Service."""

from __future__ import annotations

import httpx

from app.config.settings import SearchSettings
from shared.schemas.transcript_indexing import (
    TranscriptIndexingEligibilityRequest,
    TranscriptIndexingEligibilityResponse,
)
from shared.schemas.transcript_indexing_job import TranscriptIndexingJobEnvelope


class TranscriptSourceEligibilityUnavailable(RuntimeError):
    """Meeting Service could not provide the authoritative source check."""


class MeetingSourceEligibilityClient:
    def __init__(
        self,
        settings: SearchSettings,
        *,
        client_factory=httpx.AsyncClient,
    ) -> None:
        self._base_url = settings.meeting_service_url
        self._client_factory = client_factory

    async def is_current(
        self,
        envelope: TranscriptIndexingJobEnvelope,
        authorization: str,
    ) -> bool:
        request = TranscriptIndexingEligibilityRequest(envelope=envelope)
        try:
            async with self._client_factory(
                base_url=self._base_url,
                timeout=5.0,
            ) as client:
                response = await client.post(
                    "/meetings/internal/transcript-indexing/current-source",
                    json=request.model_dump(mode="json"),
                    headers={"Authorization": f"Bearer {authorization}"},
                )
            if response.status_code != 200:
                raise TranscriptSourceEligibilityUnavailable()
            result = TranscriptIndexingEligibilityResponse.model_validate(response.json())
            return result.is_current
        except TranscriptSourceEligibilityUnavailable:
            raise
        except Exception:
            # Do not leak URLs, tokens, bodies, or source transcript content.
            raise TranscriptSourceEligibilityUnavailable() from None


__all__ = ["MeetingSourceEligibilityClient", "TranscriptSourceEligibilityUnavailable"]
