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

from shared.utils import deadlines as _dates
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
    LIST: re.compile(r"\ball\b|\bevery\b|\beach\b|\blist\b|\bwhich\b|\bshow\b|\benumerate\b|\bwhat (?:are|were)\b", re.I),
    COUNT: re.compile(r"\bhow many\b|\bnumber of\b|\bcount\b", re.I),
    COMPARE: re.compile(r"\bcompar\w*|\bversus\b|\bvs\.?\b|\bdifferen\w*", re.I),
    UNASSIGNED: re.compile(
        r"\bunassigned\b|\bno owners?\b|\bwithout (?:an? )?(?:owner|assignee)\b|\bnobody\b|\bno one\b"
        r"|\bnot assigned\b|\bownerless\b", re.I),
    DECISION: re.compile(r"\bdecisions?\b|\bdecid\w+|\bagreed?\b", re.I),
}
# Allowlisted status words -> enum values. "overdue" is handled by its own typed filter.
_STATUS_WORDS = (
    # "not done" is deliberately absent: it would also cover cancelled work and is blocked as a negation.
    (re.compile(r"\b(?:open|pending|unresolved|outstanding|still open|in progress)\b", re.I),
     ("open", "in_progress")),
    (re.compile(r"\b(?:done|completed?|finished|closed)\b", re.I), ("done",)),
    (re.compile(r"\b(?:cancell?ed)\b", re.I), ("cancelled",)),
)
_NAME = r"[A-Z][A-Za-z'’\-]{1,40}(?:\s+[A-Z][A-Za-z'’\-]{1,40})?"
# "assigned to Priya", "owned by Priya Mehta", "Priya's tasks", "what does Priya own".
_ASSIGNEE_PATTERNS = (
    re.compile(rf"\b(?:assigned to|owned by|belong(?:s|ing)? to|for)\s+({_NAME})"),
    re.compile(rf"({_NAME})['’]s\s+(?:open |pending |overdue |outstanding )?(?:tasks?|action items?|to-?dos?)\b"),
    re.compile(rf"\b(?:does|is|are)\s+({_NAME})\s+(?:own|assigned|responsible|working on|have)\b"),
)
_NAME_NOT_PEOPLE = frozenset({"The", "This", "That", "These", "Those", "All", "Each", "Every", "Any", "Which", "What", "When", "Where", "Who", "How", "List", "Show"})
_TASK_NOUN = re.compile(r"\btasks?\b|\baction items?\b|\bto-?dos?\b|\bwork items?\b|\bdeliverables?\b", re.I)
_DUE_WORD = re.compile(r"\bdue\b|\bdeadlines?\b", re.I)

# Strict forms used before an owner/deadline answer is built from one task record.
_OWNER_QUESTION = re.compile(
    r"\bwho\s+(?:is|are|was|will be|should be)\s+(?:responsible|assigned|accountable|in charge)\b"
    r"|\bwho\s+(?:owns|own)\b|\bwho(?:'s|\s+is)\s+(?:the\s+)?owner\b|\bowner\s+of\b|\bwho\s+has\s+(?:to|been assigned)\b",
    re.I,
)
_DEADLINE_QUESTION = re.compile(r"\bdeadlines?\b|\bdue\s+date\b|\bwhen\s+(?:is|are)\b[^?]*\bdue\b|\bby\s+when\b|\bdue\b", re.I)
# Anything that changes what a typed filter would mean: negation, ranges, comparison, relative time.
_FILTER_BLOCKERS = re.compile(
    r"\b(?:not|never|without|except|excluding|other than|before|after|since|until|between|by|from|within|"
    r"next|last|previous|earlier|later|overdue|late|than|only|least|most)\b|n['’]t\b",
    re.I,
)
# The inferred filters are conjunctive, not a Boolean expression tree. Do not
# erase alternative operators as grammar, even when both operands are recognized.
_DISJUNCTION = re.compile(r"\b(?:or|either|nor)\b|\|\|", re.I)
_CLOCK_QUALIFIER = re.compile(
    r"\d{1,2}:\d{2}\b|\b(?:noon|midnight)\b|\b\d{1,2}\s*[ap]\.?m\b|"
    r"\b\d{3,4}\s*(?:hours?|hrs?|h)\b", re.I,
)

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
currently overall total number count ever yet also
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
    statuses: tuple[str, ...] = ()
    assignee: str | None = None
    owner_question: bool = False
    deadline_question: bool = False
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

    candidates = _typed_filters(text, intents, task_focus, names, today)
    owner_question = bool(_OWNER_QUESTION.search(text))
    deadline_question = bool(_DEADLINE_QUESTION.search(text))
    return QuestionAnalysis(
        terms=tuple(content_terms(text)),
        names=names,
        phrases=phrases,
        intents=frozenset(intents),
        task_focus=task_focus,
        due_on=candidates["due_on"],
        unassigned_only=candidates["unassigned_only"],
        statuses=candidates["statuses"],
        assignee=candidates["assignee"],
        owner_question=owner_question,
        deadline_question=deadline_question,
    )


