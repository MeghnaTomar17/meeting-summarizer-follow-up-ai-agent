#!/usr/bin/env bash
# Evaluation only: fresh GitHub-hosted Linux runner, no production secrets/volumes.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_OS:-}" == Linux ]]
cd "$(dirname "$0")/.."
variant="${1:?variant required}"
out="$RUNNER_TEMP/variant-reports"
mkdir -p "$out"
export TRIVY_DISABLE_TELEMETRY=true
case "$variant" in
    postgres-bookworm) base=postgres:16.16-bookworm@sha256:13549a9e842d6c688c77087e518976f54fa998fb961eeb642e9f86ff0af27caa ;;
    postgres-alpine) base= ;;
    postgres-trixie) base=postgres:16.16-trixie ;;
    redis-bookworm) base=redis:7.2-bookworm@sha256:6a8e28edea75d4d5e9c98447447cc6c69f5ddb451f79177b10d76e877a6bdee5 ;;
    redis-alpine) base= ;;
    nginx-slim) base= ;;
    qdrant-patched) base= ;;
    *) exit 2 ;;
esac
# Resolve official tags to immutable repository digests before execution.
if [[ -n "$base" ]]; then
    docker pull --platform linux/amd64 "$base"
    if [[ "$base" == *@sha256:* ]]; then image="$base"; else image="$(docker image inspect --format '{{index .RepoDigests 0}}' "$base")"; fi
    [[ "$image" =~ @sha256:[0-9a-f]{64}$ ]]
    printf '%s\n' "$image" > "$out/upstream-image.txt"
fi
case "$variant" in
    postgres-alpine|redis-alpine)
        service="${variant%-alpine}"
        image="converra-$service:security-candidate"
        docker build -t "$image" -f "infrastructure/docker/$service-security.Dockerfile" .
        ;;
    nginx-slim)
        image=converra-frontend:local
        docker build -t "$image" -f infrastructure/docker/frontend.Dockerfile .
        ;;
    qdrant-patched)
        image=converra-qdrant:security-candidate
        docker build -t "$image" -f infrastructure/docker/qdrant-security.Dockerfile .
        ;;
