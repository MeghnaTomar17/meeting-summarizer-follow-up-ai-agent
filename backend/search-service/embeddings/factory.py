"""Build the configured embedding adapter for Search Service."""

from __future__ import annotations

from typing import Any

from app.config.settings import SearchSettings, get_settings
from embeddings.contracts import EmbeddingModelIdentity, EmbeddingProvider
from embeddings.errors import EmbeddingProviderNotConfiguredError
from embeddings.ollama_provider import OllamaEmbeddingProvider
from embeddings.openai_provider import OpenAIEmbeddingProvider
from embeddings.service import EmbeddingService


def create_embedding_provider(
    settings: SearchSettings | None = None,
    *,
    client: Any | None = None,
) -> EmbeddingProvider:
    configured = settings or get_settings()
    provider = configured.embedding_provider.lower()
    if provider == "ollama":
        return OllamaEmbeddingProvider.from_settings(configured, client=client)
    if provider == "openai":
        return OpenAIEmbeddingProvider.from_settings(configured, client=client)
    raise EmbeddingProviderNotConfiguredError()


def create_embedding_service(
    settings: SearchSettings | None = None,
    *,
    client: Any | None = None,
) -> EmbeddingService:
    configured = settings or get_settings()
    identity = EmbeddingModelIdentity(
        provider=configured.embedding_provider,
        model=configured.embedding_model,
        dimensions=configured.embedding_dimensions,
    )
    return EmbeddingService(
        create_embedding_provider(configured, client=client), identity
    )


__all__ = ["create_embedding_provider", "create_embedding_service"]
