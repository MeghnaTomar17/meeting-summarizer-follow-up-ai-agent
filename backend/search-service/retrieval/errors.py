"""Sanitized application failures for semantic retrieval."""

from __future__ import annotations

from shared.exceptions.common import ServiceUnavailableError


class SemanticSearchUnavailableError(ServiceUnavailableError):
    """Provider or vector-store failure without leaking adapter details."""

    def __init__(self) -> None:
        super().__init__("Semantic search is temporarily unavailable.")


class IndexingAuthorizationWindowError(ServiceUnavailableError):
    """Embedding would outlive the signed job authorization; stopped before any write."""

    def __init__(self) -> None:
        super().__init__(
            "Transcript indexing did not finish inside its authorization window.",
            code="INDEX_AUTHORIZATION_WINDOW",
        )


__all__ = ["IndexingAuthorizationWindowError", "SemanticSearchUnavailableError"]
