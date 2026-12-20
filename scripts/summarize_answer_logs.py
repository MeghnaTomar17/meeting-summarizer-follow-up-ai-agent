"""Summarize answer-path log lines into a comparison table (no model, no network).

Usage:
  python scripts/summarize_answer_logs.py <log.txt> [<log2.txt> ...]

It reads the `key=value` fields the services already log (`answer_input_tokens`,
`answer_prompt_eval_ms`, `answer_chat_ms`, `answer_service_ms`, `answer_gateway_ms`,
`answer_selection ...`) and prints, per file, the sample count and p50/p95/max of each
numeric field plus how many requests ended in a model abstention, an application
abstention, a task-fact or aggregate answer. Percentiles are only meaningful with enough
samples; the sample count is always printed. It never prints transcript text.
"""

from __future__ import annotations

from collections import defaultdict
import math
import re
import sys
from pathlib import Path

FIELDS = (
    "answer_input_tokens", "answer_preflight_ms", "answer_chat_ms", "answer_prompt_eval_ms",
    "answer_eval_ms", "answer_service_ms", "answer_gateway_ms", "candidates", "selected",
    "omitted", "est_tokens", "answer_selection_ms", "answer_retrieval_ms", "answer_slot_ms",
)
EVENTS = ("answer_model_abstention", "answer_application_abstention", "answer_task_fact",
          "answer_aggregate", "answer_scope_violation", "answer_invalid_citation",
          "answer_invalid_generation", "answer_missing_evidence")
_PAIR = re.compile(r"\b([a-z_]+)=(-?\d+(?:\.\d+)?)\b")


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    rank = max(1, math.ceil(q * len(ordered)))
    return ordered[rank - 1]


def summarize(text: str) -> dict[str, object]:
    numbers: dict[str, list[float]] = defaultdict(list)
    events: dict[str, int] = defaultdict(int)
    for line in text.splitlines():
        for name, value in _PAIR.findall(line):
            if name in FIELDS:
                numbers[name].append(float(value))
        for event in EVENTS:
            if re.search(rf"\b{event}\b", line):
                events[event] += 1
    return {"numbers": dict(numbers), "events": dict(events)}


def render(name: str, summary: dict[str, object]) -> str:
    lines = [f"== {name}"]
    numbers: dict[str, list[float]] = summary["numbers"]  # type: ignore[assignment]
    lines.append(f"{'field':26} {'n':>4} {'p50':>10} {'p95':>10} {'max':>10}")
    for field in FIELDS:
        values = numbers.get(field)
        if values:
            lines.append(f"{field:26} {len(values):>4} {percentile(values, .5):>10.0f} "
                         f"{percentile(values, .95):>10.0f} {max(values):>10.0f}")
    events: dict[str, int] = summary["events"]  # type: ignore[assignment]
    for event in EVENTS:
        if events.get(event):
            lines.append(f"{event}: {events[event]}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    for path in argv:
        print(render(Path(path).name, summarize(Path(path).read_text(encoding="utf-8", errors="replace"))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
