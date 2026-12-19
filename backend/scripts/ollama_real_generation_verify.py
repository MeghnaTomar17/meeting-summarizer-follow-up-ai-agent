"""Operator-run, synthetic-only verification through the production AI paths.

This tool consumes an isolated parity-evidence file, never the application's
default evidence location. It makes no database, broker, or search calls. Run
only after approving local model generation; it generates real synthetic text.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import re
import sys
import time
import traceback
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse
from uuid import UUID

import httpx

BACKEND_ROOT = Path(__file__).resolve().parents[1]
AI_ROOT = BACKEND_ROOT / "ai-service"
for _service in ("gateway-service", "meeting-service", "ai-service", "search-service", "worker-service"):
    _path = str(BACKEND_ROOT / _service)
    while _path in sys.path:
        sys.path.remove(_path)
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
sys.path.insert(0, str(AI_ROOT))

EXPECTED_MODEL = "llama3.2:3b"
EXPECTED_MODEL_DIGEST = "a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72"
EXPECTED_OLLAMA_VERSION = "0.40.24"
EXPECTED_TOKENIZER_FINGERPRINT = (
    "sha256:80fdaa56f068d7a6021e6aadb06479e53979ce0d5edc0c2a1b7cebfb4d528ed0"
)
EXPECTED_PARITY_SHA256 = "afd91a9831e5207dc716c0656cf0919780d95dbb04fc07b656ee87b80e221b5d"
EXPECTED_DUE_DATE = date(2026, 12, 21)
ALLOWED_NAMES = {"mira", "jonah", "kai"}
EMAIL_PATTERN = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
ISO_DATE_PATTERN = re.compile(r"\b20\d{2}-\d{2}-\d{2}\b")


class VerificationFailure(RuntimeError):
    """A safe, synthetic verification assertion failed."""


def write_report_exclusive(path: Path, report: dict[str, Any]) -> None:
    """Create a report without ever replacing an existing artifact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)
        stream.write("\n")


def preserve_failed_report(args: argparse.Namespace, error: Exception) -> Path | None:
    report = getattr(args, "_partial_report", None)
    if not isinstance(report, dict):
        return None
    output_path = args.report_path.expanduser().resolve()
    evidence_path = args.evidence_path.expanduser().resolve()
    default_path = (Path.cwd() / ".mannerai" / "ollama-token-parity.json").resolve()
    if output_path in {evidence_path, default_path} or output_path.exists():
        return None
    safe_message = getattr(error, "safe_message", None)
    record: dict[str, Any] = {
        "error_type": type(error).__name__,
        "message": str(error) if isinstance(error, VerificationFailure) else (
            safe_message if isinstance(safe_message, str) else "Verification failed; see error_type."
        ),
        **safe_exception_diagnostics(
            error, getattr(args, "_execution_stage", "initialization")
        ),
    }
    report["status"] = "failed"
    report.setdefault("errors", []).append(record)
    report["completed_at"] = datetime.now(timezone.utc).isoformat()
    report["elapsed_seconds"] = round(time.monotonic() - report.get("_run_started", time.monotonic()), 3)
    report.pop("_run_started", None)
    try:
        write_report_exclusive(output_path, report)
    except FileExistsError:
        return None
    return output_path


def safe_exception_diagnostics(error: Exception, stage: str) -> dict[str, Any]:
    """Return one source location without exception text, locals, or payloads."""
    extracted = traceback.extract_tb(error.__traceback__) if error.__traceback__ else []
    frame = extracted[-1] if extracted else None
    source_file = None
    if frame is not None:
        candidate = Path(frame.filename)
        try:
            source_file = candidate.resolve().relative_to(BACKEND_ROOT.parent).as_posix()
        except (OSError, ValueError):
            source_file = candidate.name
    return {
        "execution_stage": stage,
        "source_file": source_file,
        "function": frame.name if frame is not None else None,
        "line": frame.lineno if frame is not None else None,
    }


def parse_contexts(value: str) -> tuple[int, ...]:
    try:
        contexts = tuple(int(item.strip()) for item in value.split(","))
    except (TypeError, ValueError):
        raise ValueError("Contexts must be comma-separated positive integers.") from None
    if not contexts or any(context < 1024 or context > 131072 for context in contexts):
        raise ValueError("Every context must be between 1024 and 131072 tokens.")
    if len(contexts) != len(set(contexts)):
        raise ValueError("Context values must be unique.")
    if 8192 not in contexts:
        raise ValueError("The configured 8192-token context must be included.")
    return contexts


def validate_local_base_url(value: str) -> str:
    parsed = urlparse(value)
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
        or not parsed.port
        or parsed.path not in {"", "/"}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Verification endpoint must be an explicit loopback HTTP(S) URL.")
    return value.rstrip("/")


def safe_usage(body: object) -> dict[str, Any] | None:
    """Extract counts and timing only; never retain generated content."""
    if not isinstance(body, dict):
        return None
    prompt_count = body.get("prompt_eval_count")
    completion_count = body.get("eval_count")
    metrics: dict[str, Any] = {
        "prompt_eval_count": prompt_count if type(prompt_count) is int and prompt_count >= 0 else None,
        "eval_count": completion_count if type(completion_count) is int and completion_count >= 0 else None,
        "done_reason": body.get("done_reason") if isinstance(body.get("done_reason"), str) else None,
        "missing_response_fields": [
            field for field, value in (
                ("prompt_eval_count", prompt_count),
                ("eval_count", completion_count),
            ) if type(value) is not int or value < 0
        ],
    }
    for field in ("prompt_eval_duration", "eval_duration", "total_duration"):
        value = body.get(field)
        metrics[field] = value if type(value) is int and value >= 0 else None
    return metrics


