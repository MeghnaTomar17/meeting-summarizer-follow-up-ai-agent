"""Offline checks for the opt-in synthetic Ollama verification harness."""

from __future__ import annotations

import importlib
import hashlib
import asyncio
import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

BACKEND_ROOT = Path(__file__).resolve().parents[1]
AI_ROOT = BACKEND_ROOT / "ai-service"
for root in (BACKEND_ROOT, AI_ROOT):
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

HARNESS = importlib.import_module("scripts.ollama_real_generation_verify")
REAL_ASYNC_CLIENT = HARNESS.httpx.AsyncClient


class OllamaRealGenerationHarnessTests(unittest.TestCase):
    def setUp(self):
        # Different service roots all provide an "app" package. Restore the
        # caller's imports after each harness test during full discovery.
        self.enterContext(patch.object(sys, "path", [str(AI_ROOT), *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        for name in list(sys.modules):
            if name.split(".")[0] in {"app", "llm", "agents", "pipelines"}:
                del sys.modules[name]

    def test_archived_synthetic_outputs_offline(self):
        from shared.schemas.cross_meeting import CrossMeetingQuestionResponse

        root = BACKEND_ROOT.parent / "docs/engineering/evidence"
        _, identity = HARNESS.validate_candidate_artifact(
            root / "ollama-token-parity-llama3.2-3b-ollama-0.40.24.json",
            HARNESS.EXPECTED_PARITY_SHA256,
        )
        archive = root / "task05"
        agent_input, source = HARNESS.build_synthetic_meeting_input()
        cases = HARNESS._build_agent_cases(object(), agent_input)
        outputs = {}
        selected = {
            "142341.json": ("summary", "tasks"),
            "145804-534.json": ("decisions",),
            "150247-028.json": ("follow_ups", "cross_meeting_answer"),
            "c4f41118bbf341cc8473583617d31069.json": ("insights",),
        }
        for line in (archive / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split()
            data = (archive / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
            report = json.loads(data)
            wanted = next((ops for suffix, ops in selected.items() if name.endswith(suffix)), ())
            if not wanted:
                self.assertEqual(report["status"], "failed")
                continue
            self.assertEqual(report["runtime_identity"], identity.as_dict())
            self.assertEqual(report["generation_context_tokens"], 10240)
            if wanted == ("insights",):
                self.assertEqual(report["status"], "passed")
                self.assertEqual(report["errors"], [])
                self.assertEqual(report["targeted_agents"], ["insights"])
                for key in ("agent_results", "runtime_usage", "rendered_request_counts"):
                    self.assertEqual(len(report[key]), 1)
                self.assertEqual(set(report["agent_results"][0]["observed_runtime_context_lengths"]), {10240})
            for op in wanted:
                result = next(a for a in report["agent_results"] if a["operation"] == op)
                usage = next(u for u in report["runtime_usage"] if u["probe"] == op)
                rendered = next(c for c in report["rendered_request_counts"] if c["probe"] == op)
                self.assertIn(10240, result["observed_runtime_context_lengths"])
                self.assertTrue(result["schema_valid"] and result["prompt_count_equal"])
                self.assertEqual(usage["http_status"], 200)
                self.assertFalse(usage["missing_response_fields"])
                self.assertEqual(usage["done_reason"], "stop")
                self.assertEqual(result["done_reason"], "stop")
                self.assertEqual(usage["eval_count"], result["completion_tokens"])
                self.assertEqual(usage["prompt_eval_count"], rendered["counted_tokens"])
                self.assertEqual(result["prompt_tokens_counted"], usage["prompt_eval_count"])
                self.assertEqual(result["runtime_prompt_eval_count"], usage["prompt_eval_count"])
                model = cases[op][0].output_model if op in cases else CrossMeetingQuestionResponse
                outputs[op] = model.model_validate_json(json.dumps(result["output"]))
        HARNESS.validate_meeting_outputs(outputs, source)
        HARNESS.validate_cross_meeting_output(outputs["cross_meeting_answer"], HARNESS.build_cross_meeting_request()[1])

    def test_insight_canary_accepts_recorded_observation(self):
        from agents.insight_agent import InsightAgentOutput

        output = InsightAgentOutput.model_validate_json(json.dumps({"insights": [
            {"category": "observation", "title": "Unresolved Task",
             "description": "A task was assigned to Mira to send release notes to Kai by 2026-12-21, but no email address was provided."},
            {"category": "observation", "title": "Unresolved Question",
             "description": "The group asked whether legal had approved the vendor contract, but the answer was not provided."},
        ]}))
        HARNESS.validate_insight_output(output)

    def test_insight_canary_rejects_missing_or_resolved_approval(self):
        from agents.insight_agent import InsightAgentOutput

        cases = [
            [],
            [{"category": "observation", "title": "Unresolved Task",
              "description": "A task was assigned to Mira to send release notes, but no email address was provided."}],
            [{"category": "observation", "title": "Vendor contract",
              "description": "Legal approved the vendor contract."}],
            [{"category": "unresolved", "title": "Vendor contract",
              "description": "The vendor contract approval is no longer unknown. The answer was provided."}],
            [{"category": "observation", "title": "Vendor contract",
              "description": "Legal discussed the vendor contract. The answer was provided."}],
        ]
        for insights in cases:
            with self.subTest(insights=insights), self.assertRaises(HARNESS.VerificationFailure):
                HARNESS.validate_insight_output(InsightAgentOutput.model_validate_json(json.dumps({"insights": insights})))

    def _valid_outputs(self):
        from agents.decision_agent import DecisionAgentOutput, DecisionCandidate
        from agents.followup_agent import FollowUpAgentOutput, FollowUpDraft, FollowUpRecipient
        from agents.insight_agent import InsightAgentOutput, InsightCandidate
        from agents.summary_agent import SummaryAgentOutput
        from agents.task_agent import TaskAgentOutput, TaskCandidate
        from shared.schemas.meeting_insight import InsightCategory

        return {
            "summary": SummaryAgentOutput(
                content="Mira will send release notes; offline mode stays disabled at launch.",
                key_topics=["release notes", "offline mode"],
            ),
            "tasks": TaskAgentOutput(tasks=[TaskCandidate(
                title="Send release notes",
                assignee_name="Mira",
                due_date=date(2026, 12, 21),
            )]),
            "decisions": DecisionAgentOutput(decisions=[DecisionCandidate(
                statement="Keep offline mode disabled for version one.",
                participants=["Mira", "Jonah"],
            )]),
            "follow_ups": FollowUpAgentOutput(followups=[FollowUpDraft(
                subject="Release notes",
                body_html="<p>Here are the release notes.</p>",
                recipients=[FollowUpRecipient(name="Kai")],
            )]),
            "insights": InsightAgentOutput(insights=[InsightCandidate(
                category=InsightCategory.UNRESOLVED,
                title="Vendor legal approval remains unknown",
                description="The group did not know whether legal approved the vendor contract.",
            )]),
        }

    def test_context_parser_requires_8192_and_unique_bounded_values(self):
        self.assertEqual(HARNESS.parse_contexts("8192,10240,12288"), (8192, 10240, 12288))
        for value in ("10240", "8192,8192", "0,8192", "8192,nope"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                HARNESS.parse_contexts(value)

    def test_only_explicit_loopback_endpoint_is_accepted(self):
        self.assertEqual(HARNESS.validate_local_base_url("http://localhost:11434/"), "http://localhost:11434")
        for value in (
            "https://example.com:11434",
            "http://user:password@localhost:11434",
            "http://localhost:11434/path",
            "http://localhost",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                HARNESS.validate_local_base_url(value)

    def test_safe_usage_keeps_counts_only_and_context_filter_is_model_scoped(self):
        usage = HARNESS.safe_usage({
            "prompt_eval_count": 12,
            "eval_count": 4,
            "eval_duration": 100,
            "message": {"content": "synthetic secret-like body must not be retained"},
        })
        self.assertEqual(usage["prompt_eval_count"], 12)
        self.assertEqual(usage["eval_count"], 4)
        self.assertNotIn("message", usage)
        self.assertEqual(
            HARNESS.extract_context_lengths({"models": [
                {"name": "other", "context_length": 9999},
                {"name": "llama3.2:3b", "context_length": 10240},
            ]}, "llama3.2:3b"),
            (10240,),
        )

    def test_missing_runtime_counts_are_reported_as_specific_diagnostics(self):
        usage = HARNESS.safe_usage({"done": True, "done_reason": "stop"})
        self.assertEqual(
            usage["missing_response_fields"], ["prompt_eval_count", "eval_count"]
        )
        diagnostic = HARNESS.build_context_probe_diagnostic(
            requested_context=8192,
            observed_contexts=(8192,),
            expected_prompt_tokens=7800,
            usage=usage,
            requested_output_limit=256,
            safety_margin_tokens=128,
            failed_assertion="required_runtime_usage_fields_missing",
        )
        self.assertEqual(diagnostic["requested_context_tokens"], 8192)
        self.assertEqual(diagnostic["observed_effective_context_tokens"], [8192])
        self.assertEqual(diagnostic["expected_prompt_tokens"], 7800)
        self.assertIsNone(diagnostic["runtime_prompt_tokens"])
        self.assertIsNone(diagnostic["runtime_completion_tokens"])
        self.assertEqual(diagnostic["missing_response_fields"], ["prompt_eval_count", "eval_count"])
        self.assertEqual(diagnostic["failed_assertion"], "required_runtime_usage_fields_missing")

    def test_context_probe_preflight_rejects_oversize_without_sending(self):
        self.assertEqual(HARNESS.context_probe_action("exceeds_budget"), "expected_budget_rejection")
        self.assertEqual(HARNESS.context_probe_action("within_budget"), "run_probe")
        self.assertEqual(HARNESS.context_probe_action("unverified"), "fail_closed")

    def test_context_candidates_are_classified_independently(self):
        matrix = {
            context: HARNESS.context_probe_action(status)
            for context, status in ((8192, "exceeds_budget"), (10240, "within_budget"), (12288, "within_budget"))
        }
        self.assertEqual(matrix, {
            8192: "expected_budget_rejection",
            10240: "run_probe",
            12288: "run_probe",
        })

    def test_targeted_agent_selection_runs_only_requested_operation(self):
        cases = {name: (object(), object()) for name in ("summary", "tasks", "decisions")}
        selected = HARNESS.select_agent_cases(cases, ["decisions"])
        self.assertEqual(tuple(selected), ("decisions",))
        self.assertIs(selected["decisions"], cases["decisions"])
        self.assertEqual(HARNESS.select_agent_cases(cases, None), cases)

    def test_targeted_decision_cli_mode_is_explicit(self):
        args = HARNESS.build_argument_parser().parse_args([
            "--allow-generation",
            "--base-url", "http://localhost:11434",
            "--evidence-path", "calibration.json",
            "--expected-evidence-sha256", HARNESS.EXPECTED_PARITY_SHA256,
            "--report-path", "decision-report.json",
            "--only-agent", "decisions",
        ])
        self.assertEqual(args.only_agent, ["decisions"])

    def test_response_hook_captures_counts_without_retaining_prompt_or_output(self):
        class FakeTokenizer:
            def count(self, text):
                self.seen = text
                return 3

        async def run():
            tokenizer = FakeTokenizer()
            capture = {"active_probe": "synthetic_probe", "usage": [], "rendered_counts": [], "tokenizer": tokenizer}
            responses = [
                {
                    "done": False,
                    "message": {"content": ""},
                    "_debug_info": {"rendered_template": "synthetic rendered request"},
                },
                {
                    "prompt_eval_count": 3,
                    "eval_count": 2,
                    "done_reason": "stop",
                    "message": {"content": "private generated content"},
                },
            ]

            async def handler(_request):
                return HARNESS.httpx.Response(200, json=responses.pop(0))

            async with HARNESS.httpx.AsyncClient(
                transport=HARNESS.httpx.MockTransport(handler),
                event_hooks={"response": [lambda response: HARNESS.capture_generation_usage(response, capture)]},
            ) as client:
                await client.post("http://localhost:11434/api/chat", json={})
                await client.post("http://localhost:11434/api/chat", json={})
            return capture

        capture = asyncio.run(run())
        self.assertEqual(capture["usage"][0]["prompt_eval_count"], 3)
        self.assertEqual(capture["usage"][0]["eval_count"], 2)
        self.assertEqual(capture["rendered_counts"], [{"probe": "synthetic_probe", "counted_tokens": 3}])
        serialized = json.dumps({"usage": capture["usage"], "rendered_counts": capture["rendered_counts"]})
        self.assertNotIn("private generated content", serialized)
        self.assertNotIn("synthetic rendered request", serialized)

    def test_failed_report_preserves_partial_results_and_is_unsuccessful(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report_path = Path(temp_dir) / "partial.json"
            args = type("Args", (), {
                "report_path": report_path,
                "evidence_path": Path(temp_dir) / "evidence.json",
                "_partial_report": {
                    "status": "running",
                    "_run_started": 1.0,
                    "context_generation_probes": [{"context_tokens": 8192, "status": "passed"}],
                    "errors": [],
                },
                "_execution_stage": "targeted_agent:decisions",
            })()
            def fail_with_private_detail():
                raise RuntimeError("private content must not be copied")
            try:
                fail_with_private_detail()
            except RuntimeError as error:
                saved = HARNESS.preserve_failed_report(args, error)
            # Compare resolved paths: Windows can return the same folder as an 8.3 short name.
            self.assertEqual(saved.resolve(), report_path.resolve())
            payload = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["status"], "failed")
            self.assertEqual(payload["context_generation_probes"][0]["status"], "passed")
            diagnostic = payload["errors"][0]
            self.assertEqual(diagnostic["message"], "Verification failed; see error_type.")
            self.assertEqual(diagnostic["execution_stage"], "targeted_agent:decisions")
            self.assertEqual(diagnostic["source_file"], "backend/tests/test_ollama_real_generation_verify.py")
            self.assertEqual(diagnostic["function"], "fail_with_private_detail")
            self.assertGreater(diagnostic["line"], 0)
            self.assertNotIn("private content", json.dumps(payload))

    def test_mocked_end_to_end_targeted_and_full_harness_paths(self):
        from types import SimpleNamespace
        from llm.token_budget import TokenCount

        class FakeTokenizer:
            def count(self, text):
                return 20

        identity = SimpleNamespace(
            architecture_context_tokens=131072,
            tokenizer_fingerprint=HARNESS.EXPECTED_TOKENIZER_FINGERPRINT,
            as_dict=lambda: {
                "ollama_version": HARNESS.EXPECTED_OLLAMA_VERSION,
                "model": HARNESS.EXPECTED_MODEL,
                "model_digest": HARNESS.EXPECTED_MODEL_DIGEST,
                "tokenizer_fingerprint": HARNESS.EXPECTED_TOKENIZER_FINGERPRINT,
                "architecture_context_tokens": 131072,
            },
        )
        outputs = self._valid_outputs()
        _cross_request, ids = HARNESS.build_cross_meeting_request()
        from shared.schemas.cross_meeting import (
            CrossMeetingCitation, CrossMeetingCitationType, CrossMeetingQuestionResponse,
        )
        cross_output = CrossMeetingQuestionResponse(
            answer="Offline mode stays disabled and vendor approval remains unconfirmed.",
            insufficient_evidence=False,
            citations=[
                CrossMeetingCitation(source_type=CrossMeetingCitationType.DECISION,
                    record_id=ids["decision_id"], meeting_id=ids["first_meeting"],
                    timestamp=datetime(2026, 12, 18, tzinfo=timezone.utc)),
                CrossMeetingCitation(source_type=CrossMeetingCitationType.INSIGHT,
                    record_id=ids["insight_id"], meeting_id=ids["second_meeting"],
                    timestamp=datetime(2026, 12, 18, tzinfo=timezone.utc)),
            ],
        )
        scope_outputs = {
            "summary": outputs["summary"].model_dump(mode="json"),
            "task": outputs["tasks"].model_dump(mode="json"),
            "decision": outputs["decisions"].model_dump(mode="json"),
            "follow_up": outputs["follow_ups"].model_dump(mode="json"),
            "insight": outputs["insights"].model_dump(mode="json"),
            "cross_meeting_answer": {
                "answer": cross_output.answer,
                "insufficient_evidence": cross_output.insufficient_evidence,
                "evidence_ids": [str(item.record_id) for item in cross_output.citations],
            },
        }

        class FakeProvider:
            reached = []
            fail_scopes = set()

            def __init__(self, *, client, **_kwargs):
                self.client = client

            async def generate(self, request):
                FakeProvider.reached.append(request.budget_scope)
                if request.budget_scope in FakeProvider.fail_scopes:
                    error_type = importlib.import_module("llm.errors").ModelProviderUnavailableError
                    raise error_type()
                await self.client.post("http://localhost:11434/api/chat", json={"_debug_render_only": True})
                response = await self.client.post(
                    "http://localhost:11434/api/chat",
                    json={"fixture_output": json.dumps(scope_outputs[request.budget_scope])},
                )
                return importlib.import_module("app.contracts").ModelResponse(
                    content=response.json()["message"]["content"]
                )

            async def aclose(self):
                return None

        class FakeCounter:
            def __init__(self, *_args):
                pass

            async def count_request_tokens_async(self, _metadata, request):
                tokens = 6000 if request.budget_scope == "summary" else 5000 if request.budget_scope == "follow_up" else 300
                return TokenCount(value=tokens, exact=True)

        class FakeMonitor:
            def __init__(self, *_args):
                pass

            async def run(self, operation):
                return await operation(), 0.01, (8192, 10240, 12288)

        def run_mode(temp_dir, only_agent, fail_scopes=()):
            evidence_path = Path(temp_dir) / "candidate.json"
            evidence_path.write_text("mocked by inspect_runtime", encoding="utf-8")
            report_path = Path(temp_dir) / f"{uuid4().hex}-report.json"
            argv = [
                "--allow-generation", "--base-url", "http://localhost:11434",
                "--evidence-path", str(evidence_path),
                "--expected-evidence-sha256", HARNESS.EXPECTED_PARITY_SHA256,
                "--report-path", str(report_path),
            ]
            if only_agent:
                selected = only_agent if isinstance(only_agent, (list, tuple)) else [only_agent]
                for operation in selected:
                    argv.extend(["--only-agent", operation])
            args = HARNESS.build_argument_parser().parse_args(argv)
            FakeProvider.fail_scopes = set(fail_scopes)

            async def response_handler(request):
                body = json.loads(request.content or b"{}")
                if body.get("_debug_render_only"):
                    return HARNESS.httpx.Response(200, json={
                        "done": False, "message": {"content": ""},
                        "_debug_info": {"rendered_template": "synthetic rendered decision request"},
                    })
                return HARNESS.httpx.Response(200, json={
                    "done": True, "model": HARNESS.EXPECTED_MODEL,
                    "message": {"content": body["fixture_output"]},
                    "prompt_eval_count": 20, "eval_count": 10, "done_reason": "stop",
                })

            def client_factory(*, timeout, event_hooks):
                return REAL_ASYNC_CLIENT(
                    timeout=timeout,
                    event_hooks=event_hooks,
                    transport=HARNESS.httpx.MockTransport(response_handler),
                )

            with (
                patch("scripts.ollama_real_generation_verify.inspect_runtime", return_value=(identity, FakeTokenizer(), object())),
                patch("llm.ollama_runtime.OllamaRenderedRequestTokenCounter", FakeCounter),
                patch("llm.ollama_client.OllamaModelProvider", FakeProvider),
                patch("scripts.ollama_real_generation_verify.RuntimeContextMonitor", FakeMonitor),
                patch("scripts.ollama_token_parity_calibrate.build_probe_requests", return_value=[
                    ("summary:160", importlib.import_module("app.contracts").ModelRequest(
                        instructions="test", input_text="synthetic", budget_scope="summary")),
                    ("follow_up:160", importlib.import_module("app.contracts").ModelRequest(
                        instructions="test", input_text="synthetic", budget_scope="follow_up")),
                    ("cross_meeting_answer", importlib.import_module("app.contracts").ModelRequest(
                        instructions="test", input_text="synthetic", budget_scope="cross_meeting_answer")),
                ]),
                patch.object(HARNESS.httpx, "AsyncClient", side_effect=client_factory),
            ):
                return asyncio.run(HARNESS.run_verification(args)), args

        with tempfile.TemporaryDirectory() as temp_dir:
            FakeProvider.reached.clear()
            (targeted, targeted_args) = run_mode(temp_dir, ["decisions"])
            self.assertEqual(targeted[1], 0)
            self.assertEqual([row["operation"] for row in targeted[0]["agent_results"]], ["decisions"])
            self.assertIn("decision", FakeProvider.reached)
            self.assertEqual(targeted[0]["runtime_usage"][0]["probe"], "decisions")
            self.assertTrue(targeted_args._partial_report["agent_results"])

            FakeProvider.reached.clear()
            (full, _full_args) = run_mode(temp_dir, None)
            self.assertEqual(full[1], 0)
            self.assertEqual(
                {row["operation"] for row in full[0]["agent_results"]},
                {"summary", "tasks", "decisions", "follow_ups", "insights", "cross_meeting_answer"},
            )
            self.assertIn("decision", FakeProvider.reached)

            FakeProvider.reached.clear()
            (remaining, _remaining_args) = run_mode(
                temp_dir,
                ["follow_ups", "insights", "cross_meeting_answer"],
            )
            self.assertEqual(remaining[1], 0)
            self.assertEqual(
                {row["operation"] for row in remaining[0]["agent_results"]},
                {"follow_ups", "insights", "cross_meeting_answer"},
            )

            FakeProvider.reached.clear()
            (partial, _partial_args) = run_mode(
                temp_dir,
                ["follow_ups", "insights", "cross_meeting_answer"],
                fail_scopes={"follow_up"},
            )
            self.assertEqual(partial[1], 1)
            self.assertEqual(
                {row["operation"] for row in partial[0]["agent_results"]},
                {"insights", "cross_meeting_answer"},
            )
            self.assertTrue(any(error["probe"] == "follow_ups" for error in partial[0]["errors"]))

    def test_runtime_identity_validation_remains_strict(self):
        path = Path(__file__).resolve().parents[2] / "docs/engineering/evidence/ollama-token-parity-llama3.2-3b-ollama-0.40.24.json"
        _evidence, calibrated = HARNESS.validate_candidate_artifact(path, HARNESS.EXPECTED_PARITY_SHA256)
        from llm.ollama_runtime import OllamaRuntimeIdentity
        observed = OllamaRuntimeIdentity(**{**calibrated.as_dict(), "ollama_version": "0.40.23"})

        class FakeRuntime:
            def __init__(self, *_args):
                pass

            async def inspect(self):
                return observed, object()

        async def run():
            with patch("llm.ollama_runtime.OllamaRuntime", FakeRuntime):
                await HARNESS.inspect_runtime(
                    object(), "http://localhost:11434", HARNESS.EXPECTED_MODEL,
                    path, HARNESS.EXPECTED_PARITY_SHA256,
                )

        with self.assertRaisesRegex(HARNESS.VerificationFailure, "ollama_version"):
            asyncio.run(run())

    def test_owner_candidate_artifact_matches_production_loader(self):
        path = Path(__file__).resolve().parents[2] / "docs/engineering/evidence/ollama-token-parity-llama3.2-3b-ollama-0.40.24.json"
        evidence, identity = HARNESS.validate_candidate_artifact(path, HARNESS.EXPECTED_PARITY_SHA256)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), HARNESS.EXPECTED_PARITY_SHA256)
        self.assertEqual(identity.ollama_version, "0.40.24")
        self.assertEqual(identity.model, HARNESS.EXPECTED_MODEL)
        self.assertEqual(len(evidence.samples), 16)
        self.assertTrue(all(sample["counted_tokens"] == sample["runtime_prompt_eval_count"] for sample in evidence.samples))

    def test_runtime_mismatch_diagnostic_names_only_differing_identity_fields(self):
        path = Path(__file__).resolve().parents[2] / "docs/engineering/evidence/ollama-token-parity-llama3.2-3b-ollama-0.40.24.json"
        _evidence, calibrated = HARNESS.validate_candidate_artifact(path, HARNESS.EXPECTED_PARITY_SHA256)
        from llm.ollama_runtime import OllamaRuntimeIdentity
        observed = OllamaRuntimeIdentity(**{**calibrated.as_dict(), "ollama_version": "0.40.23"})
        self.assertEqual(
            HARNESS.identity_mismatch_fields(calibrated, observed),
            ("ollama_version",),
        )

    def test_04021_artifact_remains_historical_and_is_not_the_current_harness_candidate(self):
        path = Path(__file__).resolve().parents[2] / "docs/engineering/evidence/ollama-token-parity-llama3.2-3b-ollama-0.40.21.json"
        historical_hash = "248f2659b093127c8348d8eb13e658a2b7d3c2c1217a36414c1c5a2b5f7b6ef5"
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), historical_hash)
        with self.assertRaises(HARNESS.VerificationFailure):
            HARNESS.validate_candidate_artifact(path, historical_hash)

    def test_fixture_grounding_checks_explicit_and_absent_facts(self):
        agent_input, source = HARNESS.build_synthetic_meeting_input()
        self.assertEqual(len(agent_input.transcript.segments), 6)
        self.assertFalse(any("@" in segment.text for segment in agent_input.transcript.segments))
        HARNESS.validate_meeting_outputs(self._valid_outputs(), source)

    def test_unproven_task_due_date_and_email_are_rejected(self):
        outputs = self._valid_outputs()
        from agents.task_agent import TaskCandidate
        from agents.followup_agent import FollowUpDraft, FollowUpRecipient
        outputs["tasks"].tasks[0].due_date = date(2026, 12, 22)
        with self.assertRaises(HARNESS.VerificationFailure):
            HARNESS.validate_meeting_outputs(outputs, {})

        outputs = self._valid_outputs()
        outputs["follow_ups"].followups[0].recipients = [
            FollowUpRecipient(name="Kai", email="kai@example.com")
        ]
        with self.assertRaises(HARNESS.VerificationFailure):
            HARNESS.validate_meeting_outputs(outputs, {})

    def test_cross_meeting_check_requires_two_source_meetings_and_expected_ids(self):
        from shared.schemas.cross_meeting import (
            CrossMeetingCitation,
            CrossMeetingCitationType,
            CrossMeetingQuestionResponse,
        )
        _request, ids = HARNESS.build_cross_meeting_request()
        result = CrossMeetingQuestionResponse(
            answer="Offline mode was disabled; vendor approval remains unresolved.",
            insufficient_evidence=False,
            citations=[
                CrossMeetingCitation(
                    source_type=CrossMeetingCitationType.DECISION,
                    record_id=ids["decision_id"], meeting_id=ids["first_meeting"],
                    timestamp=datetime(2026, 12, 18, tzinfo=timezone.utc),
                ),
                CrossMeetingCitation(
                    source_type=CrossMeetingCitationType.INSIGHT,
                    record_id=ids["insight_id"], meeting_id=ids["second_meeting"],
                    timestamp=datetime(2026, 12, 18, tzinfo=timezone.utc),
                ),
            ],
        )
        HARNESS.validate_cross_meeting_output(result, ids)
        with self.assertRaises(HARNESS.VerificationFailure):
            HARNESS.validate_cross_meeting_output(result.model_copy(update={"citations": result.citations[:1]}), ids)

    def test_cli_refuses_generation_without_explicit_flag(self):
        with patch.object(sys, "argv", [
            "ollama_real_generation_verify.py",
            "--base-url", "http://localhost:11434",
            "--evidence-path", "candidate.json",
            "--expected-evidence-sha256", HARNESS.EXPECTED_PARITY_SHA256,
            "--report-path", "report.json",
        ]), self.assertRaises(SystemExit) as raised:
            HARNESS.main()
        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
