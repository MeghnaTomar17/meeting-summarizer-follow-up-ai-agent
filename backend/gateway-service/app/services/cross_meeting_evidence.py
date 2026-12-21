"""Gateway orchestration for validated cross-meeting evidence retrieval."""

from __future__ import annotations

import logging
from time import monotonic
from datetime import datetime, timezone
from typing import Callable
from uuid import UUID

from app.services.meeting_client import MeetingServiceClient
from app.services.search_client import SearchServiceClient
from app.services.ai_client import AIServiceClient
from shared.exceptions.common import ServiceUnavailableError, ValidationError
from shared.utils.question_analysis import analyze_question
from shared.schemas.cross_meeting import (
    CrossMeetingEvidenceBundle,
    CrossMeetingEvidenceRequest,
    CrossMeetingAnswerGenerationRequest,
    CrossMeetingQuestionRequest,
    CrossMeetingQuestionResponse,
    CrossMeetingStructuredData,
)
from shared.schemas.semantic_search import SemanticSearchRequest, SemanticSearchResponse
from shared.schemas.transcript_indexing import TranscriptSourceReference
from shared.api.constants import MAX_PAGE_SIZE
from shared.schemas.cross_meeting import StructuredTaskFilter
from shared.schemas.task import TaskStatus

_logger = logging.getLogger(__name__)

MEETING_PROCESSING_MESSAGE = (
    "This meeting is still being processed. Ask again once processing and indexing have finished."
)
ANSWER_STALE_MESSAGE = (
    "A transcript changed while this answer was being prepared, so it was discarded. Ask again."
)
MEETING_INDEXING_FAILED_MESSAGE = (
    "This meeting's transcript could not be indexed, so it cannot be searched yet. "
    "Retry its processing from the meeting page, then ask again."
)