esac
id="$(docker image inspect --format '{{.Id}}' "$image")"
printf '%s\t%s\n' "$image" "$id" > "$out/image.txt"
trivy image --download-db-only
trivy --version > "$out/trivy-version.txt"
trivy image --image-src docker --scanners vuln --skip-db-update --severity HIGH,CRITICAL --format json --output "$out/scan.json" "$image"
jq -e --arg id "$id" '.Metadata.ImageID == $id and (.Results | length > 0)' "$out/scan.json" >/dev/null
jq -r '[.Results[].Vulnerabilities[]?.Severity] | [(map(select(.=="HIGH"))|length), (map(select(.=="CRITICAL"))|length)] | @tsv' "$out/scan.json" | tee "$out/counts.tsv"
# This comparison job records counts; the independent ten-image release gate
# still blocks unresolved findings. No Trivy ignore or filter is used.
docker build -t variant-python -f - . <<'EOF'
FROM python:3.12.16-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
COPY requirements.txt /tmp/requirements.txt
RUN pip install --disable-pip-version-check -r /tmp/requirements.txt pytest==8.3.4 && pip check
EOF
docker network create --internal variant-isolated
cid=
mock=
cleanup() {
    if [[ -n "$cid" ]]; then docker stop "$cid" >/dev/null || true; fi
    if [[ -n "$mock" ]]; then docker stop "$mock" >/dev/null || true; fi
}
trap cleanup EXIT
test_runner=(docker run --rm --network variant-isolated -v "$PWD:/repo" -v "$out:/evidence" -w /repo -e OTEL_SDK_DISABLED=true -e HF_HUB_DISABLE_TELEMETRY=1 -e DO_NOT_TRACK=1)
case "$variant" in
    postgres-*)
        cid="$(docker run -d --network variant-isolated --security-opt no-new-privileges --name disposable-pg -e POSTGRES_USER=ci -e POSTGRES_PASSWORD=ci-disposable-only -e POSTGRES_DB=converra_disposable_test "$image")"
        for i in {1..60}; do docker exec "$cid" pg_isready -h 127.0.0.1 -U ci && break; sleep 1; done
        docker exec "$cid" pg_isready -h 127.0.0.1 -U ci
        docker exec "$cid" postgres --version | tee "$out/version.txt"
        grep -Eq "PostgreSQL\) 16\.16([[:space:]]|$)" "$out/version.txt"
        docker top "$cid" > "$out/processes.txt"
        docker exec "$cid" sh -ec 'if command -v dpkg-query >/dev/null; then dpkg-query -W; else apk --no-network info -vv; fi' > "$out/packages.txt"
        docker exec "$cid" sh -ec 'ldd "$(command -v postgres)"' > "$out/postgres-linked.txt" 2>&1
        if [[ "$variant" == postgres-alpine ]]; then docker exec "$cid" sh -ec 'command -v gosu >/dev/null'; fi
        if docker exec "$cid" sh -c 'command -v gosu >/dev/null'; then
            gosu_bin="$RUNNER_TEMP/gosu.bin"
            docker cp "$cid:/usr/local/bin/gosu" "$gosu_bin"
            sha256sum "$gosu_bin" > "$out/gosu.sha256"
            go version -m "$gosu_bin" > "$out/gosu-build.txt"
            if [[ "$variant" == postgres-alpine ]]; then
                grep -Eq ': go1\.26\.12$' "$out/gosu-build.txt"
                grep -Fq 'vcs.revision=29b939aa5bd4dc588af765b8248f6e39150d2565' "$out/gosu-build.txt"
                docker exec "$cid" sh -ec 'test "$(id -u postgres)" = "$(gosu postgres id -u)"; test "$(id -g postgres)" = "$(gosu postgres id -g)"'
            fi
            # Stripped binaries may not expose symbols. Record that limitation.
            go tool nm "$gosu_bin" > "$out/gosu-symbols.txt" 2>&1 || true
        fi
        # Use a separate container: the official image trusts loopback by default.
        # Exercise the same network-authentication boundary as application clients.
        pg_ok=(docker run --rm --network variant-isolated -e PGPASSWORD=ci-disposable-only --entrypoint psql "$image" -h disposable-pg -U ci -d converra_disposable_test -v ON_ERROR_STOP=1)
        "${pg_ok[@]}" -c 'CREATE TABLE ci_restart_probe (id integer PRIMARY KEY); INSERT INTO ci_restart_probe VALUES (37);'
        if bad_auth="$(docker run --rm --network variant-isolated -e PGPASSWORD=incorrect --entrypoint psql "$image" -h disposable-pg -U ci -d converra_disposable_test -v ON_ERROR_STOP=1 -c 'SELECT 1' 2>&1)"; then
            echo 'Wrong password accepted over the application network' >&2; exit 1
        fi
        printf '%s\n' "$bad_auth" | tee "$out/postgres-auth-rejection.txt"
        grep -Fq 'password authentication failed' "$out/postgres-auth-rejection.txt"
        docker restart "$cid" >/dev/null
        for i in {1..60}; do docker exec "$cid" pg_isready -h 127.0.0.1 -U ci && break; sleep 1; done
        "${pg_ok[@]}" -Atc 'SELECT id FROM ci_restart_probe' | grep -qx 37
        "${pg_ok[@]}" -c 'DROP TABLE ci_restart_probe;'
        printf 'authenticated restart persistence passed\n' > "$out/postgres-restart.txt"
        testurl=postgresql+asyncpg://ci:ci-disposable-only@disposable-pg:5432/converra_disposable_test
        "${test_runner[@]}" -e DATABASE_URL="$testurl" variant-python python -m alembic upgrade head
        mapfile -t tests < <(git grep -l RUN_POSTGRES_INTEGRATION -- backend/tests/test_*.py)
        test "${#tests[@]}" -ge 9
        "${test_runner[@]}" -e DATABASE_URL=postgresql+asyncpg://unused:unused@disposable-pg:5432/unused_application -e POSTGRES_INTEGRATION_TEST_DATABASE_URL="$testurl" -e POSTGRES_TEST_EXPECTED_HOST=disposable-pg -e POSTGRES_TEST_EXPECTED_PORT=5432 -e POSTGRES_TEST_EXPECTED_DATABASE=converra_disposable_test -e RUN_POSTGRES_INTEGRATION=1 -e ANALYTICS_SAMPLE_FIXTURE_ID="$(cat /proc/sys/kernel/random/uuid)" variant-python python -m pytest -q "${tests[@]}" --junitxml=/evidence/postgres.xml
        ;;
    redis-*)
        cid="$(docker run -d --network variant-isolated --security-opt no-new-privileges --name disposable-redis "$image" redis-server --appendonly yes --requirepass ci-disposable-only --maxmemory-policy noeviction)"
        for i in {1..60}; do docker exec -e REDISCLI_AUTH=ci-disposable-only "$cid" redis-cli ping | grep -qx PONG && break; sleep 1; done
        docker exec -e REDISCLI_AUTH=ci-disposable-only "$cid" redis-cli ping | grep -qx PONG
        unauth="$(docker exec "$cid" redis-cli ping 2>&1 || true)"
        grep -q NOAUTH <<<"$unauth"
        wrongauth="$(docker exec -e REDISCLI_AUTH=incorrect "$cid" redis-cli ping 2>&1 || true)"
        grep -Eq 'WRONGPASS|NOAUTH' <<<"$wrongauth"
        docker exec -e REDISCLI_AUTH=ci-disposable-only "$cid" redis-cli CONFIG GET appendonly | grep -qx yes
        docker exec -e REDISCLI_AUTH=ci-disposable-only "$cid" redis-cli CONFIG GET maxmemory-policy | grep -qx noeviction
        docker exec "$cid" redis-server --version | tee "$out/version.txt"
        grep -Eq "v=7\.2\.17([[:space:]]|$)" "$out/version.txt"
        docker top "$cid" > "$out/processes.txt"
        docker exec "$cid" sh -ec 'if command -v dpkg-query >/dev/null; then dpkg-query -W; else apk --no-network info -vv; fi' > "$out/packages.txt"
        docker exec "$cid" sh -ec 'ldd "$(command -v redis-server)"' > "$out/redis-linked.txt" 2>&1
        "${test_runner[@]}" -e CELERY_BROKER_URL=redis://127.0.0.1:1/1 -e RUN_REDIS_CELERY_INTEGRATION=1 -e REDIS_CELERY_INTEGRATION_URL=redis://:ci-disposable-only@disposable-redis:6379/9 -e REDIS_CELERY_INTEGRATION_EXPECTED_HOST=disposable-redis -e REDIS_CELERY_INTEGRATION_EXPECTED_PORT=6379 -e REDIS_CELERY_INTEGRATION_EXPECTED_DATABASE=9 variant-python python -m pytest -q backend/tests/test_phase9_3_redis_celery.py --junitxml=/evidence/redis.xml
        docker exec -e REDISCLI_AUTH=ci-disposable-only "$cid" redis-cli set ci-persistence-check synthetic
        sleep 2 # Default appendfsync everysec; allow the write to become durable.
        docker restart "$cid" >/dev/null
        for i in {1..60}; do docker exec -e REDISCLI_AUTH=ci-disposable-only "$cid" redis-cli ping | grep -qx PONG && break; sleep 1; done
        docker exec -e REDISCLI_AUTH=ci-disposable-only "$cid" redis-cli get ci-persistence-check | grep -qx synthetic
        ;;
    qdrant-patched)
        cid="$(docker run -d --network variant-isolated --security-opt no-new-privileges --cap-drop ALL --name disposable-qdrant "$image")"
        docker top "$cid" > "$out/processes.txt"
        docker exec "$cid" sh -ec 'grep -E "^(CapEff|CapBnd|NoNewPrivs):" /proc/1/status; grep -Eq "^CapEff:[[:space:]]+0+$" /proc/1/status; grep -Eq "^CapBnd:[[:space:]]+0+$" /proc/1/status; grep -Eq "^NoNewPrivs:[[:space:]]+1$" /proc/1/status; ls -ld /qdrant /qdrant/storage; test -w /qdrant/storage' > "$out/qdrant-runtime-controls.txt"
        docker exec "$cid" sh -ec 'id; dpkg-query -W; for cmd in node npm sqlite3 krb5kdc kadmind systemd-homed; do command -v "$cmd" || true; done' > "$out/packages.txt"
        docker exec "$cid" sh -ec 'ldd /qdrant/qdrant' > "$out/qdrant-linked.txt" 2>&1 || printf '\nLinkage unavailable; review binary separately.\n' >> "$out/qdrant-linked.txt"
        "${test_runner[@]}" -i variant-python python - <<'PY'
