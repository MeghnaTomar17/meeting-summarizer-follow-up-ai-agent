"""Fail-closed application provider composition."""

from __future__ import annotations

from pathlib import Path

import httpx

from app.config.settings import AISettings, get_settings
from llm.errors import ProviderNotConfiguredError
from llm.model_registry import OLLAMA_PROVIDER, UnsupportedModelConfiguration, resolve_model
from llm.ollama_client import OllamaModelProvider
from shared.config.base import find_repository_root

DEFAULT_TOKEN_PARITY_EVIDENCE = Path(".mannerai") / "ollama-token-parity.json"


def resolve_token_parity_evidence_path(settings: AISettings) -> Path:
    """Configured evidence path, or the repository default location."""
    configured = settings.ai_token_parity_evidence_path.strip()
    if configured:
        return Path(configured).expanduser()
    try:
        root = find_repository_root()
    except FileNotFoundError:
        # Container images have no repository root; use the working directory
        # unless AI_TOKEN_PARITY_EVIDENCE_PATH is set (Compose sets it).
        root = Path.cwd()
    return root / DEFAULT_TOKEN_PARITY_EVIDENCE


def create_model_provider(
    settings: AISettings | None = None,
    *,
    client: httpx.AsyncClient | None = None,
) -> OllamaModelProvider:
    """Build only the selected, exactly registered local Ollama provider.

    There is intentionally no paid-provider fallback. Unsupported provider or
    model configuration fails before a request can be sent.
    """
    configured = settings or get_settings()
    provider = configured.ai_model_provider
    model = configured.ai_model
    if provider != OLLAMA_PROVIDER:
        raise ProviderNotConfiguredError()
    try:
        resolve_model(provider, model)
    except UnsupportedModelConfiguration:
        raise ProviderNotConfiguredError() from None
    return OllamaModelProvider(
        base_url=str(configured.ollama_base_url),
        model=model,
        timeout_seconds=configured.ollama_timeout_seconds,
        client=client,
        context_tokens=configured.ai_context_tokens,
        max_output_tokens=configured.ai_max_output_tokens,
        safety_margin_tokens=configured.ai_budget_safety_margin_tokens,
        token_parity_evidence_path=resolve_token_parity_evidence_path(configured),
    )


__all__ = [
    "DEFAULT_TOKEN_PARITY_EVIDENCE",
    "create_model_provider",
    "resolve_token_parity_evidence_path",
]
