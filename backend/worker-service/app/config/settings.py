"""Worker service configuration."""

from __future__ import annotations

from typing import Literal

from cryptography.hazmat.primitives.serialization import load_pem_public_key
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from pydantic import Field, RedisDsn, SecretStr, field_validator, model_validator
from urllib.parse import urlparse

from shared.config.base import AppEnv, SharedSettings, cached_settings_factory


class WorkerSettings(SharedSettings):
    """Worker service-specific settings (Celery)."""

    service_name: str = "worker-service"
    background_job_verification_public_key: SecretStr | None = None
    background_job_issuer: str = "ai-service"
    background_job_audience: str = "mannerai-worker"
    background_job_authorization_max_age_seconds: int = Field(default=120, ge=1, le=300)
    search_service_url: str = "http://localhost:8003"
    celery_broker_url: RedisDsn = "redis://localhost:6379/1"
    celery_broker_connection_timeout: float = Field(default=5.0, gt=0, le=60)
    celery_broker_socket_connect_timeout: float = Field(default=5.0, gt=0, le=60)
    celery_broker_socket_timeout: float = Field(default=10.0, gt=0, le=120)
    processing_deadline_seconds: int = Field(default=780, ge=1, le=3600)
    index_request_timeout_seconds: float = Field(default=60, gt=0, le=300)
    celery_visibility_timeout_seconds: int | None = Field(default=None, ge=60, le=86400)
    celery_task_time_limit_seconds: int = Field(default=900, ge=30, le=3600)
    celery_task_serializer: Literal["json"] = "json"
    celery_result_serializer: Literal["json"] = "json"
    celery_accept_content: tuple[Literal["json"], ...] = ("json",)
    celery_timezone: Literal["UTC"] = "UTC"
    # Use bool types so Pydantic Settings parses environment strings; the
    # validator below keeps these reliability settings fixed at True.
    celery_task_acks_late: bool = True
    celery_task_reject_on_worker_lost: bool = True
    celery_worker_prefetch_multiplier: int = Field(default=1, ge=1)
    celery_worker_concurrency: int = Field(default=1, ge=1)

    @field_validator("celery_task_acks_late", "celery_task_reject_on_worker_lost")
    @classmethod
    def require_reliable_task_delivery(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("Celery task acknowledgment reliability settings must remain enabled.")
        return value

    @field_validator("background_job_verification_public_key", mode="before")
    @classmethod
    def empty_job_key_is_unset(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("celery_broker_url", mode="before")
    @classmethod
    def validate_redis_broker(cls, value: object) -> object:
        if not isinstance(value, str) or not value.startswith(("redis://", "rediss://")):
            raise ValueError("CELERY_BROKER_URL must use the Redis transport.")
        return value

    @model_validator(mode="after")
    def validate_job_verification_key(self) -> WorkerSettings:
        value = self.background_job_verification_public_key
        if self.app_env == AppEnv.PRODUCTION and value is None:
            raise ValueError("BACKGROUND_JOB_VERIFICATION_PUBLIC_KEY is required in production")
        if value is not None:
            try:
                key = load_pem_public_key(
                    value.get_secret_value().replace("\\n", "\n").encode()
                )
            except (TypeError, ValueError) as error:
                raise ValueError("BACKGROUND_JOB_VERIFICATION_PUBLIC_KEY must be valid PEM") from error
            if not isinstance(key, RSAPublicKey) or key.key_size < 2048:
                raise ValueError("BACKGROUND_JOB_VERIFICATION_PUBLIC_KEY must be RSA-2048 or stronger")
        return self

    @field_validator("search_service_url")
    @classmethod
    def validate_search_service_url(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("SEARCH_SERVICE_URL must be an absolute HTTP(S) URL.")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("SEARCH_SERVICE_URL must not contain credentials or query data.")
        return value.rstrip("/")


get_settings = cached_settings_factory(WorkerSettings)

__all__ = ["WorkerSettings", "get_settings"]
