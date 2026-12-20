"""Windows local launcher. One explicit target per invocation, no automatic migrations."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

import win32crypt
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization as pem
from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "mannerai-task06-disposable"
DOCKER = ["docker", "--context", "desktop-linux"]
COMPOSE = DOCKER + ["compose", "-p", PROJECT, "-f", str(ROOT / "infrastructure/compose.task06.yml"),
                    "--profile", "disposable"]
PORTS = {"gateway": 8000, "meeting": 8001, "ai": 8002, "search": 8003, "worker": 8004}
EVIDENCE = ROOT / "docs/engineering/evidence/ollama-token-parity-llama3.2-3b-ollama-0.40.24.json"


def credentials():
    # DPAPI protects the local bundle for the current Windows account.
    path = ROOT / ".mannerai/task06.dpapi"
    if not path.exists():
        bundle = {"password": secrets.token_hex(24), "jwt": secrets.token_hex(48)}
        for role in ("gateway", "job", "publication"):
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            bundle[role] = key.private_bytes(
                pem.Encoding.PEM, pem.PrivateFormat.PKCS8, pem.NoEncryption()
            ).decode()
            bundle[role + "_public"] = key.public_key().public_bytes(
                pem.Encoding.PEM, pem.PublicFormat.SubjectPublicKeyInfo
            ).decode()
        encrypted = win32crypt.CryptProtectData(json.dumps(bundle).encode(), None, None, None, None, 1)
        path.parent.mkdir(exist_ok=True)
        with path.open("xb") as stream:
            stream.write(encrypted)
    return json.loads(win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1])


def gmail_key():
    path = ROOT / ".mannerai/gmail-key.dpapi"
    if not path.exists():
        raise SystemExit("Missing Gmail key. Configure Google credentials before startup.")
    return win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1].decode()


def configure_google():
    path = Path(input("Path to downloaded Google Web client JSON: ").strip().strip('"')).resolve()
    if ROOT in path.parents:
        raise SystemExit("Keep OAuth client files outside the repository.")
    try:
        client = json.loads(path.read_text(encoding="utf-8"))["web"]
        if "http://127.0.0.1:5173/google-callback.html" not in client["redirect_uris"]:
            raise ValueError()
        values = {"GOOGLE_CLIENT_ID": client["client_id"], "GOOGLE_CLIENT_SECRET": client["client_secret"]}
        if not all(isinstance(v, str) and v.strip() for v in values.values()):
            raise ValueError()
    except (OSError, ValueError, TypeError, KeyError):
        raise SystemExit("Check the Web client JSON and registered redirect URI.") from None
    folder = ROOT / ".mannerai"
    folder.mkdir(exist_ok=True)
    if not (folder / "gmail-key.dpapi").exists():
        with (folder / "gmail-key.dpapi").open("xb") as stream:
            stream.write(win32crypt.CryptProtectData(Fernet.generate_key(), None, None, None, None, 1))
    gmail_key()
    with (folder / "google-client.dpapi").open("xb") as stream:
        stream.write(win32crypt.CryptProtectData(json.dumps(values).encode(), None, None, None, None, 1))
    print("Google Web client and Gmail key protected for this Windows account.")


def local_env():
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
        ("GOOGLE_CLIENT_", "GMAIL_ENCRYPTION_KEY", "GOOGLE_REDIRECT_URI", "COMPOSE_", "DOCKER_", "CELERY_", "RUN_", "VITE_", "PYTHONPATH")
    )}
    env.update(COMPOSE_DISABLE_ENV_FILE="1", NO_PROXY="127.0.0.1,localhost,::1")
    return env


def service_env(target, keys):
    env = local_env()
    if target == "frontend":
        env.update(VITE_GATEWAY_API_URL="/api/v1", VITE_DEV_GATEWAY_PROXY_TARGET="http://127.0.0.1:8000",
                   VITE_LOCAL_ANSWERS="1", VITE_TASK06_LONG_ANSWER="1")
        return env
    if hashlib.sha256(EVIDENCE.read_bytes()).hexdigest() != "afd91a9831e5207dc716c0656cf0919780d95dbb04fc07b656ee87b80e221b5d":
        raise SystemExit("Reviewed evidence checksum mismatch")
    env.update(
        PYTHONPATH=str(ROOT / "backend"), APP_ENV="development", DATABASE_ECHO="false",
        DATABASE_URL=f"postgresql+asyncpg://task06:{keys['password']}@127.0.0.1:55436/task06_browser",
        REDIS_URL="redis://127.0.0.1:56379/0", CELERY_BROKER_URL="redis://127.0.0.1:56379/1",
        CELERY_WORKER_CONCURRENCY="1", CELERY_WORKER_PREFETCH_MULTIPLIER="1",
        MEETING_SERVICE_URL="http://127.0.0.1:8001", AI_SERVICE_URL="http://127.0.0.1:8002",
        SEARCH_SERVICE_URL="http://127.0.0.1:8003", WORKER_SERVICE_URL="http://127.0.0.1:8004",
        AI_MODEL_PROVIDER="ollama", AI_MODEL="llama3.2:3b", OLLAMA_BASE_URL="http://127.0.0.1:11434",
        AI_CONTEXT_TOKENS="10240", AI_MAX_OUTPUT_TOKENS="4096", AI_BUDGET_SAFETY_MARGIN_TOKENS="256",
        AI_TOKEN_PARITY_EVIDENCE_PATH=str(EVIDENCE), OPENAI_API_KEY="", GEMINI_API_KEY="",
        QDRANT_URL="http://127.0.0.1:16336", QDRANT_COLLECTION_NAME="meeting_chunks_qwen3_v1",
        AI_SERVICE_TIMEOUT_SECONDS="120", SEARCH_SERVICE_TIMEOUT_SECONDS="60",
        QDRANT_DISTANCE_METRIC="Cosine", QDRANT_API_KEY="", EMBEDDING_PROVIDER="ollama",
        EMBEDDING_BASE_URL="http://127.0.0.1:11434", EMBEDDING_MODEL="qwen3-embedding:0.6b",
        EMBEDDING_DIMENSIONS="1024", MANNERAI_RELEASE_EMBEDDINGS="1",
        EMBEDDING_MODEL_DIGEST="sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d",
        INTERNAL_PRINCIPAL_PUBLIC_KEY=keys["gateway_public"],
        BACKGROUND_JOB_VERIFICATION_PUBLIC_KEY=keys["job_public"],
        OUTBOX_PUBLICATION_AUTH_PUBLIC_KEY=keys["publication_public"],
        BACKGROUND_JOB_SIGNING_PRIVATE_KEY=keys["job"] if target == "ai" else "",
        OUTBOX_PUBLICATION_AUTH_PRIVATE_KEY=keys["publication"] if target == "dispatcher" else "",
    )
    if target in ("ai", "celery"):
        env["OLLAMA_TIMEOUT_SECONDS"] = "180"
        env.update(MANNERAI_SHORT_RESIDENCY="1",
                   MANNERAI_LOCAL_GENERATION_LOCK=str(ROOT / ".mannerai/generation.lock"))
    if target == "ai":
        env.update(ANSWER_DEADLINE_SECONDS="720", TASK06_WAIT_FOR_GENERATION_SLOT="1")
    if target == "search":
        env["EMBEDDING_TIMEOUT_SECONDS"] = "120"
    if target in ("worker", "celery"):
        env.update(PROCESSING_DEADLINE_SECONDS="1800", CELERY_TASK_TIME_LIMIT_SECONDS="2100",
                   PROCESSING_JOB_LEASE_SECONDS="2400", CELERY_VISIBILITY_TIMEOUT_SECONDS="3600",
                   INDEX_REQUEST_TIMEOUT_SECONDS="300")
    if target == "gateway":
        env.update(AI_SERVICE_TIMEOUT_SECONDS="750", SEARCH_SERVICE_TIMEOUT_SECONDS="150",
                   SEARCH_SERVICE_INDEX_TIMEOUT_SECONDS="300")
        client_file = ROOT / ".mannerai/google-client.dpapi"
        if client_file.exists():
            config = json.loads(win32crypt.CryptUnprotectData(client_file.read_bytes(), None, None, None, 1)[1])
            env.update(GOOGLE_CLIENT_ID=config["GOOGLE_CLIENT_ID"], GOOGLE_CLIENT_SECRET=config["GOOGLE_CLIENT_SECRET"],
                       GMAIL_ENCRYPTION_KEY=gmail_key(), GOOGLE_REDIRECT_URI="http://127.0.0.1:5173/google-callback.html")
        env.update(JWT_SECRET=keys["jwt"], INTERNAL_PRINCIPAL_PRIVATE_KEY=keys["gateway"])
    return env


def postgres_address(inspect):
    name = PROJECT + "-postgres-1"
    if inspect("inspect", "--format", '{{index .Config.Labels "com.docker.compose.project"}}', name) != PROJECT:
        raise SystemExit("Unexpected PostgreSQL Compose project")
    image, service, ports, tmpfs, mounts, networks = (
        json.loads(value) for value in inspect(
            "inspect", "--format",
            '{{json .Config.Image}}|{{json (index .Config.Labels "com.docker.compose.service")}}|'
            '{{json .NetworkSettings.Ports}}|{{json .HostConfig.Tmpfs}}|'
            '{{json .Mounts}}|{{json .NetworkSettings.Networks}}', name
        ).split("|")
    )
    network = PROJECT + "_default"
    if (image != "postgres:16-alpine" or service != "postgres" or
            ports != {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "55436"}]} or
            tmpfs != {"/var/lib/postgresql/data": ""} or mounts or set(networks) != {network}):
        raise SystemExit("Unexpected Task 06 PostgreSQL container configuration")
    return networks[network]["IPAddress"]


async def migrate(address, *, read_only=False):
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import URL, text
    from sqlalchemy.ext.asyncio import create_async_engine

    os.chdir(ROOT)
    revision = "0021_task_owner_edit_tracking"
    config = Config("alembic.ini")
    if ScriptDirectory.from_config(config).get_heads() != [revision]:
        raise SystemExit("Expected exactly one migration head at 0021")
    if not (ROOT / ".mannerai/task06.dpapi").is_file():
        raise SystemExit("Missing Task 06 credentials")
    url = URL.create("postgresql+asyncpg", username="task06", password=credentials()["password"],
                     host="127.0.0.1", port=55436, database="task06_browser")
    engine = create_async_engine(url, connect_args={"timeout": 5})
    try:
        async with engine.begin() as conn:
            if read_only:
                await conn.execute(text("SET TRANSACTION READ ONLY"))
            identity = (await conn.execute(text(
                "SELECT current_database(), current_user, current_schema(), "
                "host(inet_server_addr()), inet_server_port()"
            ))).one()
            if tuple(identity) != ("task06_browser", "task06", "public", address, 5432):
                raise SystemExit("Unexpected PostgreSQL identity")
            nonempty = await conn.scalar(text(
                "SELECT EXISTS (SELECT 1 FROM pg_class WHERE relnamespace = 'public'::regnamespace)"
            ))
            if nonempty:
                versions = (await conn.execute(text("SELECT version_num FROM public.alembic_version"))).scalars().all()
                if versions not in (["0017_participant_identity_policy"], ["0018_task_completion_events"], ["0019_google_delivery"], ["0020_meeting_participants"], [revision]):
                    raise SystemExit("Unexpected Task 06 revision. No migration applied.")
                if versions == [revision]:
                    print("Already at revision 0021. Verifying schema.")
                else:
                    print(f"Verified task06_browser on 127.0.0.1:55436 at revision {versions[0][:4]}.", flush=True)
                busy = await conn.scalar(text("""
                    SELECT EXISTS (SELECT FROM pg_stat_activity
                                   WHERE datname=current_database() AND pid<>pg_backend_pid())
                        OR EXISTS (SELECT FROM processing_jobs WHERE status IN ('queued','running'))
                        OR EXISTS (SELECT FROM job_outbox_events WHERE status='pending')
                        OR EXISTS (SELECT FROM transcript_index_jobs WHERE status IN ('pending','running'))
                        OR EXISTS (SELECT FROM transcript_index_cleanup_jobs WHERE status IN ('pending','running'))
                """))
                if busy:
                    raise SystemExit("Active sessions or unfinished work. Stop the local app after jobs finish.")
            else:
                print("Verified empty task06_browser on 127.0.0.1:55436.", flush=True)
            if read_only:
                return

            def upgrade(connection):
                config.attributes["connection"] = connection
                command.upgrade(config, revision)

            await conn.run_sync(upgrade)
            versions = (await conn.execute(text("SELECT version_num FROM public.alembic_version"))).scalars().all()
            fields = await conn.scalar(text("""
                SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public'
                AND (table_name, column_name) IN (
                    ('tasks', 'suggested_assignee_name'), ('followups', 'suggested_recipients'),
                    ('followups', 'recipients_confirmed_at'), ('users', 'google_sub'), ('users', 'gmail_refresh_encrypted'),
                    ('followups', 'delivery_attempt'), ('followups', 'provider_message_id'),
                    ('tasks', 'assignee_participant_id'), ('tasks', 'version'), ('tasks', 'owner_edits'))
            """))
            trigger = await conn.scalar(text("""
                SELECT EXISTS (SELECT FROM pg_trigger WHERE tgrelid='public.tasks'::regclass
                    AND tgname='task_entered_done' AND tgenabled='O')
                    AND to_regclass('public.task_completion_events') IS NOT NULL
                    AND to_regclass('public.meeting_participants') IS NOT NULL
            """))
            if versions != [revision] or fields != 10 or not trigger:
                raise SystemExit("Revision, columns or trigger mismatch. Rolling back.")
        print(f"Task 06 migration committed: {revision} (head), Google identity, delivery fields, participants and completion trigger verified.")
    finally:
        await engine.dispose()


def inspect(*args):
    return subprocess.check_output(DOCKER + list(args), env=local_env(), text=True, timeout=12).strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("target", choices=["google", "infra", "migrate", "start", "diagnose", "frontend", "celery", "dispatcher", *PORTS])
    parser.add_argument(
        "--resume-eligible-work",
        action="store_true",
        help="Explicitly allow the isolated consumer to resume lifecycle-eligible work.",
    )
    args = parser.parse_args()
    target = args.target
    if target == "google":
        configure_google()
        return
    env = local_env()
    if inspect("context", "inspect", "desktop-linux", "--format", "{{.Endpoints.docker.Host}}") != "npipe:////./pipe/dockerDesktopLinuxEngine":
        raise SystemExit("Expected the local Docker Desktop Linux engine")
    label = "label=com.docker.compose.project=" + PROJECT
    if target in ("start", "diagnose"):
        from task06_stack import run
        run(target, resume_eligible_work=args.resume_eligible_work)
        return
    if target == "infra":
        if (inspect("ps", "-aq", "--filter", label) or
                PROJECT + "_default" in inspect("network", "ls", "--format", "{{.Name}}").splitlines()):
            raise SystemExit("Task 06 resources already exist. Inspect before reuse.")
        env["TASK06_PG_PASSWORD"] = credentials()["password"]
        subprocess.run(COMPOSE + ["up", "-d", "--no-build", "--pull", "never", "--no-recreate",
                                 "--wait", "--wait-timeout", "90", "postgres", "redis", "qdrant"],
                       env=env, cwd=ROOT, check=True)
        print("Task 06 healthy: PostgreSQL 55436, Redis 56379, Qdrant 16336 (loopback only).")
        return

    healthy = inspect("ps", "--filter", label, "--filter", "health=healthy", "--format",
                      '{{.Label "com.docker.compose.service"}}').splitlines()
    if sorted(healthy) != ["postgres", "qdrant", "redis"]:
        raise SystemExit("Isolated infrastructure is not healthy")
    if target == "migrate":
        import asyncio
        asyncio.run(migrate(postgres_address(inspect)))
        return
    command, cwd, env = launch_spec(target, credentials())
    sys.exit(subprocess.call(command, cwd=cwd, env=env))


def launch_spec(target, keys):
    env = service_env(target, keys)
    if target == "frontend":
        command = ["node", "node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--port", "5173", "--strictPort"]
        cwd = ROOT / "frontend"
    else:
        service = {"celery": "worker", "dispatcher": "meeting"}.get(target, target)
        cwd = ROOT / "backend" / (service + "-service")
        command = [sys.executable, "-m"]
        if target == "celery":
            command += ["celery", "-A", "worker_queue.celery_app:celery_app", "worker", "--pool=solo",
                        "--concurrency=1", "--prefetch-multiplier=1", "--queues=celery", "--hostname=task06@localhost", "--loglevel=INFO"]
        elif target == "dispatcher":
            command += ["app.outbox_dispatcher"]
        else:
            command += ["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORTS[target])]
    return command, cwd, env


if __name__ == "__main__":
    main()