import time
import urllib.request

for _ in range(60):
    try:
        if urllib.request.urlopen("http://disposable-qdrant:6333/readyz", timeout=2).status == 200:
            break
    except OSError:
        pass
    time.sleep(1)
else:
    raise SystemExit("Qdrant not ready")
PY
        # A synthetic point must survive restart in the isolated container storage.
        "${test_runner[@]}" -i variant-python python - <<'PY'
from qdrant_client import QdrantClient, models
client = QdrantClient(url="http://disposable-qdrant:6333", timeout=15)
client.create_collection("ci_restart_probe", vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE))
client.upsert("ci_restart_probe", points=[models.PointStruct(id=37, vector=[1.0, 0.0, 0.0], payload={"synthetic": True})], wait=True)
client.close()
PY
        docker restart "$cid" >/dev/null
        "${test_runner[@]}" -i variant-python python - <<'PY'
import time
from qdrant_client import QdrantClient
client = QdrantClient(url="http://disposable-qdrant:6333", timeout=5)
for _ in range(60):
    try:
        points = client.retrieve("ci_restart_probe", [37], with_payload=True)
        if points:
            assert points[0].payload == {"synthetic": True}
            break
    except (OSError, RuntimeError):
        pass
    except Exception as exc:
        if not exc.__class__.__module__.startswith(("qdrant_client", "httpx", "httpcore")):
            raise
    time.sleep(1)
