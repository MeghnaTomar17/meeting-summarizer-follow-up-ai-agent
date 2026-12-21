"""Conservative, source-local associations for explicit factual questions.

These checks do not infer facts from similarity scores. A contextual task match
requires an adjacent, explicitly linked turn containing the recorded task's
title. Event and target answers quote the original turn, not generated values.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from shared.utils.question_analysis import content_terms, stem


def terms(text: str) -> set[str]:
    return set(content_terms(text))


_LINK = re.compile(r"^\s*(?:that|this|these|those)\b|\b(?:this|that)\s+(?:issue|problem|failure|defect)\b", re.I)


def contextual_task_matches(evidence, analysis):
    """Match a task title to a linked preceding turn in the *same* transcript.

    No synonyms or cross-meeting lexical union. Both turns must be adjacent
    indexed segments; at least two topic terms must be on the problem turn,
    and the assignment turn must share a topic term and the full task title.
    Multiple distinct matching tasks are deliberately left ambiguous.
    """
    subject = set(analysis.terms)
    if len(subject) < 3:
        return []
    matches = {}
    for chunk in evidence.semantic.results:
        lines = chunk.text.splitlines()
        segments = chunk.source_segments
        if len(lines) != len(segments):
            continue
        for i in range(1, len(lines)):
            if segments[i].index != segments[i - 1].index + 1 or not _LINK.search(lines[i]):
                continue
            if not (_ASSIGN.search(lines[i]) or (segments[i].speaker and _SELF_ASSIGN.search(lines[i]))):
                continue
            before, current = terms(lines[i - 1]), terms(lines[i])
            if len(subject & before) < 2 or not subject & current or not subject <= before | current:
                continue
            for task in evidence.structured.tasks.items:
                title = terms(task.title)
                if task.meeting_id == chunk.meeting_id and len(title) >= 3 and title <= current:
                    matches.setdefault(task.id, (task, str(chunk.chunk_id)))
    return list(matches.values())


@dataclass(frozen=True)
class Passage:
    source_id: str
    meeting_id: str
    text: str


def _passages(evidence, subject: set[str], predicate):
    """Use a meeting title only as context, never as the actual fact.

    At least one topic word must occur in the fact-bearing turn itself. Equal
    overlapping chunks are deduplicated within a meeting; competing facts remain.
    """
    titles = {m.id: terms(m.title) for m in evidence.structured.meetings.items}
    candidates = {}
    if not subject:
        return []
    for chunk in evidence.semantic.results:
        for raw in chunk.text.splitlines():
            line = raw.strip()
            local = terms(line)
            if (line and not line.endswith("?") and subject & local
                    and subject <= local | titles.get(chunk.meeting_id, set()) and predicate(line)):
                key = (chunk.meeting_id, " ".join(line.casefold().split()))
                candidates.setdefault(key, Passage(str(chunk.chunk_id), str(chunk.meeting_id), line))
    return list(candidates.values())


# Narrow explicit event-start question; do not reinterpret arbitrary "when"
# questions, historical events, or arbitrary compound constraints as this shape.
_EVENT = re.compile(
    r"^when\s+(?:will|does)\s+(?:the\s+)?(.+?)\s+(?:begin|start|commence)"
    r"(?:\s*,?\s+and\s+how many\s+([a-z][\w-]*)\s+will\s+(?:participate|attend|join))?\s*\??$", re.I,
)
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
          r"aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_DATE_TEXT = rf"\b(?:\d{{4}}-\d{{2}}-\d{{2}}|{_MONTH}\s+\d{{1,2}}|\d{{1,2}}\s+{_MONTH})\b"
_DATE = re.compile(_DATE_TEXT, re.I)


def event_start_passages(question, evidence):
    """Return None for other question shapes, otherwise direct event-date turns.

    The optional count is checked on the same turn; if absent, the caller
    explicitly marks that part unsupported rather than silently omitting it.
    """
    match = _EVENT.fullmatch(question.strip())
    if not match:
        return None
    topic, noun = match.groups()
    subject = terms(topic)
    if not subject:
        return None
    # A generic meeting title may qualify a topic, but the event's final noun
    # must occur on the dated turn itself, not merely somewhere in the meeting.
    anchor = content_terms(topic)[-1]
    # The start predicate and date must belong to the event itself, not to a
    # later sentence in the same turn or to a different named event.
    start_date = re.compile(r"\b(\w+)\s+(?:will\s+)?(?:starts?|begins?|commences?)\s+(?:on\s+)?" + _DATE_TEXT, re.I)
    candidates = _passages(evidence, subject, lambda line: any(
        stem(hit.group(1)) == anchor for hit in start_date.finditer(line)
    ))
    count_pattern = re.compile(r"\b\d+\s+" + re.escape(noun) + r"\b", re.I) if noun else None
    return candidates, count_pattern


_ASSIGN = re.compile(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?,\s+please\b")
_SELF_ASSIGN = re.compile(r"\bI\s+(?:will|shall|am responsible for)\b", re.I)
_DEADLINE_DATE = re.compile(r"\b(?:by|due(?:\s+on)?|deadline(?:\s+is)?|before)\s+" + _DATE_TEXT, re.I)


def compound_task_turn(evidence, analysis):
    """Find a direct, attributed task turn when the canonical facts are absent.

    A bare person name or deadline from a separate topic is never enough. Only
    one complete subject-bearing turn is eligible; report missing fields rather
    than splicing facts from disparate records. The result is historical text,
    not a claim that the transcript overrides a current task assignment.
    """
    subject = set(analysis.terms)
    if not subject:
        return None
    candidates = {}
    for chunk in evidence.semantic.results:
        lines = chunk.text.splitlines()
        aligned = len(lines) == len(chunk.source_segments)
        for i, raw in enumerate(lines):
            line = raw.strip()
            speaker = chunk.source_segments[i].speaker if aligned else None
            for sentence in re.split(r"(?<=[.!?])\s+", line):
                if not sentence or sentence.endswith("?") or not subject <= terms(sentence):
                    continue
                owner = bool(_ASSIGN.search(sentence) or (speaker and _SELF_ASSIGN.search(sentence)))
                deadline = bool(_DEADLINE_DATE.search(sentence) and len(_DATE.findall(sentence)) == 1)
                if owner or deadline:
                    # Preserve qualifiers in the remaining turn, even though
                    # the association itself was established in one sentence.
                    text = f"{speaker}: {line}" if speaker else line
                    key = (chunk.meeting_id, text.casefold())
                    candidates.setdefault(key, (str(chunk.chunk_id), text, owner, deadline))
    return next(iter(candidates.values())) if len(candidates) == 1 else None


_TARGET_COMPARE = re.compile(
    r"^compare\s+(?:the\s+)?((?:[\w-]+\s+){0,4})targets?\s+(?:for|of|between)\s+"
    r"(.+?)\s+(?:and|with|versus|vs\.?)\s+([^?]+)\??$", re.I,
)
_TARGET_CUE = re.compile(r"\b(?:target|goal|aim|objective)s?\b", re.I)
_CHANGE_CUE = re.compile(r"\b(?:reduc\w*|increas\w*|improv\w*|decreas\w*|cut\w*|lower\w*|rais\w*)\b", re.I)


def target_comparison_passages(question, evidence):
    """Two explicit target subjects, with separate numeric source turns."""
    match = _TARGET_COMPARE.fullmatch(question.strip())
    if not match:
        return None
    result = []
    metric, *topics = match.groups()
    for topic in topics:
        subject = content_terms(topic)
        if not subject:
            return None
        candidates = _passages(evidence, set(subject), lambda line: (
            subject[-1] in terms(line) and _TARGET_CUE.search(line) and re.search(r"\d", line)
            and (not _CHANGE_CUE.search(metric) or _CHANGE_CUE.search(line))
        ))
        result.append((topic.strip().rstrip(".!?"), candidates))
    return result
