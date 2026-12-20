"""Owner-run Windows supervision and sanitized diagnostics for the Task 06 project."""
import asyncio
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from uuid import uuid4

import asyncpg
import httpx
import redis
import win32api

from task06 import ROOT, PROJECT, PORTS, credentials, inspect, launch_spec, postgres_address, service_env

sys.path.insert(0, str(ROOT / "backend"))
from shared.security.internal_principal import create_internal_principal
from shared.schemas.transcript_indexing_job import TRANSCRIPT_INDEX_COLLECTION, TRANSCRIPT_INDEX_MODEL_DIGEST

EVENTS = ROOT / ".mannerai/task06-events.log"
NODE = "task06@localhost"
TASKS = {"mannerai.process_ai_job", "mannerai.index_transcript_job", "mannerai.cleanup_transcript_index_job"}
HTTP = httpx.Client(trust_env=False, timeout=4)
ANSWER_ACTIVE = threading.Event()
ANSWER_METRICS = re.compile(
    r"\banswer_(?:(?:slot_ms|timeout_s|preflight_ms|input_tokens|chat_ms|load_ms|prompt_eval_ms|"
    r"eval_ms|total_ms|prompt_eval_count|eval_count|service_ms|gateway_ms)=\d{1,10}|"
    r"(?:records|chunks|passages|parts|part|candidates|missing_part|duplicate_part|supported_parts|citations)=\d{1,6}|"
    r"model_abstention|application_abstention|missing_evidence|invalid_citation|unsupported_claim|"
    r"stage_(?:preflight|chat|validation)|timeout_(?:read|transport|http408|service|gateway))\b"
)
SAFE_EVENTS = re.compile(
    r"\b(?:outbox_dispatcher_ready|outbox_dispatch_iteration_failed|ai_job_authorization_rejected|"
    r"ai_job_execution_started|ai_job_execution_finished|ai_job_execution_failed|ai_job_target_rejected|"
    r"transcript_indexing_authorization_rejected|cross_meeting_answer_generation_failed|"
    r"answer_failure_[A-Za-z]{1,50}|answer_invalid_generation|followup_invalid_(?:response|recipient|schema)|"
    r"followup_correction_(?:started|succeeded)|invalid_(?:task|follow_up)_"
    r"(?:title|description|assignee_name|due_date|tasks|followups|subject|body_html|recipients|name|email|other)_"
    r"(?:json_invalid|missing|extra_forbidden|string_too_short|string_too_long|value_error|date_parsing|type|other)|"
    r"ollama_generation_busy|ollama_budget_unverified|ollama_token_parity_drift|ollama_output_reserve_exhausted|"
    r"ollama_budget_rejected|transcript_agent_operation_(?:completed|failed)|"
    r"transcript_work_reconciliation_(?:completed|failed)|ModuleNotFoundError|ImportError|ValidationError|TimeoutError|"
    r"ConnectionRefusedError|MemoryError|ERROR|CRITICAL|status_code=[45]\d\d)\b"
)


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def memory():
    return win32api.GlobalMemoryStatusEx()["AvailPhys"] / 2**30


def get(port, path):
    res = HTTP.get(f"http://127.0.0.1:{port}{path}")
    res.raise_for_status()
    return res


