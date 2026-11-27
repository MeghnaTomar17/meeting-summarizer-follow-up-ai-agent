"""Fail-closed identity validation for explicitly enabled service integrations.

These helpers validate operator-supplied endpoint identity before a live test
creates or mutates any fixture. They never connect to an endpoint.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from sqlalchemy.engine import make_url


@dataclass(frozen=True)
class PostgresTargetIdentity:
    host: str
    port: int
    database: str


def _required(value: str | None, name: str) -> str:
    if value is None or not value.strip():
        raise ValueError(f"{name} is required for integration target validation.")
    return value.strip()


def _postgres_identity(value: str, label: str) -> PostgresTargetIdentity:
    if "://" not in value:
        raise ValueError(f"{label} is malformed.")
    try:
        parsed = make_url(value)
        host = parsed.host
        port = parsed.port or 5432
        database = parsed.database
        backend = parsed.get_backend_name()
    except Exception:
        raise ValueError(f"{label} is malformed.") from None
    if backend != "postgresql":
        raise ValueError(f"{label} must use PostgreSQL.")
    if not host or not database:
        raise ValueError(f"{label} must include an explicit host and database.")
    return PostgresTargetIdentity(host.rstrip(".").lower(), port, database)


def validate_postgres_target(
    *,
    test_url: str | None,
    application_url: str | None,
    expected_host: str | None,
    expected_port: str | int | None,
    expected_database: str | None,
) -> tuple[str, PostgresTargetIdentity]:
    """Validate explicit test, application, and operator-approved DB identities."""
    explicit_test_url = _required(test_url, "The dedicated PostgreSQL test URL")
    explicit_application_url = _required(application_url, "DATABASE_URL")
    approved_host = _required(expected_host, "POSTGRES_TEST_EXPECTED_HOST")
    approved_database = _required(expected_database, "POSTGRES_TEST_EXPECTED_DATABASE")
    raw_port = _required(str(expected_port) if expected_port is not None else None,
                         "POSTGRES_TEST_EXPECTED_PORT")
    try:
        approved_port = int(raw_port)
    except ValueError:
        raise ValueError("POSTGRES_TEST_EXPECTED_PORT must be an integer from 1 to 65535.") from None
    if not 1 <= approved_port <= 65535:
        raise ValueError("POSTGRES_TEST_EXPECTED_PORT must be an integer from 1 to 65535.")

    test_identity = _postgres_identity(explicit_test_url, "The dedicated PostgreSQL test URL")
    application_identity = _postgres_identity(explicit_application_url, "DATABASE_URL")
    if not test_identity.database.endswith("_disposable_test"):
        raise ValueError("The PostgreSQL test database name must end in _disposable_test.")
    approved = PostgresTargetIdentity(
        approved_host.rstrip(".").lower(), approved_port, approved_database
    )
    if test_identity != approved:
        raise ValueError("The PostgreSQL test URL does not match the operator-approved server identity.")
    if (test_identity == application_identity
            or test_identity.database == application_identity.database):
        raise ValueError("The PostgreSQL test target must differ from DATABASE_URL.")
    return explicit_test_url, test_identity


@dataclass(frozen=True)
class QdrantTargetIdentity:
    host: str
    port: int


def _qdrant_identity(value: str, label: str) -> QdrantTargetIdentity:
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    except Exception:
        raise ValueError(f"{label} is malformed.") from None
    if parsed.scheme.lower() not in {"http", "https"} or not host:
        raise ValueError(f"{label} must be an HTTP(S) URL with an explicit host.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError(f"{label} must not embed credentials or query/fragment data.")
    return QdrantTargetIdentity(host.rstrip(".").lower(), port)


def validate_qdrant_target(
    *,
    test_url: str | None,
    application_url: str | None,
    expected_host: str | None,
    expected_port: str | int | None,
) -> tuple[str, QdrantTargetIdentity]:
    """Require an explicit isolated Qdrant URL matching an operator allowlist."""
    explicit_test_url = _required(test_url, "QDRANT_INTEGRATION_URL")
    explicit_application_url = _required(application_url, "QDRANT_URL")
    approved_host = _required(expected_host, "QDRANT_INTEGRATION_EXPECTED_HOST")
    raw_port = _required(str(expected_port) if expected_port is not None else None,
                         "QDRANT_INTEGRATION_EXPECTED_PORT")
    try:
        approved_port = int(raw_port)
    except ValueError:
        raise ValueError("QDRANT_INTEGRATION_EXPECTED_PORT must be an integer from 1 to 65535.") from None
    if not 1 <= approved_port <= 65535:
        raise ValueError("QDRANT_INTEGRATION_EXPECTED_PORT must be an integer from 1 to 65535.")

    test_identity = _qdrant_identity(explicit_test_url, "QDRANT_INTEGRATION_URL")
    application_identity = _qdrant_identity(explicit_application_url, "QDRANT_URL")
    approved = QdrantTargetIdentity(approved_host.rstrip(".").lower(), approved_port)
    if test_identity != approved:
        raise ValueError("QDRANT_INTEGRATION_URL does not match the operator-approved endpoint identity.")
    if test_identity == application_identity:
        raise ValueError("The Qdrant integration endpoint must differ from QDRANT_URL.")
    return explicit_test_url, test_identity


def assert_qdrant_collection_isolated(test_collection: str, application_collection: str) -> None:
    if not test_collection or not application_collection:
        raise ValueError("Both temporary and application Qdrant collection names are required.")
    if test_collection == application_collection:
        raise ValueError("The Qdrant integration test must not use the application collection.")


@dataclass(frozen=True)
class RedisTargetIdentity:
    host: str
    port: int
    database: int


def _redis_identity(value: str, label: str) -> RedisTargetIdentity:
    if "://" not in value:
        raise ValueError(f"{label} is malformed.")
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port or 6379
    except Exception:
        raise ValueError(f"{label} is malformed.") from None
    if parsed.scheme.lower() not in {"redis", "rediss"}:
        raise ValueError(f"{label} must use redis:// or rediss://.")
    if not host or parsed.query or parsed.fragment:
        raise ValueError(f"{label} must include a host and no query or fragment.")
    if parsed.path in {"", "/"}:
        raw_database = "0"
    elif parsed.path.startswith("/") and parsed.path.count("/") == 1:
        raw_database = parsed.path[1:]
    else:
        raise ValueError(f"{label} must include one numeric Redis database index.")
    if not raw_database.isdecimal():
        raise ValueError(f"{label} must include a numeric Redis database index.")
    return RedisTargetIdentity(host.rstrip(".").lower(), port, int(raw_database))


def validate_redis_target(
    *,
    integration_url: str | None,
    application_url: str | None,
    expected_host: str | None,
    expected_port: str | int | None,
    expected_database: str | int | None,
) -> tuple[str, RedisTargetIdentity]:
    """Require an explicit operator-approved Redis target distinct from app broker."""
    explicit_integration_url = _required(
        integration_url, "REDIS_CELERY_INTEGRATION_URL"
    )
    explicit_application_url = _required(application_url, "CELERY_BROKER_URL")
    approved_host = _required(
        expected_host, "REDIS_CELERY_INTEGRATION_EXPECTED_HOST"
    ).rstrip(".").lower()
    try:
        approved_port = int(
            _required(
                str(expected_port) if expected_port is not None else None,
                "REDIS_CELERY_INTEGRATION_EXPECTED_PORT",
            )
        )
        approved_database = int(
            _required(
                str(expected_database) if expected_database is not None else None,
                "REDIS_CELERY_INTEGRATION_EXPECTED_DATABASE",
            )
        )
    except ValueError:
        raise ValueError(
            "Redis expected port and database must be valid integers."
        ) from None
    if not 1 <= approved_port <= 65535:
        raise ValueError("Redis expected port must be an integer from 1 to 65535.")
    if approved_database < 0:
        raise ValueError("Redis expected database index must be nonnegative.")

    integration_identity = _redis_identity(
        explicit_integration_url, "REDIS_CELERY_INTEGRATION_URL"
    )
    application_identity = _redis_identity(
        explicit_application_url, "CELERY_BROKER_URL"
    )
    approved_identity = RedisTargetIdentity(
        approved_host, approved_port, approved_database
    )
    if integration_identity != approved_identity:
        raise ValueError(
            "REDIS_CELERY_INTEGRATION_URL does not match the operator-approved endpoint identity."
        )
    if integration_identity == application_identity:
        raise ValueError(
            "The Redis integration endpoint must differ from CELERY_BROKER_URL."
        )
    return explicit_integration_url, integration_identity
