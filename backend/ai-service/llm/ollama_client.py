"""Ollama implementation of the provider-neutral model interface."""

from __future__ import annotations

import asyncio
import os
import logging
from time import monotonic
from contextlib import asynccontextmanager
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from shared.jobs import processing_deadline
from app.contracts import ModelRequest, ModelResponse
from llm.errors import (
    MalformedModelOutputError,
    ModelBudgetExceededError,
    ModelBudgetUnverifiedError,
    ModelProviderUnavailableError,
    ModelRequestRejectedError,
    ModelTimeoutError,
    UnexpectedModelProviderError,
)
from llm.budget_policy import default_agent_policies
from llm.model_registry import ModelMetadata, OLLAMA_PROVIDER, resolve_model
from llm.ollama_runtime import (
    OllamaRenderedRequestTokenCounter,
    OllamaRuntime,
    OllamaRuntimeUnverifiedError,
    TokenParityEvidence,
    build_chat_payload,
)
from llm.provider import ModelProvider
from llm.token_budget import BudgetAssessment, BudgetStatus, TokenBudgetService

logger = logging.getLogger(__name__)


@asynccontextmanager
async def local_generation_slot(interactive: bool):
    """Serialize the two inference processes using a shared OS file lock."""
    path = os.environ.get("MANNERAI_LOCAL_GENERATION_LOCK")
    if not path:
        yield
        return
    with open(path, "a+b") as slot:
        slot.seek(0)
        def try_lock():
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(slot.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(slot.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        deadline = asyncio.get_running_loop().time() + 300
        while True:
            try:
                try_lock()
                break
            except OSError:
                if (interactive and os.environ.get("TASK06_WAIT_FOR_GENERATION_SLOT") != "1") or asyncio.get_running_loop().time() >= deadline:
                    logger.warning("ollama_generation_busy")
                    raise ModelProviderUnavailableError() from None
                await asyncio.sleep(0.25)
        # Closing this handle releases its byte lock, including on cancellation.
        yield


class OllamaModelProvider(ModelProvider):
    """Call Ollama Chat API without leaking HTTP or Ollama response types.

    A fail-closed budget gate runs before any generation request. The gate is
    not replaceable through the provider or application factory API. It can
    only pass when all of these are configured and verified:

    * a context size (sent as ``num_ctx``) within the model's architecture
      context and an output ceiling (``num_predict`` per agent);
    * operator token-parity evidence matching the running Ollama version,
      installed model digest and the model's own tokenizer;
    * an exact count of the request as Ollama renders it.

    Without an evidence file no verification request is made at all.
    """

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        timeout_seconds: float = 30.0,
        client: httpx.AsyncClient | None = None,
        context_tokens: int | None = None,
        max_output_tokens: int | None = None,
        safety_margin_tokens: int | None = None,
        token_parity_evidence_path: Path | None = None,
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("Ollama timeout must be a positive finite number.")
        if not base_url.strip():
            raise ValueError("Ollama base URL is required.")
        self._metadata: ModelMetadata = resolve_model(OLLAMA_PROVIDER, model)
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._client = client
        self._owns_client = client is None
        self._budget_service = TokenBudgetService()
        self._context_tokens = context_tokens
        self._max_output_tokens = max_output_tokens
        self._safety_margin_tokens = safety_margin_tokens
        self._evidence_path = token_parity_evidence_path

    @property
    def provider_id(self) -> str:
        return OLLAMA_PROVIDER

    @property
    def model_id(self) -> str:
        return self._model

    @property
    def model_metadata(self) -> ModelMetadata:
        return self._metadata

    async def generate(self, request: ModelRequest) -> ModelResponse:
        """Require a verified budget, then submit the complete structured chat."""
        interactive = request.budget_scope == "cross_meeting_answer"
        started = monotonic()
        if not interactive:
            logger.info("agent_provider stage=slot timeout_s=%d", self._remaining_limit(300))
        async with local_generation_slot(interactive):
            if interactive:
                logger.info("answer_slot_ms=%d", (monotonic() - started) * 1000)
            return await self._generate_verified(request)

    @staticmethod
    def _remaining_limit(limit: float) -> float:
        end = processing_deadline.deadline.get()
        if end is None:
            return limit
        remaining = end - 1 - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise ModelTimeoutError()
        return min(limit, remaining)

    async def _generate_verified(self, request: ModelRequest) -> ModelResponse:
        interactive = request.budget_scope == "cross_meeting_answer"
        started = monotonic()
        if interactive:
            logger.info("answer_stage_preflight answer_timeout_s=%d", self._timeout_seconds)
        else:
            logger.info("agent_provider stage=preflight timeout_s=%d", self._remaining_limit(self._timeout_seconds))
        assessment, metadata = await self._require_verified_budget(request)
        self._validate_assessment(assessment, request, metadata)
        if interactive:
            logger.info("answer_preflight_ms=%d answer_input_tokens=%d",
                        (monotonic() - started) * 1000, assessment.input_tokens)
        payload = build_chat_payload(
            self._model,
            request,
            options={
                "num_ctx": assessment.effective_context_limit_tokens,
                "num_predict": assessment.output_reserve_tokens,
            },
        )

        started = monotonic()
        chat_limit = self._remaining_limit(self._timeout_seconds)
        if interactive:
            logger.info("answer_stage_chat")
        else:
            logger.info("agent_provider stage=chat timeout_s=%d", chat_limit)
        try:
            response = await self._get_client().post(
                f"{self._base_url}/api/chat", json=payload, timeout=chat_limit
            )
        except httpx.TimeoutException as exc:
            if interactive:
                kind = "read" if isinstance(exc, httpx.ReadTimeout) else "transport"
                logger.warning("answer_timeout_%s", kind)
            raise ModelTimeoutError() from None
        except httpx.RequestError:
            raise ModelProviderUnavailableError() from None
        except Exception:
            raise UnexpectedModelProviderError() from None

        finally:
            if interactive:
                logger.info("answer_chat_ms=%d", (monotonic() - started) * 1000)

        if response.status_code == 408:
            if interactive:
                logger.warning("answer_timeout_http408")
            raise ModelTimeoutError()
        if response.status_code == 429 or response.status_code >= 500:
            raise ModelProviderUnavailableError()
        if response.status_code >= 400:
            raise ModelRequestRejectedError()

        try:
            body = response.json()
            if body["model"] != self._model or body["done"] is not True:
                raise ValueError("Ollama response identity or completion state is invalid.")
            message = body["message"]
            content = message["content"]
        except (ValueError, TypeError, KeyError):
            raise MalformedModelOutputError() from None
        if interactive:
            # Ollama reports durations in ns. An absent counter is unknown, not zero.
            metrics = []
            for key in ("load_duration", "prompt_eval_duration", "eval_duration", "total_duration",
                        "prompt_eval_count", "eval_count"):
                value = body.get(key)
                if type(value) is int and value >= 0:
                    if key.endswith("_duration"):
                        metrics.append(f"answer_{key[:-9]}_ms={value // 1_000_000}")
                    else:
                        metrics.append(f"answer_{key}={value}")
            logger.info("answer_stage_validation %s", " ".join(metrics))
        if not isinstance(content, str) or not content.strip():
            raise MalformedModelOutputError()
        if body.get("done_reason") == "length":
            # The answer hit its num_predict reserve and is incomplete.
            logger.warning(
                "ollama_output_reserve_exhausted",
                extra={"event": "ollama_output_reserve_exhausted", "budget_scope": assessment.budget_scope},
            )
            raise MalformedModelOutputError()
        runtime_prompt_tokens = body.get("prompt_eval_count")
        if type(runtime_prompt_tokens) is int and runtime_prompt_tokens > assessment.input_tokens:
            # Cached prefixes can make the runtime count lower, never higher.
            logger.error(
                "ollama_token_parity_drift",
                extra={
                    "event": "ollama_token_parity_drift",
                    "budget_scope": assessment.budget_scope,
                    "counted_tokens": assessment.input_tokens,
                    "runtime_prompt_eval_count": runtime_prompt_tokens,
                },
            )
        return ModelResponse(content=content)

    async def _require_verified_budget(
        self, request: ModelRequest
    ) -> tuple[BudgetAssessment, ModelMetadata]:
        """Build the verified budget for this runtime, or block generation."""
        configured = (
            self._evidence_path is not None
            and type(self._context_tokens) is int
            and type(self._max_output_tokens) is int
            and type(self._safety_margin_tokens) is int
            and self._evidence_path.is_file()
        )
        if not configured:
            # No verification inputs: fail closed without any network request.
            return (
                self._budget_service.require_verified_fit(self._metadata, request),
                self._metadata,
            )
        evidence = TokenParityEvidence.load(self._evidence_path)
        runtime = OllamaRuntime(
            self._get_client(), self._base_url, self._model,
            render_context=self._context_tokens if request.budget_scope == "cross_meeting_answer" else None,
        )
        try:
            identity, tokenizer = await runtime.inspect()
        except OllamaRuntimeUnverifiedError as error:
            logger.warning(
                "ollama_budget_unverified",
                extra={"event": "ollama_budget_unverified", "reason": str(error)},
            )
            raise ModelBudgetUnverifiedError() from None
        if evidence is None:
            logger.warning(
                "ollama_budget_unverified",
                extra={"event": "ollama_budget_unverified", "reason": "token_parity_evidence_unavailable"},
            )
            raise ModelBudgetUnverifiedError()
        identity_mismatch_fields = evidence.identity_mismatch_fields(identity)
        sample_mismatch_indices = evidence.sample_mismatch_indices()
        if not evidence.matches(identity):
            logger.warning(
                "ollama_budget_unverified",
                extra={
                    "event": "ollama_budget_unverified",
                    "reason": (
                        "token_parity_identity_mismatch"
                        if identity_mismatch_fields
                        else "token_parity_sample_mismatch"
                    ),
                    "identity_mismatch_fields": list(identity_mismatch_fields),
                    "sample_mismatch_indices": list(sample_mismatch_indices),
                },
            )
            raise ModelBudgetUnverifiedError()
        metadata = replace(
            self._metadata,
            published_context_limit_tokens=identity.architecture_context_tokens,
            effective_context_limit_tokens=self._context_tokens,
            maximum_output_tokens=self._max_output_tokens,
            tokenizer_id=identity.tokenizer_fingerprint,
        )
        budget = TokenBudgetService(
            counter=OllamaRenderedRequestTokenCounter(runtime, tokenizer),
            policies=default_agent_policies(
                safety_margin_tokens=self._safety_margin_tokens,
                max_output_tokens=self._max_output_tokens,
            ),
        )
        assessment = await budget.assess_async(metadata, request)
        if assessment.status is not BudgetStatus.WITHIN_BUDGET:
            logger.warning(
                "ollama_budget_rejected",
                extra={
                    "event": "ollama_budget_rejected",
                    "budget_scope": assessment.budget_scope,
                    "budget_status": assessment.status.value,
                    "reasons": list(assessment.reasons),
                    "input_tokens": assessment.input_tokens,
                },
            )
        if assessment.status is BudgetStatus.EXCEEDS_BUDGET:
            raise ModelBudgetExceededError()
        if assessment.status is not BudgetStatus.WITHIN_BUDGET:
            raise ModelBudgetUnverifiedError()
        return assessment, metadata

    def _validate_assessment(
        self,
        assessment: BudgetAssessment,
        request: ModelRequest,
        metadata: ModelMetadata | None = None,
    ) -> None:
        """Reject malformed or mismatched assessments before contacting Ollama."""
        metadata = metadata or self._metadata
        if not isinstance(assessment, BudgetAssessment):
            raise ModelBudgetUnverifiedError()
        if assessment.status is BudgetStatus.EXCEEDS_BUDGET:
            raise ModelBudgetExceededError()
        if assessment.status is not BudgetStatus.WITHIN_BUDGET:
            raise ModelBudgetUnverifiedError()
        if (
            assessment.provider != metadata.provider
            or assessment.model_id != metadata.model_id
            or assessment.budget_scope != (request.budget_scope or "unspecified")
            or type(assessment.input_tokens) is not int
            or assessment.input_tokens < 0
            or type(assessment.output_reserve_tokens) is not int
            or assessment.output_reserve_tokens <= 0
            or type(assessment.safety_margin_tokens) is not int
            or assessment.safety_margin_tokens < 0
            or type(assessment.effective_context_limit_tokens) is not int
            or assessment.effective_context_limit_tokens <= 0
            or assessment.effective_context_limit_tokens
            != metadata.effective_context_limit_tokens
            or metadata.published_context_limit_tokens is None
            or assessment.effective_context_limit_tokens
            > metadata.published_context_limit_tokens
            or assessment.input_tokens
            + assessment.output_reserve_tokens
            + assessment.safety_margin_tokens
            > assessment.effective_context_limit_tokens
            or bool(assessment.reasons)
        ):
            raise ModelBudgetUnverifiedError()

    async def aclose(self) -> None:
        """Close only the HTTP client owned by this adapter."""
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout_seconds,
            )
        return self._client


__all__ = ["OllamaModelProvider"]
