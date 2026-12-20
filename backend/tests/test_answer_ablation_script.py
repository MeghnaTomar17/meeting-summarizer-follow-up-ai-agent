"""The ablation script runs end to end offline and reports the expected shape."""

from __future__ import annotations

import asyncio
import importlib.util
import unittest
from pathlib import Path

PATH = Path(__file__).resolve().parents[2] / "scripts" / "answer_ablation.py"
spec = importlib.util.spec_from_file_location("answer_ablation", PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class AblationDryRunTests(unittest.TestCase):
    def test_fake_provider_dry_run_reports_all_six_variants_with_a_large_reduction(self) -> None:
        rows = asyncio.run(module.run("fake", 1, 3500, module.QUESTION))
        by_variant = {row["variant"]: row for row in rows}
        self.assertEqual(len(rows), 6)
        baseline = by_variant["1 baseline (all candidates)"]["est_input_tokens"]
        engine = by_variant["4 engine selection"]["est_input_tokens"]
        self.assertEqual(by_variant["4b engine + compact rules"]["evidence_ids"], by_variant["4 engine selection"]["evidence_ids"])
        self.assertGreater(baseline, 5000)
        self.assertLessEqual(engine, 0.4 * baseline)
        for row in rows:
            self.assertIsNone(row["error"], row["variant"])
            self.assertFalse(row["abstained"])
        self.assertIn("variant", module.render(rows))

    def test_it_refuses_unknown_providers_and_never_prints_evidence_text(self) -> None:
        with self.assertRaises(SystemExit):
            module.main(["--provider", "openai"])
        rows = asyncio.run(module.run("fake", 1, 3500, module.QUESTION))
        text = module.render(rows)
        for secret in ("idempotency protection", "WhatsApp", "release blocker"):
            self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
