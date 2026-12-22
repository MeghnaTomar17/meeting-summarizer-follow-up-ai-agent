#!/usr/bin/env bash
# Run on an empty Linux CI runner. Builds and scans only, never starts services.
set -euo pipefail
cd "$(dirname "$0")/.."
command -v trivy >/dev/null
command -v jq >/dev/null
command -v python3 >/dev/null
export TRIVY_DISABLE_TELEMETRY=true
if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
    out="$RUNNER_TEMP/security-reports"
    mkdir "$out"
else
    out="$(mktemp -d)"
fi
echo "Evidence directory $out"
dc=(docker compose -p converra-security-ci --env-file infrastructure/production/.env.example
    -f docker-compose.production.yml -f infrastructure/production/security-candidates.yml)
"${dc[@]}" config --quiet
# Stage A builds once. Stage B loads ALL ten exact images, including clean ones.
services=(gateway-service meeting-service ai-service search-service worker-service nginx postgres redis ollama qdrant)
if [[ -f infrastructure/production/reviewed-image-source.json ]]; then
    [[ "${GITHUB_ACTIONS:-}" == true && -n "${RUNNER_TEMP:-}" ]]
    reviewed=infrastructure/production/reviewed-image-source.json
    revision="$(jq -er '.revision | select(test("^[0-9a-f]{40}$"))' "$reviewed")"
    expected="$(jq -er '.archive_sha256 | select(test("^[0-9a-f]{64}$"))' "$reviewed")"
    manifest_sha="$(jq -er '.scan_manifest_sha256 | select(test("^[0-9a-f]{64}$"))' "$reviewed")"
    git merge-base --is-ancestor "$revision" HEAD
    test -z "$(git diff --name-only "$revision" HEAD -- . ':!infrastructure/production/security-policy.json' ':!infrastructure/production/reviewed-image-source.json')"
    source_dir="$RUNNER_TEMP/reviewed-images"
    archive="$source_dir/images.tar.gz"
    printf '%s  %s\n' "$expected" "$archive" | sha256sum -c -
    printf '%s  %s\n' "$manifest_sha" "$source_dir/scans/scan-manifest.json" | sha256sum -c -
    test "$(cat "$source_dir/revision.txt")" = "$revision"
    python3 scripts/verify-release-archive.py "$source_dir" "$revision"
    jq -e --arg binding "release_archive_sha256=$expected" '.exceptions | all(.evidence | contains($binding))' infrastructure/production/security-policy.json >/dev/null
    docker load -i "$archive"
    while IFS=$'\t' read -r image exact high critical; do
        test "$(docker image inspect --format '{{.Id}}' "$image")" = "$exact"
    done < <(tail -n +2 "$source_dir/scans/counts.tsv")
elif [[ "${1:-}" == --preloaded-analytics-hotfix ]]; then
    # Dedicated hotfix preparation, not an approval path. The ordinary raw scan,
    # exact archive, owner-review and fail-closed policy gates below still run.
    [[ "${GITHUB_ACTIONS:-}" == true && "${GITHUB_REF:-}" == refs/heads/fix/analytics-overview-record-mapping ]]
    python3 scripts/verify-analytics-hotfix.py check-loaded "$RUNNER_TEMP/analytics-hotfix" "$(git rev-parse HEAD)"
else
    test "$#" -eq 0
    "${dc[@]}" build --pull --no-cache "${services[@]}"
