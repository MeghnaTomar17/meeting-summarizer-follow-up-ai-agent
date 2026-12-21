"""AI-owned cross-meeting generation and citation validation."""

from __future__ import annotations

import json
import logging
import re
from time import monotonic
from datetime import datetime, timezone
from typing import get_args
from uuid import UUID

from agents.cross_meeting_agent import (
    CrossMeetingAnswerAgent, CrossMeetingAnswerOutput, compound_selection,
)
from app.answer_grounding import (
    compound_task_turn, contextual_task_matches, event_start_passages, target_comparison_passages, terms,
)
from app.evidence_engine import estimate_tokens, rank_tasks, select_evidence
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
from shared.utils.deadlines import format_deadline
from shared.utils.question_analysis import (
    COMPARE, COUNT, LIST, UNASSIGNED, analyze_question,
)


logger = logging.getLogger(__name__)


# Currency claims must be copied from cited content, never scores, keys or dates.
_MONEY = re.compile(r"[$£€¥₹]\s*\d+(?:[.,]\d+)*")


# A single task answers an owner/deadline question deterministically only when it is a
# clear, unambiguous match; otherwise the engine-selected evidence goes to the model.
_FACT_MIN_COVERAGE = 1.0
_FACT_MIN_SCORE = 0.55
_FACT_MIN_MARGIN = 0.15
_MAX_LISTED_TASKS = 40
_MAX_ANSWER_CHARS = 7000  # the response schema allows 8000


