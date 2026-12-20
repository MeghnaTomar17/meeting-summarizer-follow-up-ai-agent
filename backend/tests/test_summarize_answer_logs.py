"""The log summarizer used for before/after answer comparisons."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

PATH = Path(__file__).resolve().parents[2] / "scripts" / "summarize_answer_logs.py"
spec = importlib.util.spec_from_file_location("summarize_answer_logs", PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

SAMPLE = """
INFO answer_preflight_ms=5828 answer_input_tokens=7700
INFO answer_chat_ms=113360
INFO answer_model_abstention
INFO answer_service_ms=119203
INFO answer_gateway_ms=122531
INFO answer_selection candidates=71 selected=6 omitted=65 est_tokens=323 top_score=1.27
INFO answer_input_tokens=640 answer_chat_ms=9000
INFO answer_task_fact score=0.91 coverage=1.00
INFO answer_aggregate tasks=3 shown=3
secret transcript text priya@example.com must never be echoed
"""


class SummarizerTests(unittest.TestCase):
    def test_extracts_numeric_fields_and_event_counts(self) -> None:
        summary = module.summarize(SAMPLE)
        self.assertEqual(sorted(summary["numbers"]["answer_input_tokens"]), [640.0, 7700.0])
        self.assertEqual(summary["numbers"]["selected"], [6.0])
        self.assertEqual(summary["events"]["answer_model_abstention"], 1)
        self.assertEqual(summary["events"]["answer_task_fact"], 1)
        self.assertEqual(summary["events"]["answer_aggregate"], 1)

    def test_percentiles_are_nearest_rank_and_report_sample_counts(self) -> None:
        self.assertEqual(module.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], .5), 5)
        self.assertEqual(module.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], .95), 10)
        self.assertEqual(module.percentile([7], .95), 7)
        report = module.render("x", module.summarize(SAMPLE))
        self.assertIn("answer_input_tokens", report)
        self.assertRegex(report, r"answer_input_tokens\s+2\s")

    def test_never_echoes_log_text(self) -> None:
        report = module.render("x", module.summarize(SAMPLE))
        self.assertNotIn("priya@example.com", report)
        self.assertNotIn("secret", report)

    def test_empty_input_is_handled(self) -> None:
        self.assertEqual(module.summarize("")["numbers"], {})
        self.assertIn("== x", module.render("x", module.summarize("")))


if __name__ == "__main__":
    unittest.main()