fi
"${dc[@]}" config --images | sort -u > "$out/images.txt"
test "$(wc -l < "$out/images.txt")" -eq 10
trivy image --download-db-only
trivy --version > "$out/trivy-version.txt"
printf 'image\timage_id\tHIGH\tCRITICAL\n' > "$out/counts.tsv"
while IFS= read -r image; do
    id="$(docker image inspect --format '{{.Id}}' "$image")"
    report="$out/${id#sha256:}.json"
    trivy image --image-src docker --scanners vuln --skip-db-update --severity UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL --ignorefile "" --ignore-unfixed=false --list-all-pkgs \
        --format json --output "$report" "$image"
    jq -e --arg id "$id" '.Metadata.ImageID == $id and (.Results | length > 0)' "$report" >/dev/null
    # Exact-image process identity and installed command/package evidence.
    # No application entrypoint, network, secrets or volumes are used.
    if [[ "$image" == converra-* && "$image" != converra-ollama:* ]]; then
        runtime_opts=()
        if [[ "$image" == converra-qdrant:* ]]; then runtime_opts=(--cap-drop ALL); fi
        docker run --rm --network none --security-opt no-new-privileges "${runtime_opts[@]}" --entrypoint /bin/sh "$image" -ec '
            id
            grep -E "^(CapEff|CapBnd|NoNewPrivs):" /proc/self/status
            for cmd in mount nsenter systemd-homed krb5kdc kadmind infocmp dpkg-source sqlite3 node npm curl; do
                command -v "$cmd" || true
            done
            if command -v dpkg-query >/dev/null; then
                dpkg-query -W
                printf "\nLocales:\n"
                locale -a
                printf "\nApplication locale:\n"
                locale
                printf "\nKerberos configuration locations (names only):\n"
                for path in /etc/krb5.conf /etc/krb5.keytab /etc/krb5.conf.d; do
                    if test -e "$path"; then ls -ld "$path"; fi
                done
                for pkg in libsqlite3-0 libacl1; do
                    if dpkg-query -W "$pkg" >/dev/null 2>&1; then
                        apt-cache rdepends --installed "$pkg"
                    fi
                done
                if command -v python >/dev/null; then
                    python -c "import sqlite3, _sqlite3; print(sqlite3.sqlite_version, _sqlite3.__file__)"
                    ldd "$(python -c "import _sqlite3; print(_sqlite3.__file__)")"
                fi
                if test -x /qdrant/qdrant; then
                    ldd /qdrant/qdrant
                    printf "\nQdrant bundled asset and executable locations:\n"
                    find /qdrant -maxdepth 4 \( -name node_modules -o -name package.json -o -name "*.js" -o -name "*.spdx.json" -o -name entrypoint.sh \) -print
                    ls -ld /qdrant /qdrant/storage /qdrant/static 2>/dev/null || true
                fi
            else apk --no-network info -vv; fi
        ' > "$out/${id#sha256:}.runtime-inventory.txt"
    fi
    counts="$(jq -r '[.Results[].Vulnerabilities[]?.Severity] | [(map(select(.=="HIGH"))|length), (map(select(.=="CRITICAL"))|length)] | @tsv' "$report")"
    printf '%s\t%s\t%s\n' "$image" "$id" "$counts" >> "$out/counts.tsv"
