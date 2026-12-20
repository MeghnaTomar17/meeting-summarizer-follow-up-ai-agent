"""Local Ollama embedding adapter for Search Service."""

from __future__ import annotations

import math
import os
from typing import Any

import httpx

from app.config.settings import SearchSettings, get_settings
from embeddings.contracts import EmbeddingModelIdentity, EmbeddingRequest, EmbeddingResponse
from embeddings.errors import (
    EmbeddingProviderUnavailableError,
    EmbeddingRequestRejectedError,
    EmbeddingTimeoutError,
    MalformedEmbeddingResponseError,
    UnexpectedEmbeddingProviderError,
)


class OllamaEmbeddingProvider:
    """Call Ollama's `/api/embed` endpoint without logging input or response data."""

    def __init__(
        self,
        *,
        model: str,
        dimensions: int,
        base_url: str = "http://localhost:11434",
        timeout_seconds: float = 30.0,
        client: Any | None = None,
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("Embedding timeout must be a positive finite number")
        if dimensions < 1:
            raise ValueError("Embedding dimensions must be positive")

        self._identity = EmbeddingModelIdentity(
            provider="ollama", model=model, dimensions=dimensions
        )
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._client = client
        self._owns_client = client is None

    @classmethod
    def from_settings(
        cls,
        settings: SearchSettings | None = None,
        *,
        client: Any | None = None,
    ) -> OllamaEmbeddingProvider:
        configured = settings or get_settings()
        return cls(
            model=configured.embedding_model,
            dimensions=configured.embedding_dimensions,
            base_url=configured.ollama_base_url,
            timeout_seconds=configured.embedding_timeout_seconds,
            client=client,
        )

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResponse:
        try:
            validated = EmbeddingRequest.model_validate(request, strict=True)
        except Exception:
            raise EmbeddingRequestRejectedError() from None
        if (
            validated.model_identity != self._identity
            or not validated.texts
            or any(not text.strip() for text in validated.texts)
        ):
            raise EmbeddingRequestRejectedError()

        client = self._get_client()
        payload = {
            "model": self._identity.model,
            "input": validated.texts,
            "dimensions": self._identity.dimensions,
            "truncate": False,
        }
        if os.environ.get("MANNERAI_RELEASE_EMBEDDINGS") == "1":
            payload["keep_alive"] = 0
        try:
            response = await client.post(f"{self._base_url}/api/embed", json=payload)
        except httpx.TimeoutException:
            raise EmbeddingTimeoutError() from None
        except (httpx.NetworkError, httpx.ProxyError):
            raise EmbeddingProviderUnavailableError() from None
        except httpx.TransportError:
            raise EmbeddingProviderUnavailableError() from None
        except Exception:
            raise UnexpectedEmbeddingProviderError() from None

        status_code = getattr(response, "status_code", None)
        if status_code == 408:
            raise EmbeddingTimeoutError()
        if status_code == 429 or (isinstance(status_code, int) and status_code >= 500):
            raise EmbeddingProviderUnavailableError()
        if isinstance(status_code, int) and 400 <= status_code < 500:
            raise EmbeddingRequestRejectedError()
        if status_code != 200:
            raise UnexpectedEmbeddingProviderError()

        try:
            body = response.json()
        except Exception:
            raise MalformedEmbeddingResponseError() from None
        return self._to_response(body, expected_count=len(validated.texts))

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            try:
                await self._client.aclose()
            except Exception:
                raise UnexpectedEmbeddingProviderError() from None
            finally:
                self._client = None

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout_seconds),
                follow_redirects=False,
            )
        except Exception:
            raise UnexpectedEmbeddingProviderError() from None
        return self._client

    def _to_response(self, body: Any, *, expected_count: int) -> EmbeddingResponse:
        try:
            if not isinstance(body, dict) or body.get("model") != self._identity.model:
                raise ValueError("Embedding model identity mismatch")
            vectors = body.get("embeddings")
            if not isinstance(vectors, list) or len(vectors) != expected_count:
                raise ValueError("Embedding count mismatch")
            for vector in vectors:
                if not isinstance(vector, list) or len(vector) != self._identity.dimensions:
                    raise ValueError("Embedding dimensions mismatch")
                for value in vector:
                    if (
                        isinstance(value, bool)
                        or not isinstance(value, (int, float))
                        or not math.isfinite(value)
                    ):
                        raise ValueError("Embedding value is invalid")
            return EmbeddingResponse(
                model_identity=self._identity,
                vectors=vectors,
            )
        except Exception:
            raise MalformedEmbeddingResponseError() from None


__all__ = ["OllamaEmbeddingProvider"]
