"""Record token-parity evidence that unlocks AI generation (operator-run).

The AI Service only generates when an evidence file shows that its token
counter matched the local Ollama runtime *exactly* for the installed model.
This script produces that evidence:

1. reads the Ollama version, the installed model digest and the model's own
   GGUF tokenizer (``/api/version``, ``/api/tags``, ``/api/show``);
2. builds real request shapes with the application's agent builders over
   synthetic transcripts (no user data) at several lengths;
3. counts each request with the production counter (Ollama debug render +
   model tokenizer);
4. unloads the model and sends the same request with ``num_predict: 1`` and
   ``keep_alive: 0`` so the runtime evaluates the whole prompt cold, then
   compares the counter with Ollama's ``prompt_eval_count``.

Evidence is written only when every sample matches. Rerun after upgrading
Ollama or re-pulling the model; mismatched evidence keeps generation blocked.

This performs one-token generations on synthetic text, so it requires the
explicit ``--allow-generation`` flag. Prompt text is never printed.

Usage (repository root, Ollama running with the model pulled):

    .venv/bin/python backend/scripts/ollama_token_parity_calibrate.py --allow-generation
    .\\.venv\\Scripts\\python.exe backend\\scripts\\ollama_token_parity_calibrate.py --allow-generation
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx

BACKEND_ROOT = Path(__file__).resolve().parents[1]
AI_SERVICE_ROOT = BACKEND_ROOT / "ai-service"
for _service in ("gateway-service", "meeting-service", "ai-service", "search-service", "worker-service"):
    _path = str(BACKEND_ROOT / _service)
    while _path in sys.path:
        sys.path.remove(_path)
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
sys.path.insert(0, str(AI_SERVICE_ROOT))

_SENTENCES = (
    "We agreed to move the beta launch to Friday after the security review.",
    "Ravi will send the release notes to the whole team by tomorrow evening.",
    "The open question is whether customer onboarding needs a second pass.",
    "Asha raised a concern about the database migration window on Sunday.",
    "Let's revisit pricing next sprint; the current numbers look optimistic.",
    "Decision: the mobile app ships with offline mode disabled for now.",
)


def _synthetic_transcript(segment_count: int):
    from app.contracts import TranscriptContent
    from shared.schemas.transcript import TranscriptSegment

    speakers = ("Asha", "Ravi", "Meera", "Jon")
    segments = [
        TranscriptSegment(
            index=index,
            speaker=speakers[index % len(speakers)],
            text=_SENTENCES[index % len(_SENTENCES)] + ("" if index % 3 else " Naïve café — 東京 ✓"),
            start_ms=index * 4000,
            end_ms=index * 4000 + 3500,
        )
        for index in range(segment_count)
    ]
    return TranscriptContent(
        transcript_id=UUID("8a1d24d8-5c58-4b7d-a4fb-c9b22d7309a1"), language="en", segments=segments
    )


def build_probe_requests() -> list[tuple[str, Any]]:
    """Real agent request shapes over synthetic transcripts of several sizes."""
    from agents.decision_agent import DecisionAgent
    from agents.followup_agent import FollowUpAgent
    from agents.insight_agent import InsightAgent
    from agents.summary_agent import SummaryAgent
    from agents.task_agent import TaskAgent
    from app.contracts import AgentInput

    requests: list[tuple[str, Any]] = []
    for segment_count in (1, 40, 160):
        agent_input = AgentInput(
            meeting_id=UUID("56bb7802-1b55-484e-a0bd-d4e0bc06aaca"),
            transcript=_synthetic_transcript(segment_count),
        )
        for agent_type in (SummaryAgent, TaskAgent, DecisionAgent, FollowUpAgent, InsightAgent):
            agent = agent_type(model_provider=None)
            # Same shape generate_structured_output() sends: JSON schema + scope.
            request = agent.build_model_request(agent_input).model_copy(
                update={
                    "response_schema": agent.output_model.model_json_schema(),
                    "budget_scope": agent.kind.value,
                }
            )
            requests.append((f"{agent.kind.value}:{segment_count}", request))
    requests.append(("cross_meeting_answer", _cross_meeting_probe()))
    return requests


def _cross_meeting_probe() -> Any:
    from agents.cross_meeting_agent import CrossMeetingAnswerAgent, CrossMeetingAnswerOutput
    from llm.budget_policy import CROSS_MEETING_ANSWER_SCOPE
    from shared.schemas.cross_meeting import CrossMeetingEvidenceBundle, CrossMeetingStructuredData
    from shared.schemas.pagination import build_paginated_response
    from shared.schemas.semantic_search import SemanticSearchResponse

    empty_page = build_paginated_response([], page=1, page_size=1, total=0)
    evidence = CrossMeetingEvidenceBundle(
        structured=CrossMeetingStructuredData(
            meetings=empty_page, tasks=empty_page, decisions=empty_page, insights=empty_page
        ),
        semantic=SemanticSearchResponse(results=[]),
    )
    request = CrossMeetingAnswerAgent.build_question_request(
        "What did the team agree to do?", evidence, now="2026-10-31T00:00:00+00:00"
    )
    return request.model_copy(
        update={
            "response_schema": CrossMeetingAnswerOutput.model_json_schema(),
            "budget_scope": CROSS_MEETING_ANSWER_SCOPE,
        }
    )


async def _unload(client: httpx.AsyncClient, base_url: str, model: str) -> None:
    await client.post(f"{base_url}/api/generate", json={"model": model, "keep_alive": 0})
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        running = (await client.get(f"{base_url}/api/ps")).json().get("models", [])
        if not any(item.get("name") == model or item.get("model") == model for item in running):
            return
        await asyncio.sleep(0.5)
    raise RuntimeError("The model did not unload; cold prompt evaluation cannot be guaranteed.")


async def calibrate(base_url: str, model: str, evidence_path: Path) -> int:
    from llm.model_registry import OLLAMA_PROVIDER, resolve_model
    from llm.ollama_runtime import (
        OllamaRenderedRequestTokenCounter,
        OllamaRuntime,
        TokenParityEvidence,
        build_chat_payload,
    )

    metadata = resolve_model(OLLAMA_PROVIDER, model)
    async with httpx.AsyncClient(timeout=900) as client:
        runtime = OllamaRuntime(client, base_url, model)
        identity, tokenizer = await runtime.inspect()
        print(f"Ollama {identity.ollama_version}; {model} digest {identity.model_digest[:12]}")
        print(f"Tokenizer {identity.tokenizer_fingerprint[:23]}; architecture context {identity.architecture_context_tokens}")
        counter = OllamaRenderedRequestTokenCounter(runtime, tokenizer)
        samples: list[dict[str, Any]] = []
        for name, request in build_probe_requests():
            counted = (await counter.count_request_tokens_async(metadata, request)).value
            num_ctx = min(identity.architecture_context_tokens, max(2048, counted + 256))
            await _unload(client, base_url, model)
            payload = build_chat_payload(model, request, options={"num_ctx": num_ctx, "num_predict": 1})
            payload["keep_alive"] = 0
            response = await client.post(f"{base_url}/api/chat", json=payload)
            response.raise_for_status()
            runtime_count = response.json().get("prompt_eval_count")
            status = "ok" if runtime_count == counted else "MISMATCH"
            print(f"  {name:<18} counted={counted:<6} runtime={runtime_count!s:<6} {status}")
            samples.append(
                {"scope": name, "counted_tokens": counted, "runtime_prompt_eval_count": runtime_count}
            )
    if all(sample["counted_tokens"] == sample["runtime_prompt_eval_count"] for sample in samples):
        TokenParityEvidence.write(evidence_path, identity, samples)
        print(f"Parity verified on {len(samples)} requests. Evidence written to {evidence_path}")
        return 0
    print("Parity NOT verified; no evidence written. Generation stays blocked.")
    return 1


def main() -> int:
    from app.config.settings import AISettings
    from llm.provider_factory import resolve_token_parity_evidence_path

    settings = AISettings()
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--allow-generation", action="store_true", help="Permit 1-token generations on synthetic text.")
    parser.add_argument("--base-url", default=str(settings.ollama_base_url))
    parser.add_argument("--model", default=settings.ai_model)
    parser.add_argument("--evidence-path", type=Path, default=resolve_token_parity_evidence_path(settings))
    args = parser.parse_args()
    if not args.allow_generation:
        parser.error("Refusing to run without --allow-generation (performs 1-token generations).")
    return asyncio.run(calibrate(args.base_url.rstrip("/"), args.model, args.evidence_path))


if __name__ == "__main__":
    raise SystemExit(main())