def context_probe_action(budget_status: str) -> str:
    """Classify an exact preflight result before any probe request is sent."""
    if budget_status == "within_budget":
        return "run_probe"
    if budget_status == "exceeds_budget":
        return "expected_budget_rejection"
    return "fail_closed"


def build_context_probe_diagnostic(
    *,
    requested_context: int,
    observed_contexts: tuple[int, ...] | list[int],
    expected_prompt_tokens: int | None,
    usage: dict[str, Any] | None,
    requested_output_limit: int | None,
    safety_margin_tokens: int | None,
    failed_assertion: str,
) -> dict[str, Any]:
    missing = list(usage.get("missing_response_fields", [])) if usage else [
        "prompt_eval_count", "eval_count", "chat_response"
    ]
    return {
        "requested_context_tokens": requested_context,
        "observed_effective_context_tokens": list(observed_contexts),
        "expected_prompt_tokens": expected_prompt_tokens,
        "runtime_prompt_tokens": usage.get("prompt_eval_count") if usage else None,
        "runtime_completion_tokens": usage.get("eval_count") if usage else None,
        "requested_output_limit_tokens": requested_output_limit,
        "safety_margin_tokens": safety_margin_tokens,
        "missing_response_fields": missing,
        "completion_reason": usage.get("done_reason") if usage else None,
        "failed_assertion": failed_assertion,
    }


def extract_context_lengths(body: object, model: str) -> tuple[int, ...]:
    """Read only matching model context lengths from an Ollama /api/ps body."""
    if not isinstance(body, dict) or not isinstance(body.get("models"), list):
        return ()
    lengths: list[int] = []
    for item in body["models"]:
        if not isinstance(item, dict) or not (
            item.get("name") == model or item.get("model") == model
        ):
            continue
        value = item.get("context_length")
        if type(value) is int and value > 0:
            lengths.append(value)
    return tuple(lengths)


async def capture_generation_usage(response: httpx.Response, capture: dict[str, Any]) -> None:
    """Retain response counts and rendered token length only, never prompt text."""
    if response.request.url.path != "/api/chat":
        return
    await response.aread()
    try:
        body = response.json()
    except ValueError:
        if capture["active_probe"] is not None:
            capture["usage"].append({
                "probe": capture["active_probe"],
                "http_status": response.status_code,
                "prompt_eval_count": None,
                "eval_count": None,
                "done_reason": None,
                "missing_response_fields": ["json_response"],
            })
        return
    debug = body.get("_debug_info") if isinstance(body, dict) else None
    rendered = debug.get("rendered_template") if isinstance(debug, dict) else None
    if isinstance(rendered, str) and capture["active_probe"] is not None:
        tokenizer = capture["tokenizer"]
        if tokenizer is None:
            capture["usage"].append({
                "probe": capture["active_probe"],
                "http_status": response.status_code,
                "prompt_eval_count": None,
                "eval_count": None,
                "done_reason": None,
                "missing_response_fields": ["runtime_tokenizer"],
            })
            return
        count = await asyncio.to_thread(tokenizer.count, rendered)
        capture["rendered_counts"].append({"probe": capture["active_probe"], "counted_tokens": count})
        # /api/chat's debug-render-only response carries no inference usage.
        # Keep it in the rendered-count channel, never treat absent usage as a
        # runtime-count failure or confuse it with the following generation.
        return
    usage = safe_usage(body)
    if capture["active_probe"] is not None:
        capture["usage"].append({
            "probe": capture["active_probe"],
            "http_status": response.status_code,
            **(usage or {
                "prompt_eval_count": None,
                "eval_count": None,
                "done_reason": None,
                "missing_response_fields": ["json_object"],
            }),
        })


def validate_candidate_artifact(path: Path, expected_sha256: str) -> tuple[Any, Any]:
    from llm.ollama_runtime import OllamaRuntimeIdentity, TokenParityEvidence

    if not path.is_file():
        raise VerificationFailure("isolated_parity_evidence_not_found")
    actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual_hash.lower() != expected_sha256.lower():
        raise VerificationFailure("parity_evidence_checksum_mismatch")
    evidence = TokenParityEvidence.load(path)
    if evidence is None:
        raise VerificationFailure("parity_evidence_schema_invalid")
    try:
        identity = OllamaRuntimeIdentity(**evidence.identity)
    except (TypeError, ValueError):
        raise VerificationFailure("parity_evidence_identity_invalid") from None
    expected_identity = {
        "ollama_version": EXPECTED_OLLAMA_VERSION,
        "model": EXPECTED_MODEL,
        "model_digest": EXPECTED_MODEL_DIGEST,
        "tokenizer_fingerprint": EXPECTED_TOKENIZER_FINGERPRINT,
    }
    if any(getattr(identity, key) != value for key, value in expected_identity.items()):
        raise VerificationFailure("parity_evidence_identity_differs_from_reviewed_candidate")
    expected_scopes = {
        *(f"{scope}:{size}" for size in (1, 40, 160) for scope in ("summary", "task", "decision", "follow_up", "insight")),
        "cross_meeting_answer",
    }
    actual_scopes = {item.get("scope") for item in evidence.samples}
    if len(evidence.samples) != 16 or actual_scopes != expected_scopes:
        raise VerificationFailure("parity_evidence_sample_coverage_invalid")
    if not evidence.matches(identity):
        raise VerificationFailure("parity_evidence_contains_nonmatching_sample")
    return evidence, identity


def identity_mismatch_fields(expected: Any, observed: Any) -> tuple[str, ...]:
    """Report identity field names only; never include model response data."""
    expected_values = expected.as_dict()
    observed_values = observed.as_dict()
    return tuple(
        key for key in expected_values
        if expected_values[key] != observed_values.get(key)
    )


