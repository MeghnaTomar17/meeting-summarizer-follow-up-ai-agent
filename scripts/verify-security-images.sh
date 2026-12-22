#!/usr/bin/env bash
# Run on an empty Linux CI runner. Builds and scans only, never starts services.
set -euo pipefail
cd "$(dirname "$0")/.."
command -v trivy >/dev/null
command -v jq >/dev/null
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
"${dc[@]}" build --pull --no-cache gateway-service meeting-service ai-service search-service worker-service nginx postgres redis ollama qdrant
"${dc[@]}" config --images | sort -u > "$out/images.txt"
test "$(wc -l < "$out/images.txt")" -eq 10
trivy image --download-db-only
trivy --version > "$out/trivy-version.txt"
printf 'image\timage_id\tHIGH\tCRITICAL\n' > "$out/counts.tsv"
hold=0
while IFS= read -r image; do
    id="$(docker image inspect --format '{{.Id}}' "$image")"
    report="$out/${id#sha256:}.json"
    trivy image --image-src docker --scanners vuln --skip-db-update --severity HIGH,CRITICAL \
        --format json --output "$report" "$image"
    jq -e --arg id "$id" '.Metadata.ImageID == $id and (.Results | length > 0)' "$report" >/dev/null
    # Exact-image process identity and installed command/package evidence.
    # No application entrypoint, network, secrets or volumes are used.
    if [[ "$image" == converra-* && "$image" != converra-ollama:* ]]; then
        docker run --rm --network none --security-opt no-new-privileges --entrypoint /bin/sh "$image" -ec '
            id
            grep -E "^(CapEff|CapBnd|NoNewPrivs):" /proc/self/status
            for cmd in mount nsenter systemd-homed krb5kdc kadmind infocmp dpkg-source sqlite3 node npm curl; do
                command -v "$cmd" || true
            done
            if command -v dpkg-query >/dev/null; then
                dpkg-query -W
                for pkg in libsqlite3-0 libacl1; do
                    if dpkg-query -W "$pkg" >/dev/null 2>&1; then
                        apt-cache rdepends --installed "$pkg"
                    fi
                done
                if command -v python >/dev/null; then
                    python -c "import sqlite3, _sqlite3; print(sqlite3.sqlite_version, _sqlite3.__file__)"
                    ldd "$(python -c "import _sqlite3; print(_sqlite3.__file__)")"
                fi
                if test -x /qdrant/qdrant; then ldd /qdrant/qdrant; fi
            else apk --no-network info -vv; fi
        ' > "$out/${id#sha256:}.runtime-inventory.txt"
    fi
    counts="$(jq -r '[.Results[].Vulnerabilities[]?.Severity] | [(map(select(.=="HIGH"))|length), (map(select(.=="CRITICAL"))|length)] | @tsv' "$report")"
    printf '%s\t%s\t%s\n' "$image" "$id" "$counts" >> "$out/counts.tsv"
    if [[ "$counts" != $'0\t0' ]]; then hold=1; fi
done < "$out/images.txt"
cat "$out/counts.tsv"
exit "$hold"
