"""Verified Ollama runtime identity, exact request rendering and token counting.

Token accounting for a generation request is exact only when all of these hold:

1. the prompt text is the one Ollama itself renders for the request
   (``/api/chat`` with ``_debug_render_only`` returns the rendered template and
   performs no generation);
2. that text is tokenized with the installed model's own GGUF tokenizer
   (``/api/show`` ``verbose`` exposes it) using llama-bpe semantics;
3. operator-recorded parity evidence shows that, for this exact Ollama
   version, model digest and tokenizer fingerprint, the counter matched the
   runtime's own ``prompt_eval_count`` on cold requests (see
   ``backend/scripts/ollama_token_parity_calibrate.py``).

If any input is missing or differs, no counter is produced and the budget gate
keeps generation blocked.
"""

from __future__ import annotations

import asyncio
import os
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from app.contracts import ModelRequest
from llm.llama_bpe_tokenizer import GgufTokenizerSpec, LlamaBpeTokenizer, UnsupportedTokenizerError
from llm.model_registry import ModelMetadata
from llm.token_budget import TokenCount

logger = logging.getLogger(__name__)

EVIDENCE_SCHEMA_VERSION = 1


class OllamaRuntimeUnverifiedError(RuntimeError):
    """The runtime identity or tokenizer could not be established."""


def build_chat_payload(
    model: str,
    request: ModelRequest,
    *,
    options: dict[str, Any] | None = None,
    debug_render_only: bool = False,
) -> dict[str, Any]:
    """The single definition of the ``/api/chat`` body the application sends.

    Counting and generation must use the same messages and ``format`` so the
    rendered prompt that is counted is the prompt that is evaluated.
    """
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": request.instructions},
            {"role": "user", "content": request.input_text},
        ],
        "options": dict(options or {}),
        "stream": False,
    }
    if os.environ.get("MANNERAI_SHORT_RESIDENCY") == "1":
        payload["keep_alive"] = "30s"
    if request.response_schema is not None:
        payload["format"] = request.response_schema
    if debug_render_only:
        payload["_debug_render_only"] = True
    return payload


@dataclass(frozen=True)
class OllamaRuntimeIdentity:
    ollama_version: str
    model: str
    model_digest: str
    tokenizer_fingerprint: str
    architecture_context_tokens: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "ollama_version": self.ollama_version,
            "model": self.model,
            "model_digest": self.model_digest,
            "tokenizer_fingerprint": self.tokenizer_fingerprint,
            "architecture_context_tokens": self.architecture_context_tokens,
        }