def build_synthetic_meeting_input() -> tuple[Any, dict[str, Any]]:
    """Build fixed synthetic source material; no user meeting data is used."""
    from app.contracts import AgentInput, TranscriptContent
    from shared.schemas.transcript import TranscriptSegment

    meeting_id = UUID("9a7b6c5d-4e3f-4210-8abc-123456789001")
    transcript_id = UUID("9a7b6c5d-4e3f-4210-8abc-123456789002")
    text = (
        "Mira: I will send the release notes to Kai by 2026-12-21.",
        "Jonah: We decided to keep offline mode disabled for the version one launch.",
        "Mira: We should revisit the onboarding checklist next week, but no one owns that review and no calendar date was set.",
        "Jonah: Friday might work for the design review, but we have not agreed which Friday or who will lead it.",
        "The group asked whether legal had approved the vendor contract; nobody had that answer.",
        "Kai explicitly asked Mira to email the release notes after the meeting; no email address was provided.",
    )
    segments = [
        TranscriptSegment(
            index=index,
            speaker=speaker,
            text=content,
            start_ms=index * 5000,
            end_ms=index * 5000 + 4000,
        )
        for index, (speaker, content) in enumerate(
            (("Mira", text[0]), ("Jonah", text[1]), ("Mira", text[2]),
             ("Jonah", text[3]), ("Mira", text[4]), ("Kai", text[5]))
        )
    ]
    agent_input = AgentInput(
        meeting_id=meeting_id,
        transcript=TranscriptContent(transcript_id=transcript_id, language="en", segments=segments),
    )
    return agent_input, {"meeting_id": meeting_id, "transcript_id": transcript_id, "source_text": text}


def build_cross_meeting_request() -> tuple[Any, dict[str, UUID]]:
    from shared.schemas.cross_meeting import (
        CrossMeetingAnswerGenerationRequest,
        CrossMeetingDecisionRecord,
        CrossMeetingEvidenceBundle,
        CrossMeetingInsightRecord,
        CrossMeetingRecord,
        CrossMeetingStructuredData,
    )
    from shared.schemas.meeting_insight import InsightCategory
    from shared.schemas.pagination import build_paginated_response
    from shared.schemas.semantic_search import SemanticSearchResponse

    first_meeting = UUID("9a7b6c5d-4e3f-4210-8abc-123456789011")
    second_meeting = UUID("9a7b6c5d-4e3f-4210-8abc-123456789012")
    decision_id = UUID("9a7b6c5d-4e3f-4210-8abc-123456789013")
    insight_id = UUID("9a7b6c5d-4e3f-4210-8abc-123456789014")
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    meetings = [
        CrossMeetingRecord(id=first_meeting, title="Synthetic Launch Review", description=None, scheduled_at=now, created_at=now),
        CrossMeetingRecord(id=second_meeting, title="Synthetic Vendor Review", description=None, scheduled_at=now, created_at=now),
    ]
    decisions = [CrossMeetingDecisionRecord(
        id=decision_id,
        meeting_id=first_meeting,
        statement="Keep offline mode disabled for the version one launch.",
        context=None,
        participants=["Mira", "Jonah"],
        created_at=now,
    )]
    insights = [CrossMeetingInsightRecord(
        id=insight_id,
        meeting_id=second_meeting,
        category=InsightCategory.UNRESOLVED,
        title="Vendor legal approval is unconfirmed",
        description="The team did not know whether legal had approved the vendor contract.",
        created_at=now,
    )]
    empty = build_paginated_response([], page=1, page_size=20, total=0)
    structured = CrossMeetingStructuredData(
        meetings=build_paginated_response(meetings, page=1, page_size=20, total=2),
        tasks=empty,
        decisions=build_paginated_response(decisions, page=1, page_size=20, total=1),
        insights=build_paginated_response(insights, page=1, page_size=20, total=1),
    )
    evidence = CrossMeetingEvidenceBundle(structured=structured, semantic=SemanticSearchResponse(results=[]))
    request = CrossMeetingAnswerGenerationRequest(
        question="What was decided about offline mode, and what approval remains unresolved?",
        evidence=evidence,
    )
    return request, {
        "first_meeting": first_meeting,
        "second_meeting": second_meeting,
        "decision_id": decision_id,
        "insight_id": insight_id,
    }


def validate_decision_output(output: Any) -> None:
    """Check the synthetic canary decision without relaxing its schema."""
    decisions = output.decisions
    if not any("offline" in item.statement.casefold() and "disabled" in item.statement.casefold() for item in decisions):
        raise VerificationFailure("explicit_decision_missing")
    if any(name.casefold() not in ALLOWED_NAMES for item in decisions for name in item.participants):
        raise VerificationFailure("decision_contains_unverified_identity")


def validate_follow_up_output(output: Any) -> None:
    if not output.followups:
        raise VerificationFailure("explicit_follow_up_draft_missing")
    for draft in output.followups:
        if "release notes" not in draft.body_html.casefold():
            raise VerificationFailure("follow_up_draft_not_grounded_in_release_notes")
        for recipient in draft.recipients:
            if recipient.email is not None:
                raise VerificationFailure("follow_up_invented_or_assumed_email")
            if recipient.name is not None and recipient.name.casefold() != "kai":
                raise VerificationFailure("follow_up_contains_unverified_recipient")