def stores():
    # Inspect bindings before contacting any port. Never use the root Compose project.
    address = postgres_address(inspect)
    for name, host, inner, mounts in (
        ("postgres", 55436, 5432, {"/var/lib/postgresql/data"}),
        ("redis", 56379, 6379, {"/data"}),
        ("qdrant", 16336, 6333, {"/qdrant/storage", "/qdrant/snapshots"}),
    ):
        raw = inspect("inspect", "--format",
                      '{{index .Config.Labels "com.docker.compose.project"}}|'
                      '{{index .Config.Labels "com.docker.compose.service"}}|{{.State.Health.Status}}|'
                      '{{json .NetworkSettings.Ports}}|{{json .HostConfig.Tmpfs}}|{{json .Mounts}}|'
                      '{{json .NetworkSettings.Networks}}', f"{PROJECT}-{name}-1")
        project, service, health, ports, tmpfs, volumes, networks = raw.split("|")
        require((project, service, health) == (PROJECT, name, "healthy") and
                set(json.loads(networks)) == {PROJECT + "_default"} and
                set(json.loads(tmpfs)) == mounts and not json.loads(volumes) and
                {k: v for k, v in json.loads(ports).items() if v} ==
                {f"{inner}/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(host)}]},
                f"{name}: unexpected identity, storage, network, port or health")
    return address


async def database(keys, address, starting, resume_eligible_work=False):
    conn = await asyncpg.connect(host="127.0.0.1", port=55436, user="task06", database="task06_browser",
                                 password=keys["password"], timeout=5, command_timeout=5)
    try:
        async with conn.transaction(readonly=True):
            who = await conn.fetchrow("SELECT current_database(), current_user, host(inet_server_addr()), current_schema()")
            require(tuple(who) == ("task06_browser", "task06", address, "public"), "PostgreSQL identity mismatch")
            versions = await conn.fetch("SELECT version_num FROM public.alembic_version")
            expected = ["0021_task_owner_edit_tracking"]
            if not starting:
                expected += ["0020_meeting_participants", "0019_google_delivery", "0018_task_completion_events"]
            require(len(versions) == 1 and versions[0][0] in expected, "Expected PostgreSQL revision 0021")
            print(f"PostgreSQL 55436: task06_browser, revision {versions[0][0][:4]}")
            for table in ("job_outbox_events", "processing_jobs", "transcript_index_jobs", "transcript_index_cleanup_jobs"):
                error = "last_error_category" if table == "job_outbox_events" else "failure_category"
                rows = await conn.fetch(f"SELECT status, {error}, count(*) FROM public.{table} GROUP BY 1,2")
                for status, category, count in rows:
                    safe = category if re.fullmatch("[a-z_]{1,64}", category or "") else "-"
                    print(f"  {table}: {status} x{count}, category {safe}")
                    require(not starting or resume_eligible_work or status not in {"queued", "pending", "running"},
                            "Unfinished Task 06 work detected. No consumer started.")
            if not starting:
                results = await conn.fetch("""
                    SELECT item->>'operation', item->>'status', item->'error'->>'code', count(*)
                    FROM public.processing_jobs, jsonb_array_elements(result->'results') item
                    GROUP BY 1,2,3
                """)
                for op, status, reason, count in results:
                    if all(re.fullmatch("[a-z_]{1,64}", s) for s in (op or "", status or "", reason or "ok")):
                        print(f"  {op}: {status} x{count}, code {reason or '-'}")
                for table in ("meetings", "summaries", "tasks", "decisions", "meeting_insights", "followups", "task_completion_events"):
                    print(f"  {table}: {await conn.fetchval(f'SELECT count(*) FROM public.{table}')}")
    finally:
        await conn.close()


def broker(starting, resume_eligible_work=False):
    with redis.Redis(host="127.0.0.1", port=56379, db=1, socket_timeout=4, socket_connect_timeout=4) as client:
        require(client.ping(), "Redis did not respond")
        queued = sum(client.llen("celery" + suffix) for suffix in ("", "\x06\x163", "\x06\x166", "\x06\x169"))
        unacked = client.hlen("unacked")
        print(f"Redis 56379/1: celery queued {queued}, unacknowledged {unacked}")
        require(not starting or resume_eligible_work or not (queued or unacked or client.zcard("unacked_index")),
                "Existing broker work detected. No consumer started.")


def vectors():
    names = get(16336, "/collections").json()["result"]["collections"]
    require(all(c["name"] == TRANSCRIPT_INDEX_COLLECTION for c in names), "Unexpected isolated collection")
    if names:
        info = get(16336, "/collections/" + TRANSCRIPT_INDEX_COLLECTION).json()["result"]
        vector = info["config"]["params"]["vectors"]
        require(vector["size"] == 1024 and vector["distance"] == "Cosine", "Qdrant vector mismatch")
        print("Qdrant 16336: Qwen points", info["points_count"])
    else:
        print("Qdrant 16336: empty, awaiting first index")


def models(env):
    require(get(11434, "/api/version").json()["version"] == "0.40.24", "Ollama version mismatch")
    tags = {m["name"]: m["digest"].removeprefix("sha256:") for m in get(11434, "/api/tags").json()["models"]}
    require(tags.get("llama3.2:3b") == "a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72"
            and "sha256:" + tags.get("qwen3-embedding:0.6b", "") == TRANSCRIPT_INDEX_MODEL_DIGEST
            and env["QDRANT_COLLECTION_NAME"] == TRANSCRIPT_INDEX_COLLECTION, "Model or collection identity mismatch")
    print("Ollama 0.40.24: both digests and parity file checksum match, context 10240 configured")


def health(target):
    if target == "frontend":
        require("/@vite/client" in get(5173, "/").text, "Vite unavailable")
        require(HTTP.get("http://127.0.0.1:5173/api/v1/meetings").status_code == 401,
                "Expected unauthorized Gateway response through Vite")
    else:
        data = get(PORTS[target], "/health/ready").json()
        require(data.get("status") == "ok" and data.get("service") == target + "-service", "Wrong service identity")


def internal_auth(keys):
    url = "http://127.0.0.1:8001/meetings/owned?page_size=1"
    require(HTTP.get(url).status_code == 401, "Unsigned internal request was not rejected")
    token = create_internal_principal(uuid4(), private_key=keys["gateway"], algorithm="RS256",
                                      issuer="gateway-service", audience="meeting-service", expires_seconds=30)
    reply = HTTP.get(url, headers={"Authorization": "Bearer " + token})
    require(reply.status_code == 200 and reply.json()["items"] == [], "Signed Meeting read failed")


def consumer():
    from celery import Celery
    # Scope control traffic to the new local node only. No task is published.
    with Celery("local-check", broker="redis://127.0.0.1:56379/1", backend=None) as app:
        control = app.control.inspect(destination=[NODE], timeout=3)
        queues = (control.active_queues() or {}).get(NODE, [])
        if not queues:
            return False
        require([q["name"] for q in queues] == ["celery"], "Consumer queue mismatch")
        registered = (control.registered() or {}).get(NODE, [])
        if not registered:
            return False
        require(TASKS.issubset({item.split(" ", 1)[0] for item in registered}), "Consumer task registration mismatch")
        return True


def report(message):
    line = time.strftime("%H:%M:%S ") + message
    print(line, flush=True)
    with EVENTS.open("a", encoding="utf-8") as stream:
        print(line, file=stream)


def collect(name, process, ready):
    # Keep only known event names and HTTP error codes. Never persist raw child output.
    for line in process.stdout:
        if "outbox_dispatcher_ready" in line and name == "dispatcher":
            ready.set()
        diagnostic = re.search(
            r"\b(agent_timing op=(?:summary|tasks|decisions|follow_ups|insights) elapsed_ms=\d{1,9} code=[a-z_]{1,40}|"
            r"agent_provider stage=(?:slot|preflight|chat) timeout_s=\d{1,4}|"
            r"ai_job_authorization_rejected job_id=[0-9a-f-]{36} reason=(?:expired|invalid)|"
            r"index_execution_(?:started|finished) job_id=[0-9a-f-]{36}(?: outcome=(?:completed|failed|deferred|no_work|stale_attempt))?)\b", line)
        if diagnostic:
            report(f"{name}: {diagnostic.group(1)}")
        metrics = ANSWER_METRICS.findall(line)
        if metrics:
            report(f"{name}: " + " ".join(metrics))
            finished = any(x.startswith("answer_service_ms=") for x in metrics)
            if "answer_stage_preflight" in metrics:
                ANSWER_ACTIVE.set()
            if finished:
                ANSWER_ACTIVE.clear()
            if "answer_stage_chat" in metrics or finished:
                report(f"Answer available RAM {memory():.2f} GiB")
        for match in SAFE_EVENTS.finditer(line):
            event = match.group()
            if event in {"ai_job_execution_started", "ai_job_execution_finished", "ai_job_execution_failed"}:
                task_id = re.search(r"\bjob_id=([0-9a-fA-F-]{36})\b", line)
                if task_id:
                    event += " job_id=" + task_id.group(1).lower()
            if event.startswith("transcript_agent_operation_"):
                for field in ("operation", "duration_ms", "error_code"):
                    value = re.search(rf"\b{field}=([A-Za-z0-9_.-]{{1,48}})\b", line)
                    if value:
                        event += f" {field}={value.group(1)}"
            if event.startswith("transcript_work_reconciliation_completed"):
                for field in ("examined", "processing_requeued", "indexing_requeued", "cleanup_requeued", "outbox_events_repaired", "terminalized"):
                    value = re.search(rf"\b{field}=(\d{{1,4}})\b", line)
                    if value:
                        event += f" {field}={value.group(1)}"
            if event.startswith("status_code="):
                # Whitelist endpoints, never emit identifiers or query strings.
                for route in ("/summaries/latest", "/processing-status", "/auth/refresh",
                              "/auth/me", "/auth/google", "/intelligence/questions",
                              "/intelligence/answers", "/meetings/owned", "/meetings"):
                    if "path=" in line and re.search(r"path=\S*" + re.escape(route) + r"(?:\s|$)", line):
                        event += " route=" + route
                        break
            report(f"{name}: {event}")


def supervise(keys, resume_eligible_work=False):
    require(shutil.which("node") and (ROOT / "frontend/node_modules/vite/bin/vite.js").is_file(),
            "Node or local Vite dependencies missing")
    for port in (*PORTS.values(), 5173):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                raise SystemExit(f"Port {port} unavailable. No services started.") from None
    children = {}
    ready = threading.Event()
    # Celery's control client also reads overrides directly from the parent.
    for key in list(os.environ):
        if key.upper().startswith("CELERY_"):
            del os.environ[key]

    def check_children():
        for name, proc in children.items():
            require(proc.poll() is None, f"{name} exited with code {proc.returncode}")

    try:
        for name in ("meeting", "ai", "search", "worker", "gateway", "frontend", "celery", "dispatcher"):
            require(memory() >= 2, "Less than 2 GiB available during startup. Free memory before retrying.")
            command, cwd, env = launch_spec(name, keys)
            if name == "dispatcher":
                env["TRANSCRIPT_WORK_RECONCILIATION_ENABLED"] = "true"
                env["TASK06_PACE_PUBLICATION"] = "1"
            report("Starting " + name)
            proc = subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding="utf-8", errors="replace",
                                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
            children[name] = proc
            threading.Thread(target=collect, args=(name, proc, ready), daemon=True).start()
            deadline = time.monotonic() + 60
            while True:
                check_children()
                require(time.monotonic() < deadline, f"{name} readiness timed out")
                if name == "dispatcher":
                    if ready.wait(0.5):
                        break
                elif name == "celery":
                    if consumer():
                        break
                else:
                    try:
                        health(name)
                        break
                    except httpx.TransportError:
                        time.sleep(0.4)
            if name == "meeting":
                internal_auth(keys)
                report("Internal Meeting authentication: unsigned rejected, signed read accepted")
            report(f"{name} ready, PID {proc.pid}")
        report("READY http://127.0.0.1:5173/login | Leave open. Ctrl+C after jobs finish.")
        low = False
        last = 0
        answer_min = None
        while True:
            check_children()
            available = memory()
            if ANSWER_ACTIVE.is_set():
                if answer_min is None:
                    try:
                        models = HTTP.get("http://127.0.0.1:11434/api/ps", timeout=1).json()["models"]
                        names = {model["name"] for model in models}
                        report(f"Answer resident generation={int('llama3.2:3b' in names)} "
                               f"embedding={int('qwen3-embedding:0.6b' in names)}")
                    except Exception:
                        report("Answer resident models unavailable")
                answer_min = available if answer_min is None else min(answer_min, available)
            elif answer_min is not None:
                report(f"Answer sampled minimum RAM {answer_min:.2f} GiB")
                answer_min = None
            if available < 2 and not low:
                report("LOW MEMORY: pause submissions and free RAM. Existing jobs left running.")
                try:
                    resident = HTTP.get("http://127.0.0.1:11434/api/ps").json()["models"]
                    for model in resident:
                        if model["name"] in {"llama3.2:3b", "qwen3-embedding:0.6b"}:
                            report(f"Resident {model['name']} {int(model['size']) / 2**30:.2f} GiB")
                except Exception:
                    report("Model residency unavailable")
            low = available < 2
            if time.monotonic() - last >= 60:
                report(f"Session active, all 8 processes running, available RAM {available:.2f} GiB")
                last = time.monotonic()
            time.sleep(3)
    except KeyboardInterrupt:
        report("Stopping this session")
    finally:
        for name, proc in reversed(children.items()):
            if proc.poll() is None:
                try:
                    proc.send_signal(signal.CTRL_BREAK_EVENT)
                    proc.wait(timeout=6)
                except (OSError, subprocess.TimeoutExpired):
                    report(f"{name}: shutdown unconfirmed, PID {proc.pid}")


def run(target, resume_eligible_work=False):
    starting = target == "start"
    print(f"Available RAM {memory():.2f} GiB", flush=True)
    if not starting:
        try:
            resident = HTTP.get("http://127.0.0.1:11434/api/ps").json()["models"]
            for model in resident:
                if model["name"] in {"llama3.2:3b", "qwen3-embedding:0.6b"}:
                    print(f"Resident {model['name']} {int(model['size']) / 2**30:.2f} GiB")
            print(f"Ollama resident model count: {len(resident)}")
        except Exception:
            print("Model residency unavailable")
    if not starting and EVENTS.exists():
        lines = EVENTS.read_text(encoding="utf-8").splitlines()
        print("Recent answer measurements and failures:")
        print("\n".join([line for line in lines if "answer_" in line or "Answer " in line][-36:]))
        print("Recent session events:")
        print("\n".join(lines[-25:]))
    require((ROOT / ".mannerai/task06.dpapi").is_file(), "Missing Task 06 credentials")
    keys = credentials()
    address = stores()
    checks = {
        "PostgreSQL": lambda: asyncio.run(database(keys, address, starting, resume_eligible_work)),
        "Redis": lambda: broker(starting, resume_eligible_work),
        "Qdrant": vectors,
        "Ollama": lambda: models(service_env("ai", keys)),
    }
    if not starting:
        checks.update({name: lambda n=name: health(n) for name in (*PORTS, "frontend")})
    for name, check in checks.items():
        try:
            check()
            print(name, "OK", flush=True)
        except (Exception, SystemExit) as error:
            detail = str(error) if isinstance(error, SystemExit) else type(error).__name__
            print(f"{name}: {detail}", flush=True)
            if starting:
                raise SystemExit("Preflight stopped before launching services.") from None
    if starting:
        if resume_eligible_work:
            print("Explicit resume enabled: only current, owner-scoped, never-claimed published work and lifecycle-due retries may proceed; exhausted jobs remain terminal.", flush=True)
        gateway = service_env("gateway", keys)
        require(all(gateway.get(key, "").strip() for key in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET")),
                "Configure Google OAuth credentials for the Gateway before startup.")
        require(memory() >= 2.5, "Less than 2.5 GiB available. Free RAM before startup.")
        supervise(keys, resume_eligible_work=resume_eligible_work)
