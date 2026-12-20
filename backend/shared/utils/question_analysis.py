"""Conservative, deterministic analysis of a meeting question.

Used by the Gateway to turn an explicit exact-data question into *typed* filters,
and by the AI Service to rank evidence. It never produces SQL, never calls a
model, and when it is unsure it returns nothing: unknown intent simply means the
question follows the normal semantic path.

Every result is an allowlisted, typed value (a ``date``, a boolean, an intent
label). Raw question text is never interpolated into any query.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import re

from shared.utils.deadlines import parse_deadline_text

OWNER = "owner"
DEADLINE = "deadline"
STATUS = "status"
LIST = "list"
COUNT = "count"
COMPARE = "compare"
UNASSIGNED = "unassigned"
DECISION = "decision"

_INTENT_PATTERNS: dict[str, re.Pattern[str]] = {
    OWNER: re.compile(
        r"\bwho\b|\bresponsib\w*|\bowners?\b|\bowns?\b|\bassign\w*|\bin charge\b|\baccountable\b",
        re.I),
    DEADLINE: re.compile(
        r"\bdeadlines?\b|\bdue\b|\bby when\b|\bwhen (?:is|are|was|must|should|will|does|do)\b", re.I),
    STATUS: re.compile(
        r"\bstatus\b|\bdone\b|\bcompleted?\b|\bopen\b|\bpending\b|\bprogress\b|\bblocked\b|\bresolved\b",
        re.I),
    LIST: re.compile(r"\ball\b|\bevery\b|\beach\b|\blist\b|\bwhich\b|\bshow\b|\benumerate\b", re.I),
    COUNT: re.compile(r"\bhow many\b|\bnumber of\b|\bcount\b", re.I),
    COMPARE: re.compile(r"\bcompar\w*|\bversus\b|\bvs\.?\b|\bdifferen\w*", re.I),
    UNASSIGNED: re.compile(
        r"\bunassigned\b|\bno owners?\b|\bwithout (?:an? )?(?:owner|assignee)\b|\bnobody\b|\bno one\b"
        r"|\bnot assigned\b|\bownerless\b", re.I),
    DECISION: re.compile(r"\bdecisions?\b|\bdecid\w+|\bagreed?\b", re.I),
}
_TASK_NOUN = re.compile(r"\btasks?\b|\baction items?\b|\bto-?dos?\b|\bwork items?\b|\bdeliverables?\b", re.I)
_DUE_WORD = re.compile(r"\bdue\b|\bdeadlines?\b", re.I)

# Words that carry the question's grammar or intent, not its topic.
_STOPWORDS = frozenset("""
a an the and or but if of to in on at by for from with about into over under as is are was were be
been being do does did doing has have had having will would shall should can could may might must
what when where why who whom which how that this these those there here it its it's they them their
we our us you your i me my he she his her not no yes any all some each every more most other such
than then so too very just also only own same both few many much per via vs versus
please tell give show list name state say said says mention mentioned discuss discussed regarding
meeting meetings task tasks item items action responsible owner owners owns own assigned assign
assignee deadline deadlines due decision decisions decide decided status confirmed confirm
""".split())
_SUFFIXES = ("ations", "ation", "ings", "ing", "edly", "ied", "ies", "ed", "es", "s")
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’\-]*")
_QUOTED = re.compile(r"[\"“”']([^\"“”']{3,80})[\"“”']")


def stem(word: str) -> str:
    """A light, deterministic stem so 'webhooks', 'fixing' and 'fixes' meet their roots."""
    word = word.lower().strip("'’-")
    if word.endswith(("'s", "’s")):
        word = word[:-2]
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            root = word[: -len(suffix)]
            return root + "y" if suffix in ("ied", "ies") else root
    return word


def content_terms(text: str) -> list[str]:
    """Distinct stemmed topic words in order of first appearance."""
    seen: dict[str, None] = {}
    for token in _WORD.findall(text):
        lowered = token.lower()
        if lowered in _STOPWORDS or len(lowered) < 2:
            continue
        seen.setdefault(stem(lowered), None)
    return list(seen)


@dataclass(frozen=True)
class QuestionAnalysis:
    terms: tuple[str, ...]
    names: tuple[str, ...]
    phrases: tuple[str, ...]
    intents: frozenset[str]
    task_focus: bool
    due_on: date | None = None
    unassigned_only: bool = False
    notes: tuple[str, ...] = field(default_factory=tuple)


def analyze_question(question: str, *, today: date | None = None) -> QuestionAnalysis:
    text = " ".join(question.split())
    intents = {name for name, pattern in _INTENT_PATTERNS.items() if pattern.search(text)}
    task_focus = bool(_TASK_NOUN.search(text))
    words = _WORD.findall(text)
    names = tuple(dict.fromkeys(
        word for index, word in enumerate(words)
        if index > 0 and word[0].isupper() and word.lower() not in _STOPWORDS and len(word) > 1
    ))
    phrases = tuple(dict.fromkeys(match.strip() for match in _QUOTED.findall(text)))

    due_on: date | None = None
    if today is not None and _DUE_WORD.search(text) and (task_focus or LIST in intents or COUNT in intents):
        parsed = parse_deadline_text(text, reference_date=today)
        if parsed is not None:
            due_on = parsed[0]
    unassigned_only = UNASSIGNED in intents and (task_focus or LIST in intents or COUNT in intents)
    return QuestionAnalysis(
        terms=tuple(content_terms(text)),
        names=names,
        phrases=phrases,
        intents=frozenset(intents),
        task_focus=task_focus,
        due_on=due_on,
        unassigned_only=unassigned_only,
    )


__all__ = [
    "COMPARE", "COUNT", "DEADLINE", "DECISION", "LIST", "OWNER", "STATUS", "UNASSIGNED",
    "QuestionAnalysis", "analyze_question", "content_terms", "stem",
]
