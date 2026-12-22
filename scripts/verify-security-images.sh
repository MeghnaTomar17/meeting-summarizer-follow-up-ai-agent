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
# A reviewed archive is optional; an approval must never transfer to a rebuild.
services=(gateway-service meeting-service ai-service search-service worker-service nginx postgres redis ollama qdrant)
images=(converra-gateway:local converra-meeting:local converra-ai:local converra-search:local converra-worker:local converra-frontend:local converra-postgres:security-candidate converra-redis:security-candidate converra-ollama:security-candidate converra-qdrant:security-candidate)
if [[ -f infrastructure/production/reviewed-image-source.json ]]; then
    [[ "${GITHUB_ACTIONS:-}" == true && -n "${RUNNER_TEMP:-}" ]]
    reviewed=infrastructure/production/reviewed-image-source.json
    revision="$(jq -er '.revision | select(test("^[0-9a-f]{40}$"))' "$reviewed")"
    expected="$(jq -er '.archive_sha256 | select(test("^[0-9a-f]{64}$"))' "$reviewed")"
    # Only review metadata may change after the archived build.
    test -z "$(git diff --name-only "$revision" HEAD -- . ':!infrastructure/production/security-policy.json' ':!infrastructure/production/reviewed-image-source.json')"
    archive="$RUNNER_TEMP/reviewed-images/images.tar.gz"
    printf '%s  %s\n' "$expected" "$archive" | sha256sum -c -
    test "$(cat "$RUNNER_TEMP/reviewed-images/revision.txt")" = "$revision"
    docker load -i "$archive"
    mapfile -t approved_images < <(jq -r '.exceptions[].image' infrastructure/production/security-policy.json | sort -u)
    test "${#approved_images[@]}" -gt 0
    for image in "${approved_images[@]}"; do
        exact="$(docker image inspect --format '{{.Id}}' "$image")"
        jq -e --arg image "$image" --arg exact "$exact" '[.exceptions[] | select(.image == $image)] | length > 0 and all(.image_id == $exact)' infrastructure/production/security-policy.json >/dev/null
    done
    build=()
    for i in "${!services[@]}"; do
        if ! printf '%s\n' "${approved_images[@]}" | grep -Fxq "${images[$i]}"; then build+=("${services[$i]}"); fi
    done
    if ((${#build[@]})); then "${dc[@]}" build --pull --no-cache "${build[@]}"; fi
else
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
python3 scripts/evaluate-security-policy.py "$out" --seal-revision "$(git rev-parse HEAD)"
policy_exit=0
owner_args=()
if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
    owner_args=(--fetch-owner-proof --owner-proof "$out/owner-proof.txt")
fi
python3 scripts/evaluate-security-policy.py "$out" --approvals infrastructure/production/security-policy.json \
    --previous docs/engineering/evidence/security-residual-observations-0acc381.csv "${owner_args[@]}" || policy_exit=$?
# Archive residual-bearing images (shared layers deduplicated) only in isolated CI.
# They contain no runtime model data, credentials, or volumes. A later explicitly
# approved review can load the exact content-addressed images and rescan them.
if [[ "${GITHUB_ACTIONS:-}" == true && ! -f infrastructure/production/reviewed-image-source.json ]]; then
    mapfile -t residual_images < <(awk -F '\t' 'NR>1 && ($3>0 || $4>0) {print $1}' "$out/counts.tsv")
    if ((${#residual_images[@]})); then
        archive_dir="$RUNNER_TEMP/reviewable-images"
        mkdir "$archive_dir"
        printf '%s\n' "$(git rev-parse HEAD)" > "$archive_dir/revision.txt"
        docker save "${residual_images[@]}" | gzip -1 > "$archive_dir/images.tar.gz"
        # Bound artifact storage; do not publish a large unexpected bundle.
        if [[ "$(stat -c%s "$archive_dir/images.tar.gz")" -gt 1073741824 ]]; then
            # Only this freshly created CI artifact; never any application volume.
            rm -f "$archive_dir/images.tar.gz"
            echo 'Reviewable image archive exceeds the 1 GiB storage limit' >&2
            exit 1
        fi
        (cd "$archive_dir" && sha256sum images.tar.gz > images.sha256)
    fi
fi
exit "$policy_exit"
