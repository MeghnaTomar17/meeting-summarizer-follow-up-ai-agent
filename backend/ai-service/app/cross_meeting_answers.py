"""AI-owned cross-meeting generation and citation validation."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import get_args
from uuid import UUID

from agents.cross_meeting_agent import (
    CrossMeetingAnswerAgent, CrossMeetingAnswerOutput, compound_selection,
)
from llm.errors import MalformedModelOutputError, ModelExecutionError
from llm.provider import ModelProvider
from llm.structured_output import generate_structured_output
from shared.schemas.cross_meeting import (
    CrossMeetingAnswerGenerationRequest,
    CrossMeetingCitation,
    CrossMeetingCitationType,
    CrossMeetingQuestionResponse,
    StructuredTaskFilter,
)


logger = logging.getLogger(__name__)


# Currency claims must be copied from cited content, never scores, keys or dates.
_MONEY = re.compile(r"[$£€¥₹]\s*\d+(?:[.,]\d+)*")


class CrossMeetingAnswerService:
    def __init__(self, provider: ModelProvider) -> None:
        self._provider = provider

    async def answer(self, request: CrossMeetingAnswerGenerationRequest) -> CrossMeetingQuestionResponse:
        evidence = request.evidence
        evidence_by_id: dict[str, CrossMeetingCitation] = {}
        source_text: dict[str, str] = {}
        structured = evidence.structured
        pages = (
            ("meetings", CrossMeetingCitationType.MEETING, "scheduled_at"),
            ("tasks", CrossMeetingCitationType.TASK, "created_at"),
            ("decisions", CrossMeetingCitationType.DECISION, "created_at"),
            ("insights", CrossMeetingCitationType.INSIGHT, "created_at"),
        )
        for field, source_type, timestamp_field in pages:
            for record in getattr(structured, field).items:
                citation = CrossMeetingCitation(
                    source_type=source_type,
                    record_id=record.id,
                    meeting_id=record.id if field == "meetings" else record.meeting_id,
                    timestamp=getattr(record, timestamp_field),
                    due_at=getattr(record, "due_at", None),
                    status=getattr(record, "status", None),
                )
                if str(record.id) in evidence_by_id:
                    raise MalformedModelOutputError()
                evidence_by_id[str(record.id)] = citation
                source_text[str(record.id)] = "\n".join(
                    getattr(record, key, None) or ""
                    for key in ("title", "description", "statement", "context")
                )
        for chunk in evidence.semantic.results:
            if str(chunk.chunk_id) in evidence_by_id:
                raise MalformedModelOutputError()
            source_text[str(chunk.chunk_id)] = chunk.text
            evidence_by_id[str(chunk.chunk_id)] = CrossMeetingCitation(
                source_type=CrossMeetingCitationType.TRANSCRIPT_CHUNK,
                record_id=chunk.chunk_id,
                meeting_id=chunk.meeting_id,
                transcript_id=chunk.transcript_id,
                start_ms=chunk.start_ms,
                end_ms=chunk.end_ms,
            )

        logger.info("answer_records=%d answer_chunks=%d", len(evidence_by_id), len(evidence.semantic.results))
        if not evidence_by_id:
            logger.info("answer_missing_evidence")
            return CrossMeetingQuestionResponse(
                answer="I do not have enough retrieved evidence to answer this question.",
                insufficient_evidence=True,
                citations=[],
            )

        trusted_now = datetime.now(timezone.utc)
        question_text = request.question.casefold()
        task_question = any(word in question_text for word in ("task", "action item", "deadline"))
        unresolved_question = task_question and any(
            word in question_text for word in ("unresolved", "still open", "remain open", "open task", "open action")
        )
        overdue_question = task_question and (
            "overdue" in question_text
            or "past due" in question_text
            or ("missed" in question_text and "deadline" in question_text)
        )
        recurrence_question = any(
            phrase in question_text
            for phrase in ("recurring", "repeated issue", "repeated problem", "across meetings", "again and again")
        )
        decision_question = any(
            term in question_text for term in ("decision", "decisions", "decide")
        )
        decision_evidence_ids = {
            identifier for identifier, citation in evidence_by_id.items()
            if citation.source_type in {
                CrossMeetingCitationType.DECISION,
                CrossMeetingCitationType.TRANSCRIPT_CHUNK,
            }
        }
        if decision_question and not decision_evidence_ids:
            logger.info("answer_application_abstention")
            return CrossMeetingQuestionResponse(
                answer="I do not have retrieved decision or transcript evidence to answer this question.",
                insufficient_evidence=True,
                citations=[],
            )
        tasks = structured.tasks.items
        if unresolved_question and not any(task.status.value in {"open", "in_progress"} for task in tasks):
            logger.info("answer_application_abstention")
            return CrossMeetingQuestionResponse(
                answer="No unresolved tasks are present in the retrieved structured evidence.",
                insufficient_evidence=True,
                citations=[],
            )
        eligible_overdue = (
            list(tasks)
            if request.task_filter == StructuredTaskFilter.OVERDUE
            else [
                task for task in tasks
                if task.due_at is not None and task.due_at < trusted_now
                and task.status.value not in {"done", "cancelled"}
            ]
        )
        if overdue_question and request.task_filter == StructuredTaskFilter.OVERDUE and not tasks:
            logger.info("answer_application_abstention")
            return CrossMeetingQuestionResponse(
                answer="The retrieved structured evidence does not establish an overdue task.",
                insufficient_evidence=True,
                citations=[],
            )
        if overdue_question and tasks and not eligible_overdue:
            logger.info("answer_application_abstention")
            return CrossMeetingQuestionResponse(
                answer="The retrieved structured evidence does not establish an overdue task.",
                insufficient_evidence=True,
                citations=[],
            )

        selection = None
        if not (task_question or recurrence_question or overdue_question) and request.task_filter == StructuredTaskFilter.ALL:
            selection = compound_selection(request.question, evidence)
        try:
            if selection is not None:
                logger.info("answer_passages=%d answer_parts=%d", len(selection.passages), len(selection.schema.model_fields))
                for index, field in enumerate(selection.schema.model_fields.values(), 1):
                    logger.info("answer_part=%d answer_candidates=%d", index, len(get_args(field.annotation)) - 1)
                choices = await generate_structured_output(
                    self._provider, selection.request, selection.schema, budget_scope="cross_meeting_answer"
                )
                lines = []
                selected = {}
                supported = 0
                seen = set()
                for index, key in enumerate(choices.model_dump().values(), 1):
                    if key == "missing":
                        logger.info("answer_missing_part=%d", index)
                        lines.append(f"Part {index} lacks supporting evidence.")
                        continue
                    identifier, passage = selection.passages[key]
                    fact = frozenset(re.findall(r"\w+", passage.casefold()))
                    if any(fact <= prior or prior <= fact for prior in seen):
                        logger.warning("answer_duplicate_part=%d", index)
                        raise MalformedModelOutputError()
                    seen.add(fact)
                    number = selected.setdefault(identifier, len(selected) + 1)
                    lines.append(f"“{passage}” [{number}]")
                    supported += 1
                logger.info("answer_supported_parts=%d answer_citations=%d", supported, len(selected))
                generated = CrossMeetingAnswerOutput(
                    answer=" ".join(lines), insufficient_evidence=not selected, evidence_ids=list(selected)
                )
            else:
                model_request = CrossMeetingAnswerAgent.build_question_request(
                    request.question, evidence, now=trusted_now.isoformat(), task_filter=request.task_filter.value,
                )
                generated = await generate_structured_output(
                    self._provider, model_request, CrossMeetingAnswerOutput,
                    budget_scope="cross_meeting_answer", citation_ids=tuple(evidence_by_id),
                )
        except MalformedModelOutputError as exc:
            if selection and any(i["error_type"] == "literal_error" for i in exc.validation_issues):
                logger.warning("answer_invalid_citation")
            else:
                logger.warning("answer_invalid_generation")
            raise
        except ModelExecutionError:
            raise
        except Exception:
            logger.warning("answer_invalid_generation")
            raise MalformedModelOutputError() from None

        if len(set(generated.evidence_ids)) != len(generated.evidence_ids):
            logger.warning("answer_invalid_citation")
            raise MalformedModelOutputError() from None
        if generated.insufficient_evidence and not generated.answer.strip():
            logger.warning("answer_invalid_generation")
            raise MalformedModelOutputError() from None
        try:
            citations = [evidence_by_id[item] for item in generated.evidence_ids]
        except KeyError:
            logger.warning("answer_invalid_citation")
            raise MalformedModelOutputError() from None
        if not generated.insufficient_evidence and not citations:
            logger.warning("answer_invalid_citation")
            raise MalformedModelOutputError() from None

        cited_ids = {str(citation.record_id) for citation in citations}
        task_ids = {str(task.id) for task in tasks}
        eligible_unresolved_ids = {
            str(task.id) for task in tasks if task.status.value in {"open", "in_progress"}
        }
        eligible_overdue_ids = {str(task.id) for task in eligible_overdue}
        if unresolved_question and cited_ids & (task_ids - eligible_unresolved_ids):
            logger.warning("answer_invalid_citation")
            raise MalformedModelOutputError() from None
        if unresolved_question and tasks and not generated.insufficient_evidence and not (cited_ids & eligible_unresolved_ids):
            logger.warning("answer_invalid_citation")
            raise MalformedModelOutputError() from None
        if overdue_question and cited_ids & (task_ids - eligible_overdue_ids):
            logger.warning("answer_invalid_citation")
            raise MalformedModelOutputError() from None
        if overdue_question and tasks and not generated.insufficient_evidence and not (cited_ids & eligible_overdue_ids):
            logger.warning("answer_invalid_citation")
            raise MalformedModelOutputError() from None
        # Selection enforces decision/transcript sources per answered decision
        # clause. A missing decision does not invalidate another supported part.
        if selection is None and decision_question and not generated.insufficient_evidence and not (cited_ids & decision_evidence_ids):
            logger.warning("answer_invalid_citation")
            raise MalformedModelOutputError() from None

        if generated.insufficient_evidence:
            logger.info("answer_model_abstention")
            # Never display speculative free text or irrelevant citations on abstention.
            return CrossMeetingQuestionResponse(
                answer="There is insufficient relevant evidence to answer this question.",
                insufficient_evidence=True,
                citations=[],
            )
        amounts = {amount for key in cited_ids for amount in _MONEY.findall(source_text[key])}
        if not amounts.issuperset(_MONEY.findall(generated.answer)):
            logger.warning("answer_unsupported_claim")
            raise MalformedModelOutputError()

        # A recurrence claim needs actual support across distinct meetings.
        recurrence_words = ("recurring", "repeated", "keeps happening", "repeatedly")
        if recurrence_question or any(word in generated.answer.casefold() for word in recurrence_words):
            cited_meetings = {citation.meeting_id for citation in citations}
            if len(cited_meetings) < 2:
                logger.info("answer_application_abstention")
                return CrossMeetingQuestionResponse(
                    answer="The retrieved evidence does not establish a recurring issue across distinct meetings.",
                    insufficient_evidence=True,
                    citations=citations,
                )

        repeated_deadline_question = overdue_question and any(
            word in question_text for word in ("repeat", "repeated", "repeatedly", "recurring")
        )
        if repeated_deadline_question and not generated.insufficient_evidence:
            cited_overdue_meetings = {
                str(task.meeting_id)
                for task in tasks
                if str(task.id) in cited_ids and str(task.id) in eligible_overdue_ids
            }
            if len(cited_overdue_meetings) < 2:
                logger.info("answer_application_abstention")
                return CrossMeetingQuestionResponse(
                    answer="The retrieved evidence does not establish repeated deadline problems across distinct meetings.",
                    insufficient_evidence=True,
                    citations=citations,
                )

        return CrossMeetingQuestionResponse(
            answer=generated.answer.strip(),
            insufficient_evidence=generated.insufficient_evidence,
            citations=citations,
        )


__all__ = ["CrossMeetingAnswerService"]
