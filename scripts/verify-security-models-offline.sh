#!/usr/bin/env bash
# Only an isolated Linux runner with pre-staged, independently verified model
# files. Never pulls models, accesses production, or attaches existing volumes.
set -euo pipefail
[[ "${CONVERRA_DISPOSABLE_MODEL_RUNNER:-}" == 1 && "$(uname -s)" == Linux ]]
[[ -n "${RUNNER_TEMP:-}" ]]
cd "$(dirname "$0")/.."
root="$(realpath -e "$RUNNER_TEMP")"
models="$(realpath -e "${1:?path to pre-staged verified model directory required}")"
counts="$(realpath -e "${2:?exact scanned counts.tsv required}")"
[[ "$models" == "$root/verified-models" && "$counts" == "$root/"* ]]
[[ -d "$models/manifests" && -d "$models/blobs" ]]
for image in converra-ai:local converra-qdrant:security-candidate converra-ollama:security-candidate; do
    expected="$(awk -F '\t' -v tag="$image" '$1==tag {print $2}' "$counts")"
    [[ "$expected" =~ ^sha256:[a-f0-9]{64}$ ]]
    test "$(docker image inspect --format '{{.Id}}' "$image")" = "$expected"
done
# The test dependency image is prebuilt using the existing variant script recipe.
docker image inspect variant-python >/dev/null
out="$(mktemp -d "$root/model-acceptance.XXXXXX")"
network="model-acceptance-$(cat /proc/sys/kernel/random/uuid)"
ollama= qdrant= modelcheck=
cleanup() {
    for cid in "$modelcheck" "$qdrant" "$ollama"; do
        if [[ -n "$cid" ]]; then docker stop "$cid" >/dev/null 2>&1 || true; fi
    done
}
trap cleanup EXIT
docker network create --internal "$network" >/dev/null
ollama="$(docker run -d --network "$network" --network-alias ollama --security-opt no-new-privileges --mount "type=bind,source=$models,target=/verified-models,readonly" -e OLLAMA_MODELS=/verified-models converra-ollama:security-candidate)"
qdrant="$(docker run -d --network "$network" --network-alias disposable-qdrant --security-opt no-new-privileges --cap-drop ALL converra-qdrant:security-candidate)"
for i in {1..60}; do docker exec "$ollama" ollama list && break; sleep 1; done
docker exec "$ollama" ollama list
modelcheck="$(docker create --network "$network" --security-opt no-new-privileges -e PYTHONPATH=/app/backend/ai-service:/app/backend converra-ai:local python /app/backend/scripts/verify-models.py --allow-generation)"
docker start -a "$modelcheck" | tee "$out/ollama-parity.log"
test "$(docker inspect --format '{{.State.ExitCode}}' "$modelcheck")" = 0
docker cp "$modelcheck:/app/parity/linux-parity.json" "$out/linux-parity.json"
# This existing test validates genuine Qwen retrieval and owner isolation.
docker run --rm --network "$network" -v "$PWD:/repo:ro" -v "$out:/evidence" -w /repo -e OTEL_SDK_DISABLED=true -e HF_HUB_DISABLE_TELEMETRY=1 -e DO_NOT_TRACK=1 -e PYTHONDONTWRITEBYTECODE=1 -e QDRANT_URL=http://127.0.0.1:1 -e QDRANT_COLLECTION_NAME=meeting_chunks_qwen3_v1 -e QDRANT_INTEGRATION_URL=http://disposable-qdrant:6333 -e QDRANT_INTEGRATION_EXPECTED_HOST=disposable-qdrant -e QDRANT_INTEGRATION_EXPECTED_PORT=6333 -e RUN_QDRANT_INTEGRATION=1 -e RUN_QDRANT_QWEN3_COLLECTION_INTEGRATION=1 -e RUN_OLLAMA_QDRANT_ROUNDTRIP=1 -e OLLAMA_INTEGRATION_URL=http://ollama:11434 variant-python python -m pytest -q -p no:cacheprovider backend/tests/test_qdrant_qwen3_collection_integration.py --junitxml=/evidence/qdrant-model.xml
# Explicitly reject skipped tests in this mandatory live gate.
python3 - "$out/qdrant-model.xml" <<'PY'
import sys, xml.etree.ElementTree as ET
suites = list(ET.parse(sys.argv[1]).iter("testsuite"))
assert suites and sum(int(s.get("tests", "0")) for s in suites) >= 4
assert all(int(s.get(k, "0")) == 0 for s in suites for k in ("errors", "failures", "skipped"))
PY
printf 'Offline model identity, parity, and real Qdrant embedding evidence: %s\n' "$out"