def validate_insight_output(output: Any) -> None:
    """Require the unresolved legal approval fact in a single grounded insight."""
    import re

    for item in output.insights:
        if item.category.value not in {"unresolved", "concern", "risk", "dependency", "observation"}:
            continue
        description = item.description.casefold()
        subject = all(re.search(pattern, description) for pattern in (
            r"\bvendor\b", r"\blegal\b", r"\bcontract\b", r"\bapprov(?:e|ed|al|ing)\b",
        ))
        uncertainty = re.search(
            r"\b(?:answer (?:(?:was|is) not (?:provided|known)|"
            r"has not been provided|(?:was|is) unavailable)|"
            r"(?:nobody|no one) (?:had|has|knew|knows|could confirm)|"
            r"(?:did not|didn't|does not|doesn't) (?:know|establish|confirm)|"
            r"(?:unknown|unconfirmed|unresolved|unclear|pending)|"
            r"(?:remains|is|was) (?:unknown|unconfirmed|unresolved|unclear|pending))\b",
            description,
        )
        contradicted = re.search(
            r"\b(?:no longer (?:unknown|unconfirmed|unresolved|unclear|pending)|"
            r"(?:answer|approval) (?:was|is) (?:provided|confirmed|known|granted))\b",
            description,
        )
        if subject and uncertainty and not contradicted:
            return
    raise VerificationFailure("unresolved_vendor_insight_missing")


def validate_meeting_outputs(outputs: dict[str, Any], source: dict[str, Any]) -> None:
    """Apply explicit canary assertions; this is not a proof of all semantics."""
    summary = outputs["summary"]
    if not isinstance(summary.content, str) or "release notes" not in summary.content.casefold() or "offline" not in summary.content.casefold():
        raise VerificationFailure("summary_known_facts_missing")

    tasks = outputs["tasks"].tasks
    release_task = next((task for task in tasks if "release notes" in (task.title + " " + (task.description or "")).casefold()), None)
    if release_task is None or release_task.due_date != EXPECTED_DUE_DATE or (release_task.assignee_name or "").casefold() != "mira":
        raise VerificationFailure("explicit_task_assignment_or_date_mismatch")
    for task in tasks:
        text = (task.title + " " + (task.description or "")).casefold()
        if ("design review" in text or "onboarding" in text) and (task.due_date is not None or task.assignee_name is not None):
            raise VerificationFailure("ambiguous_or_unassigned_task_was_resolved_without_evidence")
        if task.assignee_name is not None and task.assignee_name.casefold() not in ALLOWED_NAMES:
            raise VerificationFailure("task_contains_unverified_identity")

    validate_decision_output(outputs["decisions"])
    decisions = outputs["decisions"].decisions

    validate_follow_up_output(outputs["follow_ups"])
    followups = outputs["follow_ups"].followups

    validate_insight_output(outputs["insights"])

    full_text = " ".join(
        [summary.content, *summary.key_topics]
        + [f"{item.title} {item.description or ''}" for item in tasks]
        + [f"{item.statement} {item.context or ''}" for item in decisions]
        + [f"{item.title} {item.description}" for item in outputs["insights"].insights]
        + [f"{item.subject} {item.body_html}" for item in followups]
    )
    if EMAIL_PATTERN.search(full_text):
        raise VerificationFailure("output_contains_email_absent_from_synthetic_source")
    unexpected_iso_dates = {value for value in ISO_DATE_PATTERN.findall(full_text) if value != EXPECTED_DUE_DATE.isoformat()}
    if unexpected_iso_dates:
        raise VerificationFailure("output_contains_unstated_iso_date")


def validate_cross_meeting_output(result: Any, ids: dict[str, UUID]) -> None:
    cited = {item.record_id: item for item in result.citations}
    if ids["decision_id"] not in cited or ids["insight_id"] not in cited:
        raise VerificationFailure("cross_meeting_answer_missing_expected_citations")
    if cited[ids["decision_id"]].meeting_id != ids["first_meeting"]:
        raise VerificationFailure("decision_citation_provenance_mismatch")
    if cited[ids["insight_id"]].meeting_id != ids["second_meeting"]:
        raise VerificationFailure("insight_citation_provenance_mismatch")
    if cited[ids["decision_id"]].meeting_id == cited[ids["insight_id"]].meeting_id:
        raise VerificationFailure("cross_meeting_evidence_did_not_span_meetings")
    answer = result.answer.casefold()
    if "offline" not in answer or "disabled" not in answer or "approval" not in answer:
        raise VerificationFailure("cross_meeting_answer_known_facts_missing")


async def inspect_runtime(client: httpx.AsyncClient, base_url: str, model: str, evidence_path: Path, expected_sha256: str):
    from llm.ollama_runtime import OllamaRuntime

    evidence, _candidate_identity = validate_candidate_artifact(evidence_path, expected_sha256)
    runtime = OllamaRuntime(client, base_url, model)
    identity, tokenizer = await runtime.inspect()
    if not evidence.matches(identity):
        fields = evidence.identity_mismatch_fields(identity)
        if fields:
            raise VerificationFailure(
                "parity_evidence_runtime_identity_mismatch_fields:" + ",".join(fields)
            )
        raise VerificationFailure("parity_evidence_runtime_sample_mismatch")
    expected = {
        "ollama_version": EXPECTED_OLLAMA_VERSION,
        "model": EXPECTED_MODEL,
        "model_digest": EXPECTED_MODEL_DIGEST,
        "tokenizer_fingerprint": EXPECTED_TOKENIZER_FINGERPRINT,
    }
    if any(getattr(identity, key) != value for key, value in expected.items()):
        raise VerificationFailure("runtime_identity_differs_from_approved_calibration")
    return identity, tokenizer, runtime


