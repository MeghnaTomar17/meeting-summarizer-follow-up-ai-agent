from __future__ import annotations

import unittest

from backend.tests.integration_target_safety import (
    assert_qdrant_collection_isolated,
    validate_postgres_target,
    validate_qdrant_target,
    validate_redis_target,
)


class PostgresTargetSafetyTests(unittest.TestCase):
    def test_explicit_approved_target_is_accepted(self) -> None:
        url, identity = validate_postgres_target(
            test_url="postgresql+asyncpg://tester:secret@test-db.example:5544/phase10_disposable_test",
            application_url="postgresql+asyncpg://app:secret@app-db.example:5432/meetings",
            expected_host="test-db.example",
            expected_port="5544",
            expected_database="phase10_disposable_test",
        )
        self.assertIn("phase10_disposable_test", url)
        self.assertEqual((identity.host, identity.port, identity.database),
                         ("test-db.example", 5544, "phase10_disposable_test"))

    def test_missing_target_or_identity_fails_closed(self) -> None:
        cases = (
            {"test_url": None, "application_url": "postgresql://app/db",
             "expected_host": "test", "expected_port": "5432", "expected_database": "x_disposable_test"},
            {"test_url": "postgresql://test:5432/x_disposable_test", "application_url": "postgresql://app/db",
             "expected_host": None, "expected_port": "5432", "expected_database": "x_disposable_test"},
            {"test_url": "postgresql://test:5432/x_disposable_test", "application_url": "postgresql://app/db",
             "expected_host": "test", "expected_port": None, "expected_database": "x_disposable_test"},
            {"test_url": "postgresql://test:5432/x_disposable_test", "application_url": "postgresql://app/db",
             "expected_host": "test", "expected_port": "5432", "expected_database": None},
        )
        for kwargs in cases:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                validate_postgres_target(**kwargs)

    def test_malformed_application_url_cannot_bypass_comparison(self) -> None:
        with self.assertRaisesRegex(ValueError, "DATABASE_URL is malformed"):
            validate_postgres_target(
                test_url="postgresql://test:5432/x_disposable_test",
                application_url="not a database URL",
                expected_host="test",
                expected_port="5432",
                expected_database="x_disposable_test",
            )

    def test_wrong_server_identity_and_application_database_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "operator-approved"):
            validate_postgres_target(
                test_url="postgresql://test:5432/x_disposable_test",
                application_url="postgresql://app:5432/app_db",
                expected_host="approved-test-host",
                expected_port="5432",
                expected_database="x_disposable_test",
            )
        with self.assertRaisesRegex(ValueError, "differ from DATABASE_URL"):
            validate_postgres_target(
                test_url="postgresql://test:5432/x_disposable_test",
                application_url="postgresql://app:5432/x_disposable_test",
                expected_host="test",
                expected_port="5432",
                expected_database="x_disposable_test",
            )

    def test_wrong_database_name_and_non_postgresql_backend_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "_disposable_test"):
            validate_postgres_target(
                test_url="postgresql://test:5432/ordinary",
                application_url="postgresql://app:5432/app_db",
                expected_host="test",
                expected_port="5432",
                expected_database="ordinary",
            )
        with self.assertRaisesRegex(ValueError, "must use PostgreSQL"):
            validate_postgres_target(
                test_url="sqlite:///phase10_disposable_test",
                application_url="postgresql://app:5432/app_db",
                expected_host="test",
                expected_port="5432",
                expected_database="phase10_disposable_test",
            )