def _typed_filters(text: str, intents: set[str], task_focus: bool, names: tuple[str, ...], today: date | None) -> dict:
    """Typed filters, but only when *every* part of the question is accounted for.

    A recognised filter plus an unrecognised qualifier ("not done", "before Dec 23",
    "for Atlas", "tomorrow") would silently answer a different, broader question as if it were
    exact. So after blanking out everything the filters explain, any leftover topic word,
    negation, range or comparison word discards all typed filters and the question takes
    the normal semantic path.
    """
    none = {"due_on": None, "unassigned_only": False, "statuses": (), "assignee": None}
    if _DISJUNCTION.search(text):
        return none
    # A clock-qualified deadline cannot be represented by a calendar-day filter,
    # including ambiguous times the deadline parser deliberately discards.
    if _DUE_WORD.search(text) and _CLOCK_QUALIFIER.search(text):
        return none
    aggregate_shape = task_focus and (LIST in intents or COUNT in intents)
    spans: list[tuple[int, int]] = []

    due_on: date | None = None
    if today is not None and _DUE_WORD.search(text) and (task_focus or LIST in intents or COUNT in intents):
        parsed = parse_deadline_text(text, reference_date=today)
        if parsed is not None:
            if parsed[1] is not None:
                return none
            due_on = parsed[0]
            for pattern in (_dates._MONTH_DAY, _dates._DAY_MONTH, _dates._ISO):
                spans.extend(match.span() for match in pattern.finditer(text))
    unassigned_pattern = _INTENT_PATTERNS[UNASSIGNED]
    unassigned_only = UNASSIGNED in intents and (task_focus or LIST in intents or COUNT in intents)
    if unassigned_only:
        spans.extend(match.span() for match in unassigned_pattern.finditer(text))

    statuses: tuple[str, ...] = ()
    if aggregate_shape and not unassigned_only:
        found: list[str] = []
        for pattern, values in _STATUS_WORDS:
            matches = list(pattern.finditer(text))
            if matches:
                found.extend(value for value in values if value not in found)
                spans.extend(match.span() for match in matches)
        statuses = tuple(found)

    assignee: str | None = None
    if task_focus and not unassigned_only:
        matched: dict[str, list[tuple[int, int]]] = {}
        for pattern in _ASSIGNEE_PATTERNS:
            for match in pattern.finditer(text):
                person = " ".join(match.group(1).split())
                if person.split()[0] not in _NAME_NOT_PEOPLE:
                    matched.setdefault(person, []).append(match.span())
        if len(matched) == 1:
            person = next(iter(matched))
            clean = lambda word: re.sub(r"['’]s$", "", word)  # noqa: E731
            known = {clean(part) for part in person.split()}
            others = [name for name in names
                      if clean(name) not in known and stem(clean(name).lower()) not in _MONTH_STEMS]
            if not others:
                assignee = person
                spans.extend(matched[person])

    if due_on is None and not unassigned_only and not statuses and assignee is None:
        return none
    residual = list(text)
    for start, end in spans:
        for index in range(start, end):
            residual[index] = " "
    leftover = "".join(residual)
    if _FILTER_BLOCKERS.search(leftover):
        return none
    # A date span already accounts for its day and year. Any remaining number
    # (e.g. "at 5" or "at 1700") is not explained by the date-only filter.
    if due_on is not None and re.search(r"\d", leftover):
        return none
    for term in content_terms(leftover):
        if not (re.fullmatch(r"\d{1,4}(?:st|nd|rd|th)?", term) or term in _MONTH_STEMS):
            return none
    return {"due_on": due_on, "unassigned_only": unassigned_only, "statuses": statuses, "assignee": assignee}


_MONTH_STEMS = frozenset(stem(name) for name in _dates._MONTHS)


__all__ = [
    "COMPARE", "COUNT", "DEADLINE", "DECISION", "LIST", "OWNER", "STATUS", "UNASSIGNED",
    "QuestionAnalysis", "analyze_question", "content_terms", "stem",
]