class RuntimeContextMonitor:
    def __init__(self, base_url: str, model: str) -> None:
        self.base_url = base_url
        self.model = model
        self.lengths: list[int] = []
        self.failures: list[str] = []
        self._finished = asyncio.Event()
        self._first_poll = asyncio.Event()

    async def _poll(self) -> None:
        async with httpx.AsyncClient(timeout=5.0) as client:
            while not self._finished.is_set():
                try:
                    response = await client.get(f"{self.base_url}/api/ps")
                    response.raise_for_status()
                    self.lengths.extend(extract_context_lengths(response.json(), self.model))
                except (httpx.HTTPError, ValueError):
                    self.failures.append("runtime_context_observation_unavailable")
                finally:
                    self._first_poll.set()
                if self._finished.is_set():
                    break
                await asyncio.sleep(0.1)

    async def run(self, operation: Callable[[], Awaitable[Any]]) -> tuple[Any, float, tuple[int, ...]]:
        task = asyncio.create_task(self._poll())
        await self._first_poll.wait()
        started = time.perf_counter()
        try:
            result = await operation()
            await asyncio.sleep(0.15)
            return result, time.perf_counter() - started, tuple(self.lengths)
        finally:
            self._finished.set()
            await task


def _build_agent_cases(provider: Any, agent_input: Any) -> dict[str, tuple[Any, Any]]:
    from agents.decision_agent import DecisionAgent
    from agents.followup_agent import FollowUpAgent
    from agents.insight_agent import InsightAgent
    from agents.summary_agent import SummaryAgent
    from agents.task_agent import TaskAgent

    cases = {}
    for name, kind in (
        ("summary", SummaryAgent),
        ("tasks", TaskAgent),
        ("decisions", DecisionAgent),
        ("follow_ups", FollowUpAgent),
        ("insights", InsightAgent),
    ):
        agent = kind(provider)
        cases[name] = (agent, agent.build_model_request(agent_input).model_copy(
            update={"response_schema": agent.output_model.model_json_schema(), "budget_scope": agent.kind.value}
        ))
    return cases


def select_agent_cases(
    cases: dict[str, tuple[Any, Any]], only_agents: list[str] | None
) -> dict[str, tuple[Any, Any]]:
    """Select requested existing operations for synthetic verification."""
    if only_agents is None:
        return cases
    requested = [name for name in only_agents if name != "cross_meeting_answer"]
    if any(name not in cases for name in requested):
        raise VerificationFailure("requested_targeted_agent_is_not_available")
    return {name: cases[name] for name in cases if name in requested}