class CrossMeetingAnswerService:
    def __init__(self, provider: ModelProvider, *, evidence_budget_tokens: int = 3500) -> None:
        self._provider = provider
        self._evidence_budget_tokens = evidence_budget_tokens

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
        trusted_now = datetime.now(timezone.utc)
        analysis = analyze_question(request.question, today=trusted_now.date())
        self._require_scope(request, evidence_by_id)
        aggregate = self._aggregate_answer(request, analysis, evidence_by_id)
        if aggregate is not None:
            return aggregate
        if not evidence_by_id:
            logger.info("answer_missing_evidence")
            return CrossMeetingQuestionResponse(
                answer="I do not have enough retrieved evidence to answer this question.",
                insufficient_evidence=True,
                citations=[],
            )

        fact = self._task_fact_answer(request, analysis, evidence_by_id)
        if fact is not None:
            return fact
        direct = self._source_fact_answer(request, analysis, evidence_by_id)
        if direct is not None:
            return direct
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

        allowed_ids: tuple[str, ...] | None = None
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
                model_evidence, allowed_ids = evidence, tuple(evidence_by_id)
                special = (overdue_question or unresolved_question or recurrence_question
                           or request.task_filter != StructuredTaskFilter.ALL)
                if special:
                    # These questions are about specific tasks, so those are never ranked away; but the
                    # model must still never be handed an unbounded bundle.
                    full = CrossMeetingAnswerAgent.build_question_request(
                        request.question, evidence, now=trusted_now.isoformat(),
                        task_filter=request.task_filter.value,
                    )
                    if estimate_tokens(full.input_text) > self._evidence_budget_tokens:
                        pinned = frozenset(
                            str(task.id) for task in tasks
                            if (overdue_question and task in eligible_overdue)
                            or (unresolved_question and task.status.value in {"open", "in_progress"})
                        )
                        focus = self._select_fitting(
                            request, evidence, analysis, trusted_now, pinned=pinned,
                        )
                        logger.info(
                            "answer_selection special=1 candidates=%d selected=%d omitted=%d est_tokens=%d",
                            focus.candidates, focus.selected, focus.omitted, focus.estimated_tokens,
                        )
                        model_evidence = focus.bundle
                        allowed_ids = tuple(self._evidence_ids(focus.bundle))
                if not special:
                    selecting = monotonic()
                    focus = self._select_fitting(request, evidence, analysis, trusted_now)
                    logger.info(
                        "answer_selection candidates=%d selected=%d omitted=%d est_tokens=%d top_score=%.2f "
                        "answer_selection_ms=%d",
                        focus.candidates, focus.selected, focus.omitted,
                        focus.estimated_tokens, focus.top_score, (monotonic() - selecting) * 1000,
                    )
                    if logger.isEnabledFor(logging.DEBUG):
                        # Redacted diagnostic trace: ids, kinds, scores and sizes only, never text.
                        logger.debug("answer_trace %s", json.dumps(focus.trace, separators=(",", ":")))
                        logger.debug("answer_trace_summary %s", json.dumps(focus.summary, separators=(",", ":")))
                    if not focus.relevant:
                        logger.info("answer_application_abstention")
                        return CrossMeetingQuestionResponse(
                            answer="There is insufficient relevant evidence to answer this question.",
                            insufficient_evidence=True,
                            citations=[],
                        )
                    model_evidence = focus.bundle
                    allowed_ids = tuple(self._evidence_ids(focus.bundle))
                model_request = CrossMeetingAnswerAgent.build_question_request(
                    request.question, model_evidence, now=trusted_now.isoformat(),
                    task_filter=request.task_filter.value,
                )
                generated = await generate_structured_output(
                    self._provider, model_request, CrossMeetingAnswerOutput,
                    budget_scope="cross_meeting_answer", citation_ids=allowed_ids,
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
        if allowed_ids is not None and not set(generated.evidence_ids) <= set(allowed_ids):
            # The model may only cite what it was actually shown, whatever the decoder enforced.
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


    # ---- deterministic, exact-data helpers -------------------------------------
    @staticmethod
    def _evidence_ids(bundle) -> list[str]:
        structured = bundle.structured
        ids = [str(item.id) for page in (structured.meetings, structured.tasks, structured.decisions,
                                         structured.insights) for item in page.items]
        return ids + [str(chunk.chunk_id) for chunk in bundle.semantic.results]

    @staticmethod
    def _require_scope(request, evidence_by_id) -> None:
        """Fail closed if any evidence lies outside the one meeting the caller scoped to."""
        scope = request.scope_meeting_id
        if scope is None:
            return
        if any(citation.meeting_id != scope for citation in evidence_by_id.values()):
            logger.warning("answer_scope_violation")
            raise MalformedModelOutputError()

    @staticmethod
    def _assignee_label(task) -> str:
        if not task.assignee_name:
            return "no assignee recorded"
        if task.assignee_source == "owner":
            return f"assigned to {task.assignee_name}"
        return f"suggested assignee {task.assignee_name} (AI-suggested, unconfirmed)"

    @staticmethod
    def _due_label(task) -> str:
        return "due " + format_deadline(task.due_at, task.meeting_timezone) if task.due_at else "no deadline recorded"

    @staticmethod
    def _abstain():
        return CrossMeetingQuestionResponse(
            answer="There is insufficient relevant evidence to answer this question.",
            insufficient_evidence=True, citations=[],
        )

    def _source_fact_answer(self, request, analysis, evidence_by_id):
        """Quote unique direct evidence for explicit event dates and target comparisons.

        A date from a different subject is not a candidate. Ambiguous or absent
        facts are reported missing rather than guessed by a free-text decoder.
        """
        if (request.task_filter != StructuredTaskFilter.ALL or request.due_on is not None
                or request.unassigned_only or request.statuses or request.assignee):
            return None
        if re.search(r"\b(?:or|either|nor)\b|\|\|", request.question, re.I):
            return None
        if (analysis.owner_question and analysis.deadline_question
                and not analysis.intents & {LIST, COUNT, COMPARE, UNASSIGNED}
                and re.search(r"\band\s+(?:what\s+is\s+(?:the|its)\s+deadline|when\s+is\s+it\s+due)\s*\??$",
                              request.question, re.I)):
            # The combined fact must be supported by one source, not a generated
            # person's name from one task and a date from a different task.
            subject = set(analysis.terms)
            matches = [task for task in request.evidence.structured.tasks.items
                       if subject <= terms(task.title + " " + (task.description or ""))]
            matches.extend(task for task, _ in contextual_task_matches(request.evidence, analysis))
            if any(task.assignee_name or task.assignee_source == "owner" or task.due_at is not None
                   for task in matches):
                # A canonical match with current facts existed but was not
                # unambiguous. History must not choose between those records.
                return self._abstain()
            turn = compound_task_turn(request.evidence, analysis)
            if turn is None:
                return self._abstain()
            identifier, text, owner, deadline = turn
            missing = [name for name, present in (("assignee", owner), ("deadline", deadline)) if not present]
            answer = f'Transcript statement: "{text}" [1]'
            if missing:
                answer += " The " + " and ".join(missing) + " cannot be established from this evidence."
            if len(answer) > _MAX_ANSWER_CHARS:
                return self._abstain()
            return CrossMeetingQuestionResponse(answer=answer, insufficient_evidence=False,
                                                citations=[evidence_by_id[identifier]])
        if re.search(r"\bemail\s+address\b", request.question, re.I):
            # Never solicit a fabricated contact address from an evidence bundle
            # with no literal address. This does not change recipient resolution.
            if not re.search(r"\b[\w.+%-]+@[\w.-]+\.[A-Za-z]{2,}\b",
                             request.evidence.model_dump_json()):
                return self._abstain()
        event = event_start_passages(request.question, request.evidence)
        if event is not None:
            candidates, count = event
            if len(candidates) != 1:
                return self._abstain()
            passage = candidates[0]
            answer = f'"{passage.text}" [1]'
            if count is not None and not count.search(passage.text):
                answer += " The requested participant count is not established by this evidence."
            if len(answer) > _MAX_ANSWER_CHARS:
                return self._abstain()
            return CrossMeetingQuestionResponse(answer=answer, insufficient_evidence=False,
                                                citations=[evidence_by_id[passage.source_id]])
        comparison = target_comparison_passages(request.question, request.evidence)
        if comparison is None:
            return None
        lines, citations = [], []
        seen = set()
        for topic, candidates in comparison:
            if len(candidates) != 1 or candidates[0].text.casefold() in seen:
                lines.append(f"{topic}: insufficient direct target evidence.")
                continue
            passage = candidates[0]
            seen.add(passage.text.casefold())
            citation = evidence_by_id[passage.source_id]
            if citation not in citations:
                citations.append(citation)
            lines.append(f'{topic}: "{passage.text}" [{citations.index(citation) + 1}]')
        answer = "\n".join(lines)
        if not citations or len(answer) > _MAX_ANSWER_CHARS:
            return self._abstain()
        return CrossMeetingQuestionResponse(answer=answer, insufficient_evidence=False, citations=citations)

    def _aggregate_answer(self, request, analysis, evidence_by_id):
        """List/count tasks exhaustively from the authorized database page, never from top-k."""
        if (request.due_on is None and not request.unassigned_only
                and not request.statuses and not request.assignee):
            return None
        structured = request.evidence.structured
        tasks = list(structured.tasks.items)
        total = structured.tasks.pagination.total
        criteria = []
        if request.due_on is not None:
            criteria.append(f"due on {request.due_on.day} {request.due_on:%b %Y}")
        if request.unassigned_only:
            criteria.append("with no assignee recorded")
        if request.assignee:
            criteria.append(f"assigned to {request.assignee} (chosen by the owner, or suggested by the AI where none was chosen)")
        if request.statuses:
            names = {"open": "open", "in_progress": "in progress", "done": "done", "cancelled": "cancelled"}
            criteria.append("that are " + " or ".join(names[s.value] for s in request.statuses))
        phrase = " and ".join(criteria)
        where = "in this meeting" if request.scope_meeting_id is not None else "in your meetings"
        if total == 0 and request.assignee:
            # A name we could not match might be a project or a misread entity: never turn
            # "no match" into a definite "no tasks"; let the normal path answer or abstain.
            logger.info("answer_aggregate assignee_no_match")
            return None
        if total == 0:
            logger.info("answer_aggregate tasks=0")
            return CrossMeetingQuestionResponse(
                answer=f"No tasks {phrase} were found {where}.",
                insufficient_evidence=False, citations=[],
            )
        titles = {str(m.id): m.title for m in structured.meetings.items}
        lead = f"{total} task{'s' if total != 1 else ''} {phrase}"
        if COUNT in analysis.intents and total <= _MAX_LISTED_TASKS:
            lead = f"There {'are' if total != 1 else 'is'} {lead}"
        citations, lines, used = [], [], len(lead) + 2
        for number, task in enumerate(tasks[:_MAX_LISTED_TASKS], 1):
            status = "" if task.status.value in {"open", "in_progress"} else f" [{task.status.value}]"
            meeting = titles.get(str(task.meeting_id), "another meeting")
            line = (f"{number}. {task.title[:200]} ({meeting[:80]}): {self._assignee_label(task)}; "
                    f"{self._due_label(task)}{status} [{number}]")
            if used + len(line) + 1 > _MAX_ANSWER_CHARS:
                break
            citations.append(evidence_by_id[str(task.id)])
            lines.append(line)
            used += len(line) + 1
        answer = lead + ":\n" + "\n".join(lines)
        notes = []
        if request.assignee:
            people = sorted({t.assignee_name for t in tasks[:len(lines)] if t.assignee_name})
            if len(people) > 1:
                notes.append("The name matches more than one person: " + ", ".join(people) + ".")
        if request.unassigned_only:
            notes.append("This is based on recorded assignees; the transcript is not searched for statements that something is unassigned.")
        if total > len(lines):
            notes.append(f"Showing {len(lines)} of {total} matching tasks; the list is partial.")
        if notes:
            answer += "\n" + " ".join(notes)
        logger.info("answer_aggregate tasks=%d shown=%d", total, len(lines))
        return CrossMeetingQuestionResponse(answer=answer, insufficient_evidence=False, citations=citations)

    def _select_fitting(self, request, evidence, analysis, now, *, pinned=frozenset()):
        """Select evidence whose *serialized prompt* fits the budget, not just its raw text.

        The engine sizes units by their text; the real prompt also carries ids, field names and
        task facts. So the result is measured as it will be sent and the selection is tightened
        (a few bounded passes) until it fits. The provider's own exact preflight stays as the
        final guard.
        """
        limit = self._evidence_budget_tokens
        budget = limit
        for _ in range(5):
            focus = select_evidence(
                request.question, evidence, budget_tokens=budget, analysis=analysis,
                pinned_record_ids=pinned,
            )
            sent = CrossMeetingAnswerAgent.build_question_request(
                request.question, focus.bundle, now=now.isoformat(),
                task_filter=request.task_filter.value,
            )
            actual = estimate_tokens(sent.input_text)
            if actual <= limit or budget <= 200:
                break
            budget = max(200, int(budget * limit / actual * 0.95))
        return focus

    def _task_fact_answer(self, request, analysis, evidence_by_id):
        """Owner/deadline of one clearly matching task, straight from its canonical record.

        Explicit ownership/deadline questions require a full title match or an
        exact contextual link. Missing facts are labelled; manual unassignment
        is authoritative. Loose questions are left to the normal path.
        """
        if not (analysis.owner_question or analysis.deadline_question):
            return None
        if analysis.intents & {LIST, COUNT, COMPARE, UNASSIGNED}:
            return None
        if re.search(r"\b(?:or|either|nor)\b|\|\|", request.question, re.I):
            return None
        if not request.evidence.structured.tasks.items or not analysis.terms:
            return None
        ranked = rank_tasks(request.evidence, analysis)
        task, score, coverage = ranked[0]
        runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
        citation_ids = [str(task.id)]
        if coverage < _FACT_MIN_COVERAGE or score < _FACT_MIN_SCORE or score - runner_up < _FACT_MIN_MARGIN:
            # A title may be a different description of the same problem. Only
            # bridge through an explicitly connected adjacent source turn, not
            # through a high retrieval score or a generic assignee/date cue.
            contextual = contextual_task_matches(request.evidence, analysis)
            if len(contextual) != 1:
                return None
            task, source_id = contextual[0]
            citation_ids = [str(task.id), source_id]
        parts = []
        missing = []
        if analysis.owner_question:
            if not task.assignee_name and task.assignee_source != "owner":
                missing.append("assignee")
            else:
                parts.append(self._assignee_label(task))
        if analysis.deadline_question:
            if task.due_at is None:
                missing.append("deadline")
            else:
                parts.append(self._due_label(task))
        if not parts:
            return None
        if missing:
            parts.append("the recorded " + " and ".join(missing) + " cannot be established")
        status = "" if task.status.value in {"open", "in_progress"} else f" (status: {task.status.value})"
        logger.info("answer_task_fact score=%.2f coverage=%.2f", score, coverage)
        return CrossMeetingQuestionResponse(
            answer=f"Closest matching task “{task.title}”: " + "; ".join(parts) + status + ".",
            insufficient_evidence=False,
            citations=[evidence_by_id[item] for item in citation_ids],
        )


__all__ = ["CrossMeetingAnswerService"]