done < "$out/images.txt"
cat "$out/counts.tsv"
# Probe the exact scanned Qdrant image rather than a separately rebuilt variant.
# No published port, external network, existing storage or production data.
qimage=converra-qdrant:security-candidate
qid="$(docker image inspect --format '{{.Id}}' "$qimage")"
qnet="security-exact-qdrant-$(cat /proc/sys/kernel/random/uuid)"
docker network create --internal "$qnet" >/dev/null
qcid="$(docker run -d --network "$qnet" --network-alias qdrant --security-opt no-new-privileges --cap-drop ALL "$qimage")"
trap 'docker stop "$qcid" >/dev/null || true' EXIT
asset="$(sed -n 's@^/qdrant/static/\(assets/.*\.js\)$@\1@p' "$out/${qid#sha256:}.runtime-inventory.txt" | sed -n '1p')"
test -n "$asset"
docker run --rm -i --network "$qnet" --entrypoint python converra-ai:local - "$asset" <<'PY' | tee "$out/${qid#sha256:}.qdrant-http.txt"
import sys, time, urllib.request, urllib.error
base = "http://qdrant:6333"
for _ in range(60):
    try:
        if urllib.request.urlopen(base + "/readyz", timeout=2).status == 200:
            break
    except OSError:
        pass
    time.sleep(1)
else:
    raise SystemExit("Exact Qdrant not ready")
for path in ("/dashboard/", "/dashboard/" + sys.argv[1], "/" + sys.argv[1], "/dashboard/qdrant-web-ui.spdx.json"):
    try:
        urllib.request.urlopen(base + path, timeout=5)
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        print(path, exc.code)
    else:
        raise SystemExit("Dashboard asset accessible: " + path)
PY
docker exec "$qcid" sh -ec 'grep -E "^(CapEff|CapBnd|NoNewPrivs):" /proc/1/status; grep -Eq "^CapEff:[[:space:]]+0+$" /proc/1/status; grep -Eq "^CapBnd:[[:space:]]+0+$" /proc/1/status; grep -Eq "^NoNewPrivs:[[:space:]]+1$" /proc/1/status; cat /qdrant/entrypoint.sh; test -w /qdrant/storage' > "$out/${qid#sha256:}.qdrant-entrypoint.txt"
docker stop "$qcid" >/dev/null
trap - EXIT
python3 scripts/evaluate-security-policy.py "$out" --seal-revision "$(git rev-parse HEAD)"
if [[ -f infrastructure/production/reviewed-image-source.json ]]; then
    # A newly available fix is a new decision even if the CVE identity is unchanged.
    python3 scripts/verify-release-archive.py "$source_dir" "$revision" "$out"
fi
policy_exit=0
owner_args=()
if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
    owner_args=(--fetch-owner-proof --owner-proof "$out/owner-proof.txt")
fi
python3 scripts/evaluate-security-policy.py "$out" --approvals infrastructure/production/security-policy.json \
    --previous docs/engineering/evidence/security-residual-observations-0acc381.csv "${owner_args[@]}" || policy_exit=$?
# Preserve the complete scanned release set, not just residual-bearing images.
# One docker save deduplicates shared layers, including the five backends.
if [[ "${GITHUB_ACTIONS:-}" == true && ! -f infrastructure/production/reviewed-image-source.json ]]; then
    archive_dir="$RUNNER_TEMP/reviewable-images-incomplete"
    mkdir "$archive_dir"
    printf '%s\n' "$(git rev-parse HEAD)" > "$archive_dir/revision.txt"
    cp -a "$out" "$archive_dir/scans"
    mapfile -t release_images < "$out/images.txt"
    # Bound compressed storage to 8 GiB; actual size and integrity are required.
    # Streaming avoids an additional uncompressed tar on the runner.
    limit=8589934592
    docker save "${release_images[@]}" | gzip -1 | head -c "$((limit+1))" > "$archive_dir/images.tar.gz" || {
        echo 'Complete image archive creation failed or exceeded storage limit' >&2; exit 1;
    }
    size="$(stat -c%s "$archive_dir/images.tar.gz")"
    echo "Complete ten-image compressed archive: $size bytes; limit $limit bytes"
    test "$size" -le "$limit"
    (cd "$archive_dir" && sha256sum images.tar.gz scans/scan-manifest.json > images.sha256)
    python3 scripts/verify-release-archive.py "$archive_dir" "$(git rev-parse HEAD)"
    mv "$archive_dir" "$RUNNER_TEMP/reviewable-images"
    archive_dir="$RUNNER_TEMP/reviewable-images"
    archive_hash="$(sha256sum "$archive_dir/images.tar.gz" | cut -d' ' -f1)"
    python3 scripts/prepare-security-owner-review.py "$archive_dir/scans" docs/engineering/evidence/security-residual-observations-5a6503d.csv "$out/owner-review" "$archive_hash"
    cp -a "$out/owner-review" "$archive_dir/owner-review"
fi
exit "$policy_exit"