else:
    raise SystemExit("Qdrant restart probe failed")
client.delete_collection("ci_restart_probe")
client.close()
PY
        printf 'synthetic point restart persistence passed\n' > "$out/qdrant-restart.txt"
        # The private dashboard is not needed by Converra. Confirm the vendor-
        # documented static-content override actually prevents serving it.
        "${test_runner[@]}" -i variant-python python - <<'PY'
import urllib.error
import urllib.request

try:
    urllib.request.urlopen("http://disposable-qdrant:6333/dashboard/", timeout=5)
except urllib.error.HTTPError as exc:
    assert exc.code == 404, exc.code
else:
    raise SystemExit("Qdrant dashboard remains accessible")
PY
        "${test_runner[@]}" -e QDRANT_URL=http://127.0.0.1:1 -e QDRANT_COLLECTION_NAME=meeting_chunks_qwen3_v1 -e QDRANT_INTEGRATION_URL=http://disposable-qdrant:6333 -e QDRANT_INTEGRATION_EXPECTED_HOST=disposable-qdrant -e QDRANT_INTEGRATION_EXPECTED_PORT=6333 -e RUN_QDRANT_INTEGRATION=1 -e RUN_QDRANT_QWEN3_COLLECTION_INTEGRATION=1 variant-python python -m pytest -q backend/tests/test_qdrant_integration.py backend/tests/test_qdrant_qwen3_collection_integration.py --junitxml=/evidence/qdrant.xml
        ;;
    nginx-slim)
        tls="$(mktemp -d)"
        openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=converra.meghnatomar.live -addext subjectAltName=DNS:converra.meghnatomar.live -keyout "$tls/privkey.pem" -out "$tls/fullchain.pem" 2>/dev/null
        mkdir "$tls/mock"
        printf 'ok\n' > "$tls/mock/health"
        mock="$(docker run -d --network variant-isolated --name gateway-service -v "$tls/mock:/mock:ro" -w /mock variant-python python -m http.server 8000)"
        cid="$(docker run -d --network variant-isolated --security-opt no-new-privileges -v "$tls/fullchain.pem:/tls/fullchain.pem:ro" -v "$tls/privkey.pem:/tls/privkey.pem:ro" "$image")"
        docker exec "$cid" nginx -v > "$out/version.txt" 2>&1
        grep -Eq "nginx/1\.30\.9([[:space:]]|$)" "$out/version.txt"
        docker exec "$cid" nginx -T > "$out/nginx-effective.txt" 2>&1
        ! grep -Eq '^[[:space:]]*(xslt_stylesheet|image_filter)[[:space:]]' "$out/nginx-effective.txt"
        c=(docker exec "$cid" curl --cacert /tls/fullchain.pem --resolve converra.meghnatomar.live:443:127.0.0.1)
        "${c[@]}" -fsS --retry 10 --retry-connrefused https://converra.meghnatomar.live/health | grep -qx ok
        "${c[@]}" -fsS https://converra.meghnatomar.live/meetings > "$out/spa.html"
        grep -q 'id="root"' "$out/spa.html"
        "${c[@]}" -fsS https://converra.meghnatomar.live/google-callback.html > /dev/null
        test "$(docker exec "$cid" curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1/)" = 308
        ;;
esac
