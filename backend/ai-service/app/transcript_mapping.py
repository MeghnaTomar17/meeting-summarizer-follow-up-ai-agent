"""Map the Meeting Service transcript DTO into provider-neutral agent input.

This module deliberately depends on shared DTOs and normalization only. It
never imports ORM, database, repository, or provider code. Transcripts are
passed to agents in full; Search Service consumes the same normalized source
for deterministic chunking, while token budgeting remains future work.
"""

from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.contracts import AgentInput, MeetingReference, TranscriptContent
from shared.schemas.transcript import TranscriptInDB
from shared.transcripts.normalization import (
    TranscriptNormalizationError,
    normalize_transcript,
)


def meeting_reference_for(transcript: TranscriptInDB) -> MeetingReference | None:
    """Derive the meeting-local calendar date from trusted meeting metadata.

    Returns ``None`` (never a guessed date) unless the meeting has both a
    timezone-aware start instant and a configured IANA timezone.
    """
    scheduled_at = transcript.meeting_scheduled_at
    timezone_name = transcript.timezone_name
    if scheduled_at is None or timezone_name is None or scheduled_at.tzinfo is None:
        return None
    try:
        local_date = scheduled_at.astimezone(ZoneInfo(timezone_name)).date()
    except (ValueError, OverflowError, ZoneInfoNotFoundError):
        return None
    return MeetingReference(local_date=local_date, timezone_name=timezone_name)


def build_agent_input(
    transcript: TranscriptInDB,
    *,
    meeting_id: UUID | str,
    meeting_context: dict[str, str] | None = None,
) -> AgentInput:
    """Build deterministic agent input from a retrieved transcript DTO.

    Segment ``index`` is the canonical sequence field, so segments are sorted
    by it and duplicate/negative indices are rejected. Optional speaker and
    timestamp values, transcript text, language, and both identities are kept.
    """
    normalized = normalize_transcript(transcript, meeting_id=meeting_id)
    return AgentInput(
        meeting_id=normalized.meeting_id,
        transcript=TranscriptContent(
            transcript_id=normalized.transcript_id,
            language=normalized.language,
            segments=normalized.segments,
        ),
        meeting_context=meeting_context,
        meeting_reference=meeting_reference_for(transcript),
    )


__all__ = ["TranscriptNormalizationError", "build_agent_input", "meeting_reference_for"]
