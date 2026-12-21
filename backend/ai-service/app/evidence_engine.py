"""Query-dependent evidence ranking and budgeted selection for answer generation.

Retrieval breadth and generation width are different knobs. Retrieval may return
many candidates (structured rows plus semantic chunks); this module decides which
few of them the language model actually reads:

* every candidate becomes a small, whole unit (a structured record, or one speaker
  turn of a transcript chunk with its speaker kept);
* units are scored against the question (inverse-document-frequency weighted term
  overlap, named entities and quoted phrases, intent cues, and the semantic
  retrieval score as a prior), never by recency alone;
* selection keeps coverage across meetings, drops near-duplicates and the
  low-relevance tail, adds the neighbouring turns that qualify a hit, and stays
  inside a token budget that the caller derives from the real context window.

It is deterministic, has no model or database dependency, never changes what a
citation points at (ids are untouched), and traces only ids, kinds, scores and
sizes (never source text).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import re
from typing import Any

from shared.schemas.cross_meeting import CrossMeetingEvidenceBundle
from shared.schemas.semantic_search import SemanticSearchResult
from shared.utils.deadlines import format_deadline
from shared.utils.question_analysis import (
    DEADLINE,
    DECISION,
    OWNER,
    QuestionAnalysis,
    analyze_question,
    content_terms,
    stem,
)

CHARS_PER_TOKEN = 3.2          # deliberately conservative: JSON framing costs tokens too
UNIT_OVERHEAD_TOKENS = 16
RELEVANCE_FLOOR = 0.2          # of the question's total term weight
TAIL_RATIO = 0.35              # keep only units scoring at least this share of the best
CONTEXT_SCORE_RATIO = 0.5      # a hit this strong also pulls in its neighbouring turns
DUPLICATE_JACCARD = 0.85
# Fixed cost of every answer request besides the evidence: instructions, schema, question and
# framing, and the output reserve (llm/budget_policy.py). The caller derives the evidence budget
# from the real context window as ``context - these - safety margin``.
FIXED_PROMPT_TOKENS = 1500
OUTPUT_RESERVE_TOKENS = 2048
SMALL_SET_UNITS = 12           # a set this small that fits the budget is kept whole
SEMANTIC_PRIOR_WEIGHT = 0.5
_ASSIGNMENT_CUES = re.compile(
    r"\b(please|will|i'll|i will|we'll|assign\w*|owner|own|responsible|can you|take|handle|lead)\b", re.I)
_DATE_CUES = re.compile(
    r"\b(by|before|until|due|deadline|eod|today|tomorrow|monday|tuesday|wednesday|thursday|friday|"
    r"saturday|sunday|jan\w*|feb\w*|mar\w*|apr\w*|may|jun\w*|jul\w*|aug\w*|sep\w*|oct\w*|nov\w*|"
    r"dec\w*)\b|\b\d{1,2}(:\d{2})?\s?(am|pm)\b|\b\d{4}-\d{2}-\d{2}\b", re.I)


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / CHARS_PER_TOKEN) + UNIT_OVERHEAD_TOKENS


@dataclass(frozen=True)
class _Unit:
    key: str
    record_id: str
    kind: str                    # meeting | task | decision | insight | transcript
    meeting: str
    text: str
    stems: frozenset[str]
    order: int
    line: int | None = None
    revision: str | None = None
    speaker: str | None = None
    semantic: float = 0.0
    has_assignee: bool = False
    has_due: bool = False


@dataclass
class EvidenceSelection:
    bundle: CrossMeetingEvidenceBundle
    candidates: int
    selected: int
    omitted: int
    estimated_tokens: int
    top_score: float
    relevant: bool
    trace: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


def _tokens_of(text: str) -> frozenset[str]:
    return frozenset(stem(word) for word in re.findall(r"[A-Za-z0-9][A-Za-z0-9'’\-]*", text) if len(word) > 1)


def _task_text(task) -> str:
    parts = [task.title]
    if task.description:
        parts.append(task.description)
    if task.assignee_name:
        label = "assigned to" if task.assignee_source == "owner" else "suggested assignee (unverified)"
        parts.append(f"{label} {task.assignee_name}")
    if task.due_at is not None:
        parts.append("due " + format_deadline(task.due_at, task.meeting_timezone))
    return ". ".join(parts)


def _units(evidence: CrossMeetingEvidenceBundle) -> list[_Unit]:
    units: list[_Unit] = []
    order = 0

    def add(**kwargs: Any) -> None:
        nonlocal order
        units.append(_Unit(order=order, stems=_tokens_of(kwargs["text"]), **kwargs))
        order += 1

    structured = evidence.structured
    for item in structured.meetings.items:
        text = " ".join(filter(None, (item.title, item.description)))
        add(key=str(item.id), record_id=str(item.id), kind="meeting", meeting=str(item.id), text=text)
    for item in structured.tasks.items:
        add(key=str(item.id), record_id=str(item.id), kind="task", meeting=str(item.meeting_id),
            text=_task_text(item), has_assignee=bool(item.assignee_name), has_due=item.due_at is not None)
    for item in structured.decisions.items:
        text = " ".join(filter(None, (item.statement, item.context)))
        add(key=str(item.id), record_id=str(item.id), kind="decision", meeting=str(item.meeting_id), text=text)
    for item in structured.insights.items:
        add(key=str(item.id), record_id=str(item.id), kind="insight", meeting=str(item.meeting_id),
            text=f"{item.title}. {item.description}")

    scores = [result.score for result in evidence.semantic.results]
    low, high = (min(scores), max(scores)) if scores else (0.0, 0.0)
    for result in evidence.semantic.results:
        prior = 1.0 if high == low else (result.score - low) / (high - low)
        lines = result.text.split("\n")
        segments = result.source_segments
        aligned = len(lines) == len(segments)
        for index, line in enumerate(lines):
            if not line.strip():
                continue
            speaker = segments[index].speaker if aligned else None
            add(key=f"{result.chunk_id}#{index}", record_id=str(result.chunk_id), kind="transcript",
                meeting=str(result.meeting_id), text=line.strip(), line=index, speaker=speaker, semantic=prior,
                revision=str(result.transcript_id))
    return units


def _score_all(units: list[_Unit], analysis: QuestionAnalysis) -> dict[str, float]:
    terms = [stem(term) for term in analysis.terms]
    n = max(len(units), 1)
    idf = {
        term: math.log(1 + n / (1 + sum(1 for unit in units if term in unit.stems)))
        for term in terms
    }
    total = sum(idf.values())
    scores: dict[str, float] = {}
    for unit in units:
        lexical = (sum(weight for term, weight in idf.items() if term in unit.stems) / total) if total else 0.0
        lowered = unit.text.lower()
        bonus = 0.0
        bonus += min(0.5, 0.25 * sum(1 for name in analysis.names if name.lower() in lowered))
        bonus += 0.4 * sum(1 for phrase in analysis.phrases if phrase.lower() in lowered)
        if OWNER in analysis.intents:
            if unit.kind == "task" and unit.has_assignee:
                bonus += 0.15
            elif unit.kind == "transcript" and _ASSIGNMENT_CUES.search(unit.text):
                bonus += 0.1
        if DEADLINE in analysis.intents:
            if unit.kind == "task" and unit.has_due:
                bonus += 0.1
            elif unit.kind == "transcript" and _DATE_CUES.search(unit.text):
                bonus += 0.1
        kind_match = (
            (DECISION in analysis.intents and unit.kind == "decision")
            or (analysis.task_focus and unit.kind == "task")
        )
        if kind_match:
            # Asking about decisions or tasks makes those records relevant by kind.
            bonus += 0.3
        # Bonuses only help a unit that already shares the question's topic (or came
        # from semantic retrieval, or matches the asked-for record kind): a cue word
        # alone is never relevance.
        relevant_base = lexical > 0 or unit.semantic > 0 or kind_match
        scores[unit.key] = min(1.5, lexical + (bonus if relevant_base else 0.0) + SEMANTIC_PRIOR_WEIGHT * unit.semantic)
    return scores


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def rank_tasks(
    evidence: CrossMeetingEvidenceBundle, analysis: QuestionAnalysis
) -> list[tuple[Any, float, float]]:
    """Tasks ranked by match: ``(task, score, coverage)``.

    ``coverage`` is the share of the question's topic words that the task's own
    title, description, assignee and due text contain (not transcript context).
    """
    units = _units(evidence)
    scores = _score_all(units, analysis)
    by_id = {str(task.id): task for task in evidence.structured.tasks.items}
    terms = [stem(term) for term in analysis.terms]
    ranked = []
    for unit in units:
        if unit.kind != "task":
            continue
        coverage = (sum(1 for term in terms if term in unit.stems) / len(terms)) if terms else 0.0
        ranked.append((by_id[unit.key], scores[unit.key], coverage))
    return sorted(ranked, key=lambda item: -item[1])


def select_evidence(
    question: str,
    evidence: CrossMeetingEvidenceBundle,
    *,
    budget_tokens: int,
    analysis: QuestionAnalysis | None = None,
    pinned_record_ids: frozenset[str] = frozenset(),
) -> EvidenceSelection:
    """Pick the few units worth reading and return a reduced evidence bundle.

    ``pinned_record_ids`` are records the question is *about* (for example the tasks that are
    overdue): they are taken first, best score first, within the same budget.
    """
    analysis = analysis or analyze_question(question)
    units = _units(evidence)
    if not units:
        return EvidenceSelection(evidence, 0, 0, 0, 0, 0.0, False)
    scores = _score_all(units, analysis)
    ranked = sorted(units, key=lambda unit: (-scores[unit.key], unit.order))
    top = scores[ranked[0].key]
    has_topic = bool(analysis.terms or analysis.names or analysis.phrases)
    relevant = top >= RELEVANCE_FLOOR or not has_topic
    cutoff = max(RELEVANCE_FLOOR, TAIL_RATIO * top) if has_topic else 0.0

    chosen: dict[str, _Unit] = {}
    reasons: dict[str, str] = {}
    spent = 0
    if len(units) <= SMALL_SET_UNITS:
        # Trimming a handful of units saves almost nothing and risks the one that matters.
        whole = sum(estimate_tokens(f"{u.speaker}: {u.text}" if u.speaker else u.text) for u in units)
        if whole <= budget_tokens:
            chosen = {unit.key: unit for unit in units}
            reasons = {unit.key: "small_set" for unit in units}
            spent = whole

    def cost(unit: _Unit) -> int:
        return estimate_tokens(f"{unit.speaker}: {unit.text}" if unit.speaker else unit.text)

    def try_add(unit: _Unit) -> bool:
        nonlocal spent
        if unit.key in chosen:
            return True
        price = cost(unit)
        if spent + price > budget_tokens:
            reasons.setdefault(unit.key, "over_budget")
            return False
        for other in chosen.values():
            if other.kind == unit.kind and other.meeting == unit.meeting and _jaccard(other.stems, unit.stems) >= DUPLICATE_JACCARD:
                reasons.setdefault(unit.key, "duplicate")
                return False
        chosen[unit.key] = unit
        reasons[unit.key] = "selected"
        spent += price
        return True

    kept_whole = bool(chosen)  # small set already taken in full: nothing left to rank
    for unit in () if kept_whole else ranked:
        if unit.record_id in pinned_record_ids and unit.line is None and try_add(unit):
            reasons[unit.key] = "pinned"
    # Coverage first: the best qualifying unit of every meeting.
    covered: set[str] = set()
    for unit in () if kept_whole else ranked:
        if scores[unit.key] < cutoff and has_topic:
            break
        if unit.meeting not in covered and try_add(unit):
            covered.add(unit.meeting)
    # Then the strongest remaining units while they are still clearly relevant.
    for unit in () if kept_whole else ranked:
        if scores[unit.key] < cutoff and has_topic:
            break
        try_add(unit)
    # Neighbouring turns qualify a strong hit (a request and its deadline are often adjacent).
    by_chunk: dict[tuple[str, int], _Unit] = {
        (unit.record_id, unit.line): unit for unit in units if unit.line is not None
    }
    for unit in list(chosen.values()):
        if unit.line is None or scores[unit.key] < CONTEXT_SCORE_RATIO * top:
            continue
        for neighbour in (unit.line - 1, unit.line + 1):
            candidate = by_chunk.get((unit.record_id, neighbour))
            if candidate is not None and candidate.key not in chosen and try_add(candidate):
                reasons[candidate.key] = "context"

    reduced = _reduce(evidence, chosen)
    omitted = len(units) - len(chosen)
    def why(unit: _Unit) -> str:
        if unit.key in chosen:
            return reasons.get(unit.key, "selected")
        if unit.key in reasons:
            return reasons[unit.key]
        return "below_cutoff" if has_topic and scores[unit.key] < cutoff else "not_reached"

    # Ids, kinds, scores, sizes and reasons only. ``meeting`` and ``revision`` (the transcript id of
    # a chunk) are identifiers already in the caller's own request; no source text is ever included.
    trace = [
        {"id": unit.key, "kind": unit.kind, "score": round(scores[unit.key], 3), "tokens": cost(unit),
         "selected": unit.key in chosen, "reason": why(unit), "meeting": unit.meeting,
         "revision": unit.revision}
        for unit in ranked[:60]
    ]
    omitted_by_reason: dict[str, int] = {}
    for unit in units:
        if unit.key not in chosen:
            omitted_by_reason[why(unit)] = omitted_by_reason.get(why(unit), 0) + 1
    summary = {
        "budget_tokens": budget_tokens, "evidence_tokens": spent,
        "fixed_prompt_tokens": FIXED_PROMPT_TOKENS, "output_reserve_tokens": OUTPUT_RESERVE_TOKENS,
        "omitted_by_reason": omitted_by_reason, "relevant": relevant,
        "abstention_reason": None if relevant else "no_topic_match_in_candidates",
    }
    return EvidenceSelection(
        bundle=reduced, candidates=len(units), selected=len(chosen), omitted=omitted,
        estimated_tokens=spent, top_score=round(top, 3), relevant=relevant, trace=trace, summary=summary,
    )


def _reduce(evidence: CrossMeetingEvidenceBundle, chosen: dict[str, _Unit]) -> CrossMeetingEvidenceBundle:
    structured = evidence.structured
    keep = {key for key, unit in chosen.items() if unit.line is None}

    def page(source):
        return source.model_copy(update={"items": [item for item in source.items if str(item.id) in keep]})

    new_structured = structured.model_copy(update={
        "meetings": page(structured.meetings), "tasks": page(structured.tasks),
        "decisions": page(structured.decisions), "insights": page(structured.insights),
    })
    results: list[SemanticSearchResult] = []
    lines_by_chunk: dict[str, list[_Unit]] = {}
    for unit in chosen.values():
        if unit.line is not None:
            lines_by_chunk.setdefault(unit.record_id, []).append(unit)
    for result in evidence.semantic.results:
        picked = sorted(lines_by_chunk.get(str(result.chunk_id), []), key=lambda unit: unit.line or 0)
        if not picked:
            continue
        rendered: list[str] = []
        previous: int | None = None
        for unit in picked:
            if previous is not None and (unit.line or 0) > previous + 1:
                rendered.append("…")
            rendered.append(f"{unit.speaker}: {unit.text}" if unit.speaker else unit.text)
            previous = unit.line
        results.append(result.model_copy(update={"text": "\n".join(rendered)}))
    return CrossMeetingEvidenceBundle(
        structured=new_structured, semantic=evidence.semantic.model_copy(update={"results": results})
    )


__all__ = [
    "FIXED_PROMPT_TOKENS",
    "OUTPUT_RESERVE_TOKENS",
    "EvidenceSelection",
    "RELEVANCE_FLOOR",
    "estimate_tokens",
    "rank_tasks",
    "select_evidence",
]