class CrossMeetingEvidenceService:
    """Fetch each evidence source through its owning service boundary."""

    def __init__(
        self,
        meeting_client: MeetingServiceClient,
        search_client: SearchServiceClient,
        ai_client: AIServiceClient | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._meeting_client = meeting_client
        self._search_client = search_client
        self._ai_client = ai_client
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    async def retrieve(
        self,
        request: CrossMeetingEvidenceRequest,
        *,
        user_id: UUID,
        request_id: str | None,
        restrict_semantic_to_structured_meetings: bool = False,
    ) -> CrossMeetingEvidenceBundle:
        """Return a complete validated evidence bundle or a sanitized failure."""
        try:
            structured_response = await self._meeting_client.query_cross_meeting_data(
                request.structured,
                user_id=user_id,
                request_id=request_id,
            )
            structured = CrossMeetingStructuredData.model_validate(
                self._as_mapping(structured_response)
            )
        except Exception as error:
            _logger.error(
                "cross_meeting_structured_retrieval_failed error_type=%s",
                type(error).__name__,
            )
            raise ServiceUnavailableError(
                "Cross-meeting evidence is unavailable."
            ) from None

        semantic_request = request.semantic
        if restrict_semantic_to_structured_meetings:
            month_meeting_ids = [item.id for item in structured.meetings.items]
            semantic_request = semantic_request.model_copy(
                update={"meeting_ids": month_meeting_ids}
            )
        try:
            if semantic_request.meeting_ids == []:
                semantic = SemanticSearchResponse(results=[])
            else:
                semantic_response = await self._search_client.search(
                    semantic_request,
                    user_id=user_id,
                    request_id=request_id,
                )
                semantic = SemanticSearchResponse.model_validate(
                    self._as_mapping(semantic_response)
                )
            if semantic_request.meeting_ids is not None and any(
                result.meeting_id not in set(semantic_request.meeting_ids)
                for result in semantic.results
            ):
                raise ValueError("Search returned results outside the meeting filter.")
            if semantic.results:
                references_by_identity = {
                    (item.meeting_id, item.transcript_id): TranscriptSourceReference(
                        meeting_id=item.meeting_id,
                        transcript_id=item.transcript_id,
                    )
                    for item in semantic.results
                }
                validation = await self._meeting_client.validate_current_transcript_sources(
                    list(references_by_identity.values()),
                    user_id=user_id,
                    request_id=request_id,
                )
                current = {
                    (item.meeting_id, item.transcript_id)
                    for item in validation.current
                }
                semantic = semantic.model_copy(
                    update={
                        "results": [
                            item for item in semantic.results
                            if (item.meeting_id, item.transcript_id) in current
                        ]
                    }
                )
        except Exception as error:
            _logger.error(
                "cross_meeting_semantic_retrieval_failed error_type=%s",
                type(error).__name__,
            )
            raise ServiceUnavailableError(
                "Cross-meeting evidence is unavailable."
            ) from None

        return CrossMeetingEvidenceBundle(structured=structured, semantic=semantic)

    async def answer(
        self,
        request: CrossMeetingQuestionRequest,
        *,
        user_id: UUID,
        request_id: str | None,
    ) -> CrossMeetingQuestionResponse:
        """Retrieve through Block 2, then delegate answer generation to AI Service."""
        if self._ai_client is None:
            raise ServiceUnavailableError("The answer service is unavailable.")
        question = request.question.casefold()
        calendar_month = "this month" in question or "current month" in question
        task_filter = request.structured.task_filter
        if ("missed" in question and "deadline" in question) or "overdue" in question or "past due" in question:
            task_filter = StructuredTaskFilter.OVERDUE
        elif "unresolved" in question and ("task" in question or "action item" in question):
            task_filter = StructuredTaskFilter.UNRESOLVED

        structured_query = request.structured.model_copy(update={"task_filter": task_filter})

        # Typed, allowlisted filters derived from the wording. Anything the analysis is
        # unsure about is left out and the question follows the normal semantic path.
        analysis = analyze_question(request.question, today=self._clock().astimezone(timezone.utc).date())
        scope = request.meeting_id
        if scope is not None:
            if structured_query.meeting_id not in (None, scope):
                raise ValidationError("The meeting scope is ambiguous.")
            # Ownership and existence are enforced by the Meeting Service for this exact
            # caller; another owner's meeting is denied the same way as everywhere else.
            await self._meeting_client.get_meeting(str(scope), user_id=user_id, request_id=request_id)
            progress = await self._meeting_client.get_meeting_processing_status(
                str(scope), user_id=user_id, request_id=request_id
            )
            if getattr(progress, "status", None) in ("queued", "running") or getattr(
                progress, "indexing_status", None
            ) in ("queued", "running", "pending"):
                return CrossMeetingQuestionResponse(
                    answer=MEETING_PROCESSING_MESSAGE, insufficient_evidence=True, citations=[],
                )
            if getattr(progress, "indexing_status", None) == "failed":
                # No vectors exist for the current transcript: an empty search would read as
                # "not in this meeting", which would be wrong.
                return CrossMeetingQuestionResponse(
                    answer=MEETING_INDEXING_FAILED_MESSAGE, insufficient_evidence=True, citations=[],
                )
            structured_query = structured_query.model_copy(update={"meeting_id": scope})
        due_on = structured_query.due_on or analysis.due_on
        unassigned_only = structured_query.unassigned_only or analysis.unassigned_only
        statuses = structured_query.statuses or (
            [TaskStatus(value) for value in analysis.statuses] or None
        )
        assignee = structured_query.assignee or analysis.assignee
        if due_on is not None or unassigned_only or statuses or assignee:
            structured_query = structured_query.model_copy(update={
                "due_on": due_on, "unassigned_only": unassigned_only,
                "statuses": statuses, "assignee": assignee,
                "page": 1, "page_size": MAX_PAGE_SIZE,
            })
        if calendar_month:
            now = self._clock()
            if now.utcoffset() is None:
                raise ValueError("Gateway clock must return a timezone-aware datetime.")
            now = now.astimezone(timezone.utc)
            month_start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
            if now.month == 12:
                month_end = datetime(now.year + 1, 1, 1, tzinfo=timezone.utc)
            else:
                month_end = datetime(now.year, now.month + 1, 1, tzinfo=timezone.utc)
            since = max(filter(None, (structured_query.since, month_start)))
            until = min(filter(None, (structured_query.until, month_end)))
            if since >= until:
                return CrossMeetingQuestionResponse(
                    answer="The requested time window contains no dates in the current calendar month.",
                    insufficient_evidence=True,
                    citations=[],
                )
            structured_query = structured_query.model_copy(update={
                "since": since, "until": until, "page": 1,
                "page_size": MAX_PAGE_SIZE,
            })
        retrieval = CrossMeetingEvidenceRequest(
            semantic=SemanticSearchRequest(
                query=request.question, top_k=request.top_k,
                meeting_ids=[scope] if scope is not None else None,
            ),
            structured=structured_query,
        )
        retrieving = monotonic()
        evidence = await self.retrieve(
            retrieval, user_id=user_id, request_id=request_id,
            restrict_semantic_to_structured_meetings=calendar_month,
        )
        _logger.info(
            "answer_retrieval_ms=%d structured_tasks=%d chunks=%d",
            (monotonic() - retrieving) * 1000, len(evidence.structured.tasks.items),
            len(evidence.semantic.results),
        )
        try:
            response = await self._ai_client.answer(
                CrossMeetingAnswerGenerationRequest(
                    question=request.question, evidence=evidence,
                    task_filter=structured_query.task_filter,
                    due_on=structured_query.due_on,
                    unassigned_only=structured_query.unassigned_only,
                    statuses=structured_query.statuses,
                    assignee=structured_query.assignee,
                    scope_meeting_id=scope,
                ),
                user_id=user_id,
                request_id=request_id,
            )
            if scope is not None and any(c.meeting_id != scope for c in response.citations):
                # Defence in depth: a citation outside the scope is never returned.
                _logger.error("cross_meeting_scope_violation_in_answer")
                raise ServiceUnavailableError("The answer service is unavailable.")
            if not await self._evidence_still_current(evidence, user_id=user_id, request_id=request_id):
                # Generation can take minutes; a transcript replaced meanwhile makes the evidence stale.
                return CrossMeetingQuestionResponse(
                    answer=ANSWER_STALE_MESSAGE, insufficient_evidence=True, citations=[],
                )
            return response
        except ServiceUnavailableError as error:
            _logger.warning("cross_meeting_answer_generation_failed")
            raise ServiceUnavailableError("The answer service is unavailable.", code=error.code) from None
        except Exception as error:
            _logger.error("cross_meeting_answer_generation_failed error_type=%s", type(error).__name__)
            raise ServiceUnavailableError("The answer service is unavailable.") from None

    async def _evidence_still_current(self, evidence, *, user_id, request_id) -> bool:
        """Re-check, after generation, that every transcript the answer was built from is still current."""
        references = {
            (item.meeting_id, item.transcript_id): TranscriptSourceReference(
                meeting_id=item.meeting_id, transcript_id=item.transcript_id)
            for item in evidence.semantic.results
        }
        if not references:
            return True
        validation = await self._meeting_client.validate_current_transcript_sources(
            list(references.values()), user_id=user_id, request_id=request_id,
        )
        current = {(item.meeting_id, item.transcript_id) for item in validation.current}
        return set(references) <= current

    @staticmethod
    def _as_mapping(value: object) -> object:
        if hasattr(value, "model_dump"):
            return value.model_dump(mode="python")
        return value


__all__ = ["CrossMeetingEvidenceService"]