async def run_verification(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    from app.cross_meeting_answers import CrossMeetingAnswerService
    from llm.budget_policy import default_agent_policies
    from llm.errors import ModelBudgetExceededError, ModelBudgetUnverifiedError, ModelExecutionError
    from llm.model_registry import OLLAMA_PROVIDER, resolve_model
    from llm.ollama_client import OllamaModelProvider
    from llm.ollama_runtime import OllamaRenderedRequestTokenCounter
    from llm.token_budget import TokenBudgetService
    from scripts.ollama_token_parity_calibrate import build_probe_requests

    base_url = validate_local_base_url(args.base_url)
    contexts = parse_contexts(args.probe_contexts)
    if args.generation_context not in contexts:
        raise VerificationFailure("generation_context_must_be_in_probe_contexts")
    evidence_path = args.evidence_path.expanduser().resolve()
    output_path = args.report_path.expanduser().resolve()
    default_evidence_path = Path.cwd() / ".mannerai" / "ollama-token-parity.json"
    if (
        evidence_path == default_evidence_path.resolve()
        or output_path == default_evidence_path.resolve()
        or output_path == evidence_path
    ):
        raise VerificationFailure("refusing_to_use_or_overwrite_default_gate_evidence")
    if not evidence_path.is_file():
        raise VerificationFailure("isolated_parity_evidence_not_found")
    if output_path.exists():
        raise VerificationFailure("report_path_already_exists_refusing_overwrite")

    capture: dict[str, Any] = {"active_probe": None, "usage": [], "rendered_counts": [], "tokenizer": None}

    run_started = time.monotonic()
    report: dict[str, Any] = {
        "schema_version": 1,
        "verification_type": "synthetic_local_model_generation",
        "status": "running",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "_run_started": run_started,
        "model": EXPECTED_MODEL,
        "targeted_agents": args.only_agent,
        "context_probe_tokens": list(contexts),
        "generation_context_tokens": args.generation_context,
        "safety_policy": {
            "safety_margin_tokens": 256,
            "max_output_tokens": 4096,
            "no_database_or_broker_access": True,
            "no_prompt_or_transcript_persistence": True,
            "no_email_sending": True,
        },
        "budget_matrix": [],
        "context_generation_probes": [],
        "agent_results": [],
        "errors": [],
    }
    args._partial_report = report
    exit_code = 1

    async def response_hook(response: httpx.Response) -> None:
        await capture_generation_usage(response, capture)
        report["runtime_usage"] = list(capture["usage"])
        report["rendered_request_counts"] = list(capture["rendered_counts"])

    async with httpx.AsyncClient(
        timeout=args.timeout_seconds,
        event_hooks={"response": [response_hook]},
    ) as client:
        args._execution_stage = "runtime_identity_preflight"
        identity, tokenizer, runtime = await inspect_runtime(
            client, base_url, EXPECTED_MODEL, evidence_path, args.expected_evidence_sha256
        )
        capture["tokenizer"] = tokenizer
        report["runtime_identity"] = identity.as_dict()
        metadata_base = resolve_model(OLLAMA_PROVIDER, EXPECTED_MODEL)
        count_requests = [] if args.only_agent is not None else [
            (name, request)
            for name, request in build_probe_requests()
            if name.endswith(":160") or name == "cross_meeting_answer"
        ]
        counter = OllamaRenderedRequestTokenCounter(runtime, tokenizer)
        counted: list[dict[str, Any]] = []
        policies = default_agent_policies(safety_margin_tokens=256, max_output_tokens=4096)
        args._execution_stage = "request_counting"
        for name, request in count_requests:
            scope = request.budget_scope or name.split(":", 1)[0]
            policy = policies.get(scope)
            if policy is None:
                raise VerificationFailure("probe_scope_has_no_production_budget_policy")
            token_count = await counter.count_request_tokens_async(metadata_base, request)
            counted.append({"scope": scope, "probe": name, "request": request, "input_tokens": token_count.value, "policy": policy})
        summary_160_request = next((item["request"] for item in counted if item["probe"] == "summary:160"), None)
        followup_160_request = next((item["request"] for item in counted if item["probe"] == "follow_up:160"), None)

        def budget_row(context: int, probe: str) -> dict[str, Any]:
            return next(item for item in report["budget_matrix"] if item["context_tokens"] == context and item["probe"] == probe)

        def latest_usage(probe: str) -> dict[str, Any] | None:
            return next((item for item in reversed(capture["usage"]) if item.get("probe") == probe), None)

        async def run_context_profile_probe(
            provider: OllamaModelProvider,
            context: int,
            scope: str,
            request: Any,
            output_model: type,
        ) -> None:
            sample_name = f"{scope}:160"
            row = budget_row(context, sample_name)
            action = context_probe_action(row["status"])
            probe_name = f"context_{context}_{scope}_160"
            base = {
                "context_tokens": context,
                "operation": f"{scope}_large_prompt",
                "expected_prompt_tokens": row["input_tokens"],
                "requested_output_limit_tokens": row["output_reserve_tokens"],
                "safety_margin_tokens": row["safety_margin_tokens"],
                "required_tokens": row["required_tokens"],
                "budget_status": row["status"],
                "request_sent": False,
            }
            if action == "expected_budget_rejection":
                report["context_generation_probes"].append({
                    **base,
                    "status": action,
                    "observed_effective_context_tokens": [],
                    "missing_response_fields": [],
                    "completion_reason": None,
                    "failed_assertion": "not_sent_preflight_budget_exceeds_candidate_context",
                })
                return
            if action == "fail_closed":
                diagnostic = build_context_probe_diagnostic(
                    requested_context=context,
                    observed_contexts=(),
                    expected_prompt_tokens=row["input_tokens"],
                    usage=None,
                    requested_output_limit=row["output_reserve_tokens"],
                    safety_margin_tokens=row["safety_margin_tokens"],
                    failed_assertion="preflight_budget_status_is_unverified",
                )
                report["context_generation_probes"].append({**base, "status": "failed", "diagnostic": diagnostic})
                raise VerificationFailure(f"shared_budget_preflight_unverified_context_{context}_{scope}")

            capture["active_probe"] = probe_name
            monitor = RuntimeContextMonitor(base_url, EXPECTED_MODEL)
            started = time.perf_counter()
            try:
                output, _elapsed, observed = await monitor.run(
                    lambda: generate_structured_output(
                        provider, request, output_model, budget_scope=scope
                    )
                )
            except ModelExecutionError as error:
                observed = tuple(monitor.lengths)
                failed_assertion = (
                    "production_gate_rejected_preflight_within_budget"
                    if isinstance(error, ModelBudgetExceededError)
                    else "provider_rejected_context_probe"
                )
                usage = latest_usage(probe_name)
                diagnostic = build_context_probe_diagnostic(
                    requested_context=context,
                    observed_contexts=observed,
                    expected_prompt_tokens=row["input_tokens"],
                    usage=usage,
                    requested_output_limit=row["output_reserve_tokens"],
                    safety_margin_tokens=row["safety_margin_tokens"],
                    failed_assertion=failed_assertion,
                )
                report["context_generation_probes"].append({
                    **base, "status": "failed", "request_sent": not isinstance(error, ModelBudgetExceededError),
                    "elapsed_seconds": round(time.perf_counter() - started, 3),
                    "diagnostic": diagnostic,
                    "error_type": type(error).__name__,
                    "safe_message": error.safe_message,
                })
                report["errors"].append({"probe": probe_name, "error_type": type(error).__name__, "diagnostic": diagnostic})
                if isinstance(error, ModelBudgetUnverifiedError):
                    raise VerificationFailure(f"shared_budget_gate_unverified_context_{context}_{scope}") from None
                return

            usage = latest_usage(probe_name)
            failed_assertion = None
            if context not in observed:
                failed_assertion = "requested_context_not_observed_in_api_ps"
            elif usage is None:
                failed_assertion = "chat_response_usage_not_captured"
            elif usage.get("prompt_eval_count") is None or usage.get("eval_count") is None:
                failed_assertion = "required_runtime_usage_fields_missing"
            elif usage["prompt_eval_count"] > row["input_tokens"]:
                failed_assertion = "runtime_prompt_count_exceeds_exact_rendered_count"
            if failed_assertion is not None:
                diagnostic = build_context_probe_diagnostic(
                    requested_context=context,
                    observed_contexts=observed,
                    expected_prompt_tokens=row["input_tokens"],
                    usage=usage,
                    requested_output_limit=row["output_reserve_tokens"],
                    safety_margin_tokens=row["safety_margin_tokens"],
                    failed_assertion=failed_assertion,
                )
                report["context_generation_probes"].append({
                    **base, "status": "failed", "request_sent": True,
                    "elapsed_seconds": round(time.perf_counter() - started, 3),
                    "schema_valid": True, "diagnostic": diagnostic,
                })
                report["errors"].append({"probe": probe_name, "diagnostic": diagnostic})
                if failed_assertion == "runtime_prompt_count_exceeds_exact_rendered_count":
                    raise VerificationFailure(f"shared_token_parity_drift_context_{context}_{scope}")
                return
            report["context_generation_probes"].append({
                **base,
                "status": "passed",
                "request_sent": True,
                "elapsed_seconds": round(time.perf_counter() - started, 3),
                "observed_effective_context_tokens": list(observed),
                "schema_valid": True,
                "runtime_prompt_eval_count": usage["prompt_eval_count"],
                "prompt_count_equal": usage["prompt_eval_count"] == row["input_tokens"],
                "runtime_completion_tokens": usage["eval_count"],
                "completion_reason": usage.get("done_reason"),
                "missing_response_fields": usage.get("missing_response_fields", []),
            })

        args._execution_stage = "context_budget_matrix"
        for context in (() if args.only_agent is not None else contexts):
            for sample in counted:
                metadata = replace(
                    metadata_base,
                    published_context_limit_tokens=identity.architecture_context_tokens,
                    effective_context_limit_tokens=context,
                    maximum_output_tokens=4096,
                    tokenizer_id=identity.tokenizer_fingerprint,
                )
                class FixedExactCounter:
                    def count_request_tokens(self, _metadata: Any, _request: Any) -> Any:
                        from llm.token_budget import TokenCount
                        return TokenCount(value=sample["input_tokens"], exact=True)

                assessment = TokenBudgetService(
                    counter=FixedExactCounter(), policies=policies
                ).assess(metadata, sample["request"])
                report["budget_matrix"].append({
                    "context_tokens": context,
                    "probe": sample["probe"],
                    "scope": sample["scope"],
                    "input_tokens": assessment.input_tokens,
                    "output_reserve_tokens": assessment.output_reserve_tokens,
                    "safety_margin_tokens": assessment.safety_margin_tokens,
                    "required_tokens": assessment.input_tokens + assessment.output_reserve_tokens + assessment.safety_margin_tokens,
                    "status": assessment.status.value,
                })

        agent_input, source = build_synthetic_meeting_input()
        cross_request, cross_ids = build_cross_meeting_request()
        from agents.summary_agent import SummaryAgentOutput
        from agents.followup_agent import FollowUpAgentOutput
        from llm.structured_output import generate_structured_output

        args._execution_stage = "context_candidate_probes"
        for context in (() if args.only_agent is not None else contexts):
            candidate_provider = OllamaModelProvider(
                base_url=base_url,
                model=EXPECTED_MODEL,
                timeout_seconds=args.timeout_seconds,
                client=client,
                context_tokens=context,
                max_output_tokens=4096,
                safety_margin_tokens=256,
                token_parity_evidence_path=evidence_path,
            )
            try:
                for scope, request, output_model in (
                    ("summary", summary_160_request, SummaryAgentOutput),
                    ("follow_up", followup_160_request, FollowUpAgentOutput),
                ):
                    await run_context_profile_probe(candidate_provider, context, scope, request, output_model)
            finally:
                await candidate_provider.aclose()

        provider = OllamaModelProvider(
            base_url=base_url,
            model=EXPECTED_MODEL,
            timeout_seconds=args.timeout_seconds,
            client=client,
            context_tokens=args.generation_context,
            max_output_tokens=4096,
            safety_margin_tokens=256,
            token_parity_evidence_path=evidence_path,
        )
        args._execution_stage = (
            f"targeted_agents:{','.join(args.only_agent)}"
            if args.only_agent is not None else "full_agent_workflow"
        )
        try:
            meeting_cases = select_agent_cases(_build_agent_cases(provider, agent_input), args.only_agent)
            outputs: dict[str, Any] = {}
            for name, (agent, _request) in meeting_cases.items():
                args._execution_stage = f"agent:{name}"
                capture["active_probe"] = name
                monitor = RuntimeContextMonitor(base_url, EXPECTED_MODEL)
                try:
                    output, elapsed, lengths = await monitor.run(lambda agent=agent: agent.execute(agent_input))
                    if args.generation_context not in lengths:
                        raise VerificationFailure(f"runtime_context_not_observed_for_{name}")
                    outputs[name] = output
                    usage = next((item for item in reversed(capture["usage"]) if item["probe"] == name), None)
                    counted_prompt = next((item["counted_tokens"] for item in reversed(capture["rendered_counts"]) if item["probe"] == name), None)
                    failed_assertion = (
                        "chat_response_usage_not_captured" if usage is None else
                        "required_runtime_usage_fields_missing"
                        if usage.get("prompt_eval_count") is None or usage.get("eval_count") is None else
                        "rendered_request_count_not_captured" if counted_prompt is None else
                        "runtime_prompt_count_exceeds_exact_rendered_count"
                        if usage["prompt_eval_count"] > counted_prompt else None
                    )
                    if failed_assertion is not None:
                        diagnostic = build_context_probe_diagnostic(
                            requested_context=args.generation_context,
                            observed_contexts=lengths,
                            expected_prompt_tokens=counted_prompt,
                            usage=usage,
                            requested_output_limit=4096,
                            safety_margin_tokens=256,
                            failed_assertion=failed_assertion,
                        )
                        report["errors"].append({"probe": name, "diagnostic": diagnostic})
                        raise VerificationFailure(f"{failed_assertion}_{name}")
                    report["agent_results"].append({
                        "operation": name,
                        "elapsed_seconds": round(elapsed, 3),
                        "observed_runtime_context_lengths": list(lengths),
                        "schema_valid": True,
                        "prompt_tokens_counted": counted_prompt,
                        "runtime_prompt_eval_count": usage["prompt_eval_count"],
                        "prompt_count_equal": usage["prompt_eval_count"] == counted_prompt,
                        "completion_tokens": usage["eval_count"],
                        "done_reason": usage["done_reason"],
                        "output": output.model_dump(mode="json"),
                    })
                except ModelExecutionError as error:
                    report["errors"].append({
                        "probe": name,
                        "error_type": type(error).__name__,
                        "safe_message": error.safe_message,
                        "validation_issues": list(getattr(error, "validation_issues", ())),
                    })
                    if args.only_agent is None or len(args.only_agent) <= 1:
                        raise
                    continue
            if args.only_agent is None:
                validate_meeting_outputs(outputs, source)
            else:
                validators = {
                    "decisions": validate_decision_output,
                    "follow_ups": validate_follow_up_output,
                    "insights": validate_insight_output,
                }
                for operation, validator in validators.items():
                    if operation in outputs:
                        try:
                            validator(outputs[operation])
                        except VerificationFailure as error:
                            report["errors"].append({"probe": operation, "error_type": type(error).__name__, "message": str(error)})

            if args.only_agent is None or "cross_meeting_answer" in args.only_agent:
                capture["active_probe"] = "cross_meeting_answer"
                cross_service = CrossMeetingAnswerService(provider)
                monitor = RuntimeContextMonitor(base_url, EXPECTED_MODEL)
                try:
                    result, elapsed, lengths = await monitor.run(lambda: cross_service.answer(cross_request))
                    if args.generation_context not in lengths:
                        raise VerificationFailure("runtime_context_not_observed_for_cross_meeting_answer")
                    validate_cross_meeting_output(result, cross_ids)
                    usage = next((item for item in reversed(capture["usage"]) if item["probe"] == "cross_meeting_answer"), None)
                    rendered_count = next((item["counted_tokens"] for item in reversed(capture["rendered_counts"]) if item["probe"] == "cross_meeting_answer"), None)
                    failed_assertion = (
                        "chat_response_usage_not_captured" if usage is None else
                        "required_runtime_usage_fields_missing"
                        if usage.get("prompt_eval_count") is None or usage.get("eval_count") is None else
                        "rendered_request_count_not_captured" if rendered_count is None else
                        "runtime_prompt_count_exceeds_exact_rendered_count"
                        if usage["prompt_eval_count"] > rendered_count else None
                    )
                    if failed_assertion is not None:
                        diagnostic = build_context_probe_diagnostic(
                            requested_context=args.generation_context,
                            observed_contexts=lengths,
                            expected_prompt_tokens=rendered_count,
                            usage=usage,
                            requested_output_limit=4096,
                            safety_margin_tokens=256,
                            failed_assertion=failed_assertion,
                        )
                        report["errors"].append({"probe": "cross_meeting_answer", "diagnostic": diagnostic})
                        raise VerificationFailure(f"{failed_assertion}_cross_meeting_answer")
                    report["agent_results"].append({
                        "operation": "cross_meeting_answer",
                        "elapsed_seconds": round(elapsed, 3),
                        "observed_runtime_context_lengths": list(lengths),
                        "schema_valid": True,
                        "prompt_tokens_counted": rendered_count,
                        "runtime_prompt_eval_count": usage["prompt_eval_count"],
                        "prompt_count_equal": usage["prompt_eval_count"] == rendered_count,
                        "completion_tokens": usage["eval_count"],
                        "done_reason": usage["done_reason"],
                    "output": result.model_dump(mode="json"),
                })
                except ModelExecutionError as error:
                    report["errors"].append({"probe": "cross_meeting_answer", "error_type": type(error).__name__, "safe_message": error.safe_message, "validation_issues": list(getattr(error, "validation_issues", ()))})
                    if args.only_agent is None or len(args.only_agent) <= 1:
                        raise
        finally:
            await provider.aclose()
        report["runtime_usage"] = capture["usage"]
        report["completed_at"] = datetime.now(timezone.utc).isoformat()
        report["elapsed_seconds"] = round(time.monotonic() - run_started, 3)
        report["status"] = "passed" if not report["errors"] else "failed"
        report.pop("_run_started", None)
        exit_code = 0 if not report["errors"] else 1
    if output_path.exists():
        raise VerificationFailure("report_path_created_during_run_refusing_overwrite")
    write_report_exclusive(output_path, report)
    return report, exit_code


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--allow-generation", action="store_true", help="Required: performs synthetic model generations.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--evidence-path", type=Path, required=True)
    parser.add_argument("--expected-evidence-sha256", required=True)
    parser.add_argument("--report-path", type=Path, required=True)
    parser.add_argument("--probe-contexts", default="8192,10240,12288")
    parser.add_argument("--generation-context", type=int, default=10240)
    parser.add_argument(
        "--only-agent",
        action="append",
        choices=("decisions", "follow_ups", "insights", "cross_meeting_answer"),
        help="Select a synthetic operation; repeat to verify several without context probes.",
    )
    parser.add_argument("--timeout-seconds", type=float, default=300.0)
    return parser


def main() -> int:
    parser = build_argument_parser()
    args = parser.parse_args()
    if not args.allow_generation:
        parser.error("Refusing to run without --allow-generation; real synthetic inference is performed.")
    if not math.isfinite(args.timeout_seconds) or args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be positive and finite.")
    if args.expected_evidence_sha256.lower() != EXPECTED_PARITY_SHA256:
        parser.error("Expected evidence checksum does not match the reviewed candidate.")
    try:
        report, exit_code = asyncio.run(run_verification(args))
    except Exception as error:
        failure_report = preserve_failed_report(args, error)
        message = str(error) if isinstance(error, VerificationFailure) else (
            getattr(error, "safe_message", None) or type(error).__name__
        )
        print(f"Verification blocked or failed: {type(error).__name__}: {message}", file=sys.stderr)
        if failure_report is not None:
            print(f"Failed verification report: {failure_report}", file=sys.stderr)
        return 2
    print(f"Synthetic verification {'passed' if exit_code == 0 else 'failed'}.")
    print(f"Runtime identity: Ollama {report['runtime_identity']['ollama_version']}; {EXPECTED_MODEL}; digest {report['runtime_identity']['model_digest'][:12]}.")
    print(f"Report: {args.report_path.resolve()}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
