"""Security invariants for service-specific internal-principal key injection."""

from __future__ import annotations

import unittest
from pathlib import Path
from re import search


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPOSITORY_ROOT / "docker-compose.yml"


def _service_block(compose: str, service_name: str) -> str:
    """Return one top-level Compose service block without requiring a YAML dependency."""
    marker = f"  {service_name}:\n"
    start = compose.index(marker)
    following = search(r"\n  (?! )[A-Za-z0-9_-]+:\n", compose[start + len(marker) :])
    end = len(compose) if following is None else start + len(marker) + following.start()
    return compose[start:end]


class DockerComposeSecurityTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.compose = COMPOSE_FILE.read_text(encoding="utf-8")

    def test_internal_principal_key_distribution_is_service_specific(self) -> None:
        gateway = _service_block(self.compose, "gateway-service")
        meeting = _service_block(self.compose, "meeting-service")

        self.assertIn("INTERNAL_PRINCIPAL_PRIVATE_KEY:", gateway)
        self.assertIn("INTERNAL_PRINCIPAL_PUBLIC_KEY:", meeting)
        self.assertNotIn("INTERNAL_PRINCIPAL_PRIVATE_KEY:", meeting)
        self.assertNotIn("env_file:", meeting)
        self.assertNotIn("INTERNAL_PRINCIPAL_PRIVATE_KEY:", self.compose.split("services:", 1)[0])

        for service_name in ("ai-service", "search-service", "worker-service"):
            service = _service_block(self.compose, service_name)
            with self.subTest(service=service_name):
                self.assertNotIn("env_file:", service)
                self.assertNotIn("INTERNAL_PRINCIPAL_PRIVATE_KEY:", service)

    def test_outbox_dispatcher_uses_meeting_auth_without_worker_signing_keys(self) -> None:
        dispatcher = _service_block(self.compose, "outbox-dispatcher")
        worker = _service_block(self.compose, "worker-service")

        self.assertIn("OUTBOX_PUBLICATION_AUTH_PRIVATE_KEY:", dispatcher)
        self.assertIn('command: ["python", "-m", "app.outbox_dispatcher"]', dispatcher)
        self.assertIn("healthcheck:\n      disable: true", dispatcher)
        self.assertNotIn("BACKGROUND_JOB_SIGNING_PRIVATE_KEY:", dispatcher)
        self.assertNotIn("OUTBOX_PUBLICATION_AUTH_PRIVATE_KEY:", worker)
        self.assertNotIn("OUTBOX_PUBLICATION_AUTH_PRIVATE_KEY:", self.compose.split("services:", 1)[0])

    def test_search_service_defaults_to_local_ollama_embedding_configuration(self) -> None:
        search = _service_block(self.compose, "search-service")

        self.assertIn("EMBEDDING_PROVIDER: ${EMBEDDING_PROVIDER:-ollama}", search)
        self.assertIn(
            "QDRANT_COLLECTION_NAME: ${QDRANT_COLLECTION_NAME:-meeting_chunks_qwen3_v1}",
            search,
        )
        self.assertIn(
            "EMBEDDING_MODEL: ${EMBEDDING_MODEL:-qwen3-embedding:0.6b}", search
        )
        self.assertIn("EMBEDDING_DIMENSIONS: ${EMBEDDING_DIMENSIONS:-1024}", search)
        self.assertIn(
            "EMBEDDING_MODEL_DIGEST: ${EMBEDDING_MODEL_DIGEST:-sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d}",
            search,
        )
        self.assertIn(
            "OLLAMA_BASE_URL: ${OLLAMA_DOCKER_BASE_URL:-http://host.docker.internal:11434}",
            search,
        )

    def test_worker_and_search_receive_only_the_ai_job_verification_public_key(self) -> None:
        search = _service_block(self.compose, "search-service")
        worker = _service_block(self.compose, "worker-service")
        consumer = _service_block(self.compose, "celery-worker")
        ai = _service_block(self.compose, "ai-service")
        for block in (search, worker, consumer):
            self.assertIn("BACKGROUND_JOB_VERIFICATION_PUBLIC_KEY:", block)
            self.assertNotIn("BACKGROUND_JOB_SIGNING_PRIVATE_KEY:", block)
        self.assertIn("BACKGROUND_JOB_SIGNING_PRIVATE_KEY:", ai)

    def test_compose_runs_a_dedicated_celery_consumer(self) -> None:
        consumer = _service_block(self.compose, "celery-worker")
        self.assertIn('"celery", "-A", "worker_queue.celery_app:celery_app", "worker"', consumer)
        self.assertIn('"--pool=solo"', consumer)
        self.assertIn("redis:\n        condition: service_healthy", consumer)
        self.assertNotIn("OUTBOX_PUBLICATION_AUTH_PRIVATE_KEY:", consumer)
        self.assertNotIn("env_file:", consumer)

    def test_images_start_their_service_app_package(self) -> None:
        docker_dir = REPOSITORY_ROOT / "infrastructure" / "docker"
        for name in ("gateway", "meeting", "ai", "search", "worker"):
            dockerfile = (docker_dir / f"{name}.Dockerfile").read_text(encoding="utf-8")
            with self.subTest(image=name):
                self.assertIn('CMD ["uvicorn", "app.main:app"', dockerfile)
        worker = (docker_dir / "worker.Dockerfile").read_text(encoding="utf-8")
        for service in ("ai-service", "meeting-service", "shared"):
            self.assertIn(f"COPY backend/{service} ./backend/{service}", worker)


if __name__ == "__main__":
    unittest.main()
