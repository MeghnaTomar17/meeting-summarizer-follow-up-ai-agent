"""Search service configuration."""

from __future__ import annotations

import math
from typing import Literal
from urllib.parse import urlparse

from cryptography.hazmat.primitives.serialization import load_pem_public_key
from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator

from shared.config.base import AppEnv, SharedSettings, cached_settings_factory

_DEV_INTERNAL_PRINCIPAL_PUBLIC_KEY = """-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAukQRnwX8isBsAONNUGF2
/uvWz4PaAfma2PaX8vQDRJhXrQwDHJjs9vYdV+0nOmS5TDLpA0p1VMxiIcUrDloZ
A1bB6Hk4Vc0IzTXclMOomE02pmGrX0hVE01QJopGXYxitk5k7q0cMerCKd0LDkP6
O6WT88rVs+SSVXSdCIaN/aj5EiD0sgpvHfA8AgZsK/zlSkcFDsyjIczS+w634fEn
84BG3KvPSnyZZA9Uwf4kk469P/kbvrt6beY0vyduPCJCWkSvtBd3R/M2omVYvtN4
QIgLpf6C+n5BY00o1o7j0UHpB2Eenj0eEaVjwqHCcqdtNxxBX0lPK80/3tNtWiQz
CQIDAQAB
-----END PUBLIC KEY-----"""

OLLAMA_EMBEDDING_MODEL = "qwen3-embedding:0.6b"
OLLAMA_EMBEDDING_DIMENSIONS = 1024
OLLAMA_EMBEDDING_MANIFEST_DIGEST = (
    "sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d"
)
OLLAMA_QDRANT_COLLECTION = "meeting_chunks_qwen3_v1"