@dataclass(frozen=True)
class TokenParityEvidence:
    """Operator-recorded proof that counting matched the runtime exactly."""

    identity: dict[str, Any]
    verified_at: str
    samples: tuple[dict[str, Any], ...]

    def identity_mismatch_fields(self, identity: OllamaRuntimeIdentity) -> tuple[str, ...]:
        """Return mismatched identity field names without exposing evidence values."""
        expected = identity.as_dict()
        return tuple(
            key for key in expected
            if self.identity.get(key) != expected[key]
        )

    def sample_mismatch_indices(self) -> tuple[int, ...]:
        """Return indices of malformed or nonmatching calibration samples."""
        return tuple(
            index
            for index, sample in enumerate(self.samples)
            if type(sample.get("counted_tokens")) is not int
            or sample.get("counted_tokens") != sample.get("runtime_prompt_eval_count")
        )

    def matches(self, identity: OllamaRuntimeIdentity) -> bool:
        return (
            not self.identity_mismatch_fields(identity)
            and len(self.samples) > 0
            and not self.sample_mismatch_indices()
        )

    @classmethod
    def load(cls, path: Path) -> TokenParityEvidence | None:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            logger.warning("token_parity_evidence_unreadable")
            return None
        if (
            not isinstance(raw, dict)
            or raw.get("schema_version") != EVIDENCE_SCHEMA_VERSION
            or not isinstance(raw.get("identity"), dict)
            or not isinstance(raw.get("samples"), list)
            or not isinstance(raw.get("verified_at"), str)
        ):
            logger.warning("token_parity_evidence_malformed")
            return None
        return cls(
            identity=dict(raw["identity"]),
            verified_at=raw["verified_at"],
            samples=tuple(item for item in raw["samples"] if isinstance(item, dict)),
        )

    @staticmethod
    def write(
        path: Path, identity: OllamaRuntimeIdentity, samples: list[dict[str, Any]]
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        document = {
            "schema_version": EVIDENCE_SCHEMA_VERSION,
            "identity": identity.as_dict(),
            "verified_at": datetime.now(timezone.utc).isoformat(),
            "samples": samples,
        }
        path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


# Tokenizers are large (128k tokens / 280k merges); cache one per installed
# model digest. Jobs run under separate event loops, so no asyncio lock is
# shared; a rare concurrent miss only builds the same tokenizer twice.
_TOKENIZER_CACHE: dict[tuple[str, str, str], tuple[LlamaBpeTokenizer, int]] = {}


class OllamaRuntime:
    """HTTP access to the Ollama endpoints used for verification and counting."""

    def __init__(self, client: httpx.AsyncClient, base_url: str, model: str, *, render_context: int | None = None) -> None:
        self._render_context = render_context
        self._client = client
        self._base_url = base_url.rstrip("/")
        self._model = model

    async def _get_json(self, path: str) -> Any:
        response = await self._client.get(f"{self._base_url}{path}")
        response.raise_for_status()
        return response.json()

    async def _post_json(self, path: str, payload: dict[str, Any]) -> Any:
        response = await self._client.post(f"{self._base_url}{path}", json=payload)
        response.raise_for_status()
        return response.json()

    async def inspect(self) -> tuple[OllamaRuntimeIdentity, LlamaBpeTokenizer]:
        """Resolve version, installed digest and the model's own tokenizer."""
        try:
            version = (await self._get_json("/api/version")).get("version")
            tags = (await self._get_json("/api/tags")).get("models", [])
        except (httpx.HTTPError, ValueError, AttributeError):
            raise OllamaRuntimeUnverifiedError("ollama_identity_unavailable") from None
        match = next(
            (item for item in tags if isinstance(item, dict) and item.get("name") == self._model),
            None,
        )
        digest = match.get("digest") if match else None
        if not isinstance(version, str) or not version or not isinstance(digest, str) or not digest:
            raise OllamaRuntimeUnverifiedError("ollama_model_not_installed")

        key = (self._base_url, self._model, digest)
        cached = _TOKENIZER_CACHE.get(key)
        if cached is None:
            try:
                show = await self._post_json("/api/show", {"model": self._model, "verbose": True})
                model_info = show["model_info"]
                architecture = model_info["general.architecture"]
                architecture_context = model_info[f"{architecture}.context_length"]
                spec = GgufTokenizerSpec.from_model_info(model_info)
                tokenizer = await asyncio.to_thread(LlamaBpeTokenizer, spec)
            except UnsupportedTokenizerError:
                raise OllamaRuntimeUnverifiedError("ollama_tokenizer_unsupported") from None
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                raise OllamaRuntimeUnverifiedError("ollama_tokenizer_unavailable") from None
            if type(architecture_context) is not int or architecture_context <= 0:
                raise OllamaRuntimeUnverifiedError("ollama_model_context_unavailable")
            _TOKENIZER_CACHE.clear()
            cached = _TOKENIZER_CACHE[key] = (tokenizer, architecture_context)
        tokenizer, architecture_context = cached
        identity = OllamaRuntimeIdentity(
            ollama_version=version,
            model=self._model,
            model_digest=digest,
            tokenizer_fingerprint=tokenizer.fingerprint,
            architecture_context_tokens=architecture_context,
        )
        return identity, tokenizer

    async def render(self, request: ModelRequest) -> str:
        """Return Ollama's own rendered prompt for the request, without generating."""
        # A different render context forces Ollama to reload the runner for chat.
        options = {"num_ctx": self._render_context} if self._render_context is not None else None
        payload = build_chat_payload(self._model, request, options=options, debug_render_only=True)
        try:
            body = await self._post_json("/api/chat", payload)
        except (httpx.HTTPError, ValueError):
            raise OllamaRuntimeUnverifiedError("ollama_render_unavailable") from None
        rendered = None
        if isinstance(body, dict):
            message = body.get("message")
            generated = isinstance(message, dict) and message.get("content") not in ("", None)
            debug_info = body.get("_debug_info")
            if isinstance(debug_info, dict) and not generated and body.get("done") is not True:
                rendered = debug_info.get("rendered_template")
        if not isinstance(rendered, str) or not rendered:
            raise OllamaRuntimeUnverifiedError("ollama_render_invalid")
        return rendered



class OllamaRenderedRequestTokenCounter:
    """Exact complete-request counter: Ollama render + the model's tokenizer."""

    def __init__(self, runtime: OllamaRuntime, tokenizer: LlamaBpeTokenizer) -> None:
        self._runtime = runtime
        self._tokenizer = tokenizer

    async def count_request_tokens_async(
        self, metadata: ModelMetadata, request: ModelRequest
    ) -> TokenCount:
        rendered = await self._runtime.render(request)
        count = await asyncio.to_thread(self._tokenizer.count, rendered)
        return TokenCount(value=count, exact=True)

    def count_request_tokens(self, metadata: ModelMetadata, request: ModelRequest) -> TokenCount:
        raise RuntimeError("Use count_request_tokens_async; counting requires Ollama rendering.")


__all__ = [
    "EVIDENCE_SCHEMA_VERSION",
    "OllamaRenderedRequestTokenCounter",
    "OllamaRuntime",
    "OllamaRuntimeIdentity",
    "OllamaRuntimeUnverifiedError",
    "TokenParityEvidence",
    "build_chat_payload",
]
