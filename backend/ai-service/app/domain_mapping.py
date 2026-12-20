"""Deterministic mapping from typed AI outputs to existing domain inputs.

This module is an application boundary only: it has no database, repository,
provider, or service dependencies. Callers supply trusted meeting identity and
remain responsible for invoking the corresponding domain service.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import TypeVar
from uuid import UUID

from pydantic import BaseModel, ValidationError

from agents.decision_agent import DecisionAgentOutput
from agents.followup_agent import FollowUpAgentOutput
from agents.insight_agent import InsightAgentOutput
from agents.summary_agent import SummaryAgentOutput
from agents.task_agent import TaskAgentOutput
from shared.schemas.decision import DecisionBase
from shared.schemas.followup import FollowupBase, SuggestedRecipient
from shared.schemas.meeting_insight import MeetingInsightBase
from shared.schemas.summary import SummaryBase
from shared.schemas.task import TaskBase
from shared.utils.deadlines import DeadlineRepresentationError, resolve_task_deadline
from shared.utils.recipients import sanitize_suggested_recipients

TOutput = TypeVar("TOutput", bound=BaseModel)


class AIOutputMappingError(ValueError):
    """AI output cannot be represented safely by an existing domain input."""


def _trusted_meeting_id(meeting_id: UUID | str) -> str:
    try:
        return str(UUID(str(meeting_id)))
    except (TypeError, ValueError):
        raise AIOutputMappingError("Trusted meeting ID must be a valid UUID.") from None


def _validated_output(model: type[TOutput], output: TOutput) -> TOutput:
    try:
        if isinstance(output, model):
            # Revalidate a dump so even mutated/constructed model instances are
            # subject to the same strict contract as provider-produced data.
            return model.model_validate(output.model_dump())
        return model.model_validate(output)
    except (ValidationError, TypeError, ValueError):
        raise AIOutputMappingError("AI output does not match its typed contract.") from None


def map_summary_output(
    output: SummaryAgentOutput, *, meeting_id: UUID | str
) -> SummaryBase:
    value = _validated_output(SummaryAgentOutput, output)
    return SummaryBase(
        meeting_id=_trusted_meeting_id(meeting_id),
        content=value.content,
        key_topics=value.key_topics,
    )


def map_task_output(
    output: TaskAgentOutput,
    *,
    meeting_id: UUID | str,
    timezone_name: str | None = None,
    meeting_reference_date: date | None = None,
    source_text: str | None = None,
) -> list[TaskBase]:
    """Map task candidates, resolving deadlines deterministically.

    The model only quotes the deadline words. The year, relative days and clock
    time come from ``meeting_reference_date`` and ``timezone_name`` (see
    ``shared.utils.deadlines``). A deadline that cannot be established is left
    unset; the task itself is kept. A quotation that is not found in
    ``source_text`` is treated as invented and ignored. A stated deadline that
    cannot be represented (no/unknown timezone, skipped local time) fails the
    mapping rather than being guessed.
    """
    value = _validated_output(TaskAgentOutput, output)
    trusted_id = _trusted_meeting_id(meeting_id)
    tasks: list[TaskBase] = []
    for item in value.tasks:
        try:
            resolved = resolve_task_deadline(
                due_text=item.due_text,
                model_due_date=item.due_date,
                reference_date=meeting_reference_date,
                timezone_name=timezone_name,
                source_text=source_text,
            )
        except DeadlineRepresentationError as error:
            raise AIOutputMappingError(str(error)) from None
        due_at = None if resolved is None else resolved.due_at
        # Participant identity policy: a transcript-level name is never
        # resolved to a user. It is kept only as an unverified suggestion;
        # assignee_id is set exclusively by the meeting owner through the
        # eligibility-checked task API.
        tasks.append(
            TaskBase(
                meeting_id=trusted_id,
                title=item.title,
                description=item.description,
                assignee_id=None,
                suggested_assignee_name=item.assignee_name,
                due_at=due_at,
            )
        )
    return tasks


def map_decision_output(
    output: DecisionAgentOutput, *, meeting_id: UUID | str
) -> list[DecisionBase]:
    value = _validated_output(DecisionAgentOutput, output)
    trusted_id = _trusted_meeting_id(meeting_id)
    return [
        DecisionBase(
            meeting_id=trusted_id,
            statement=item.statement,
            context=item.context,
            participants=item.participants,
        )
        for item in value.decisions
    ]


def map_followup_output(
    output: FollowUpAgentOutput,
    *,
    meeting_id: UUID | str,
    source_text: str | None = None,
) -> list[FollowupBase]:
    """Map drafts; recipients are cleaned deterministically (see ``shared.utils.recipients``).

    An address survives only if it is valid and appears in ``source_text``;
    otherwise the recipient stays name-only. A bad recipient never fails the
    draft. Only counts are logged, never the rejected values.
    """
    value = _validated_output(FollowUpAgentOutput, output)
    trusted_id = _trusted_meeting_id(meeting_id)
    followups: list[FollowupBase] = []
    totals = {"invalid_email": 0, "ungrounded_email": 0, "unassociated_email": 0, "dropped_empty": 0, "duplicates": 0}
    for item in value.followups:
        cleaned = sanitize_suggested_recipients(
            [(recipient.name, recipient.email) for recipient in item.recipients],
            source_text=source_text,
        )
        for key in totals:
            totals[key] += getattr(cleaned, key)
        # Participant identity policy: model-suggested names and addresses are
        # never authorized recipients. They are preserved as review-only
        # suggestions (names are never turned into addresses) and the
        # confirmed recipient list stays empty until the meeting owner sets it.
        followups.append(
            FollowupBase(
                meeting_id=trusted_id,
                subject=item.subject,
                body_html=item.body_html,
                recipients=[],
                suggested_recipients=[
                    SuggestedRecipient(name=name, email=email)
                    for name, email in cleaned.recipients
                ],
            )
        )
    if any(totals.values()):
        logging.getLogger(__name__).info(
            "followup_recipients_sanitized invalid_email=%d ungrounded_email=%d unassociated_email=%d "
            "dropped_empty=%d duplicates=%d",
            totals["invalid_email"], totals["ungrounded_email"], totals["unassociated_email"],
            totals["dropped_empty"], totals["duplicates"],
        )
    return followups


def map_insight_output(
    output: InsightAgentOutput, *, meeting_id: UUID | str
) -> list[MeetingInsightBase]:
    """Map each validated candidate to an input for the insight domain."""
    value = _validated_output(InsightAgentOutput, output)
    trusted_id = _trusted_meeting_id(meeting_id)
    return [
        MeetingInsightBase(
            meeting_id=trusted_id,
            category=item.category,
            title=item.title,
            description=item.description,
        )
        for item in value.insights
    ]


__all__ = [
    "AIOutputMappingError",
    "map_summary_output",
    "map_task_output",
    "map_decision_output",
    "map_followup_output",
    "map_insight_output",
]