class SearchSettings(SharedSettings):
    """Search service-specific settings (vector store + embeddings)."""

    service_name: str = "search-service"
    internal_principal_public_key: str = Field(
        default=_DEV_INTERNAL_PRINCIPAL_PUBLIC_KEY
    )
    background_job_verification_public_key: SecretStr | None = None
    meeting_service_url: str = "http://localhost:8001"
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: SecretStr | None = None
    qdrant_timeout_seconds: int = Field(default=5, ge=1, le=120)
    qdrant_collection_name: str = Field(
        default=OLLAMA_QDRANT_COLLECTION, min_length=1
    )
    qdrant_distance_metric: Literal["Cosine", "Dot", "Euclid"] = "Cosine"
    embedding_provider: str = Field(default="ollama", min_length=1)
    embedding_model: str = OLLAMA_EMBEDDING_MODEL
    embedding_dimensions: int = Field(default=OLLAMA_EMBEDDING_DIMENSIONS, ge=1)
    embedding_model_digest: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "EMBEDDING_MODEL_DIGEST", "embedding_model_digest"
        ),
    )
    ollama_base_url: str = "http://localhost:11434"
    embedding_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "OPENAI_API_KEY", "embedding_api_key"
        ),
        repr=False,
    )
    embedding_base_url: str | None = None
    embedding_timeout_seconds: float = Field(default=30.0, gt=0)
    transcript_chunk_max_characters: int = Field(default=2000, ge=1)

    @field_validator("internal_principal_public_key")
    @classmethod
    def validate_internal_principal_public_key(cls, value: str) -> str:
        try:
            load_pem_public_key(value.encode())
        except (TypeError, ValueError) as error:
            raise ValueError(
                "INTERNAL_PRINCIPAL_PUBLIC_KEY must be a valid PEM public key"
            ) from error
        return value

    @field_validator("background_job_verification_public_key", mode="before")
    @classmethod
    def empty_background_job_key_is_unset(cls, value: object) -> object:
        return None if value == "" else value

    @model_validator(mode="after")
    def require_deployment_internal_key(self) -> SearchSettings:
        if (
            self.app_env == AppEnv.PRODUCTION
            and self.internal_principal_public_key == _DEV_INTERNAL_PRINCIPAL_PUBLIC_KEY
        ):
            raise ValueError(
                "INTERNAL_PRINCIPAL_PUBLIC_KEY must be configured in production"
            )
        job_key = self.background_job_verification_public_key
        if self.app_env == AppEnv.PRODUCTION and job_key is None:
            raise ValueError("BACKGROUND_JOB_VERIFICATION_PUBLIC_KEY is required in production")
        if job_key is not None:
            from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey

            try:
                parsed = load_pem_public_key(
                    job_key.get_secret_value().replace("\\n", "\n").encode()
                )
            except (TypeError, ValueError) as error:
                raise ValueError("BACKGROUND_JOB_VERIFICATION_PUBLIC_KEY must be valid PEM") from error
            if not isinstance(parsed, RSAPublicKey) or parsed.key_size < 2048:
                raise ValueError("BACKGROUND_JOB_VERIFICATION_PUBLIC_KEY must be RSA-2048 or stronger")
        return self

    @model_validator(mode="after")
    def validate_ollama_embedding_contract(self) -> SearchSettings:
        if self.embedding_provider == "ollama":
            if self.embedding_model != OLLAMA_EMBEDDING_MODEL:
                raise ValueError(
                    "The configured Ollama embedding model is not supported"
                )
            if self.embedding_dimensions != OLLAMA_EMBEDDING_DIMENSIONS:
                raise ValueError(
                    "The configured Ollama embedding dimensions do not match the verified model"
                )
            if self.embedding_model_digest is None:
                self.embedding_model_digest = OLLAMA_EMBEDDING_MANIFEST_DIGEST
            elif self.embedding_model_digest != OLLAMA_EMBEDDING_MANIFEST_DIGEST:
                raise ValueError(
                    "The configured Ollama embedding artifact does not match the verified model"
                )
            if not self.qdrant_collection_name.endswith("_qwen3_v1"):
                raise ValueError(
                    "The Qwen3 embedding provider requires a versioned Qwen3 collection"
                )
            if self.qdrant_distance_metric != "Cosine":
                raise ValueError(
                    "The Qwen3 embedding collection requires Cosine distance"
                )
        return self

    @field_validator("qdrant_url")
    @classmethod
    def validate_qdrant_url(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("QDRANT_URL must be an HTTP or HTTPS URL with a host")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("QDRANT_URL must not contain embedded credentials")
        return value.rstrip("/")

    @field_validator("meeting_service_url")
    @classmethod
    def validate_meeting_service_url(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("MEETING_SERVICE_URL must be an HTTP or HTTPS URL with a host")
        if parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
            raise ValueError("MEETING_SERVICE_URL must not contain credentials, query, or fragment data")
        return value.rstrip("/")

    @field_validator("qdrant_collection_name")
    @classmethod
    def validate_collection_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or any(not (char.isalnum() or char in "_-") for char in normalized):
            raise ValueError("QDRANT_COLLECTION_NAME may contain only letters, digits, '_' and '-'")
        return normalized

    @field_validator("embedding_provider")
    @classmethod
    def validate_embedding_provider(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Embedding provider name must not be blank")
        return normalized.lower()

    @field_validator("embedding_model")
    @classmethod
    def validate_embedding_model(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Embedding model name must not be blank")
        return normalized

    @field_validator("embedding_model_digest")
    @classmethod
    def validate_embedding_model_digest(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        normalized = value.strip().lower()
        if (
            not normalized.startswith("sha256:")
            or len(normalized) != len("sha256:") + 64
            or any(character not in "0123456789abcdef" for character in normalized[7:])
        ):
            raise ValueError("EMBEDDING_MODEL_DIGEST must be a SHA-256 digest")
        return normalized

    @field_validator("embedding_base_url")
    @classmethod
    def validate_embedding_base_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        normalized = value.strip()
        parsed = urlparse(normalized)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("EMBEDDING_BASE_URL must be an HTTP or HTTPS URL with a host")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("EMBEDDING_BASE_URL must not contain embedded credentials")
        if parsed.query or parsed.fragment:
            raise ValueError("EMBEDDING_BASE_URL must not contain query or fragment data")
        return normalized.rstrip("/")

    @field_validator("ollama_base_url")
    @classmethod
    def validate_ollama_base_url(cls, value: str) -> str:
        normalized = value.strip()
        parsed = urlparse(normalized)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            raise ValueError(
                "OLLAMA_BASE_URL must be an HTTP or HTTPS origin without credentials, path, query, or fragment"
            )
        return normalized.rstrip("/")

    @field_validator("embedding_timeout_seconds")
    @classmethod
    def validate_embedding_timeout(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0:
            raise ValueError("EMBEDDING_TIMEOUT_SECONDS must be a positive finite number")
        return value


get_settings = cached_settings_factory(SearchSettings)

__all__ = [
    "OLLAMA_EMBEDDING_DIMENSIONS",
    "OLLAMA_EMBEDDING_MANIFEST_DIGEST",
    "OLLAMA_EMBEDDING_MODEL",
    "OLLAMA_QDRANT_COLLECTION",
    "SearchSettings",
    "get_settings",
]