class QdrantTargetSafetyTests(unittest.TestCase):
    def test_explicit_approved_endpoint_is_accepted(self) -> None:
        url, identity = validate_qdrant_target(
            test_url="https://qdrant-test.example:7443",
            application_url="http://qdrant-app.example:6333",
            expected_host="qdrant-test.example",
            expected_port="7443",
        )
        self.assertEqual(url, "https://qdrant-test.example:7443")
        self.assertEqual((identity.host, identity.port), ("qdrant-test.example", 7443))

    def test_missing_endpoint_and_implicit_default_fail_closed(self) -> None:
        for endpoint in (None, ""):
            with self.subTest(endpoint=endpoint), self.assertRaisesRegex(ValueError, "QDRANT_INTEGRATION_URL is required"):
                validate_qdrant_target(
                    test_url=endpoint,
                    application_url="http://qdrant-app:6333",
                    expected_host="qdrant-test",
                    expected_port="6333",
                )

    def test_mismatched_identity_application_endpoint_and_invalid_defaults_rejected(self) -> None:
        base = {
            "application_url": "http://qdrant-app:6333",
            "expected_host": "qdrant-test",
            "expected_port": "6333",
        }
        with self.assertRaisesRegex(ValueError, "operator-approved"):
            validate_qdrant_target(test_url="http://wrong-host:6333", **base)
        with self.assertRaisesRegex(ValueError, "differ from QDRANT_URL"):
            validate_qdrant_target(
                test_url="http://qdrant-app:6333",
                application_url="http://qdrant-app:6333",
                expected_host="qdrant-app",
                expected_port="6333",
            )
        with self.assertRaisesRegex(ValueError, "credentials or query"):
            validate_qdrant_target(
                test_url="http://user:secret@qdrant-test:6333",
                **base,
            )
        with self.assertRaisesRegex(ValueError, "QDRANT_URL is required"):
            validate_qdrant_target(
                test_url="http://qdrant-test:6333",
                application_url=None,
                expected_host="qdrant-test",
                expected_port="6333",
            )
        with self.assertRaisesRegex(ValueError, "Both temporary and application"):
            assert_qdrant_collection_isolated("phase104_123", None)

    def test_temporary_collection_cannot_equal_application_collection(self) -> None:
        assert_qdrant_collection_isolated("phase103_123_qwen3_v1", "meeting_chunks_qwen3_v1")
        with self.assertRaisesRegex(ValueError, "must not use the application collection"):
            assert_qdrant_collection_isolated("meeting_chunks_qwen3_v1", "meeting_chunks_qwen3_v1")


class RedisTargetSafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = {
            "integration_url": "rediss://test-user:test-secret@redis-test.example:6380/9",
            "application_url": "redis://app-user:app-secret@redis-app.example:6379/1",
            "expected_host": "redis-test.example",
            "expected_port": "6380",
            "expected_database": "9",
        }

    def test_explicit_approved_redis_endpoint_is_accepted(self) -> None:
        url, identity = validate_redis_target(**self.base)
        self.assertEqual(url, self.base["integration_url"])
        self.assertEqual((identity.host, identity.port, identity.database),
                         ("redis-test.example", 6380, 9))

    def test_missing_target_and_identity_fail_closed(self) -> None:
        for field in ("integration_url", "application_url", "expected_host", "expected_port", "expected_database"):
            values = dict(self.base)
            values[field] = None
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_redis_target(**values)

    def test_malformed_application_url_cannot_bypass_comparison(self) -> None:
        values = dict(self.base, application_url="not-a-redis-url")
        with self.assertRaisesRegex(ValueError, "CELERY_BROKER_URL is malformed"):
            validate_redis_target(**values)

    def test_mismatched_endpoint_and_application_target_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "operator-approved"):
            validate_redis_target(**dict(self.base, integration_url="redis://wrong:6379/9"))
        same = dict(
            self.base,
            integration_url="redis://same.example:6379/1",
            application_url="rediss://same.example:6379/1",
            expected_host="same.example",
            expected_port="6379",
            expected_database="1",
        )
        with self.assertRaisesRegex(ValueError, "must differ from CELERY_BROKER_URL"):
            validate_redis_target(**same)

    def test_non_redis_scheme_and_invalid_port_or_database_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "redis:// or rediss://"):
            validate_redis_target(**dict(self.base, integration_url="http://redis-test.example:6380/9"))
        with self.assertRaisesRegex(ValueError, "port"):
            validate_redis_target(**dict(self.base, expected_port="70000"))
        with self.assertRaisesRegex(ValueError, "database index"):
            validate_redis_target(**dict(self.base, integration_url="redis://redis-test.example:6380/not-an-int"))


if __name__ == "__main__":
    unittest.main()
