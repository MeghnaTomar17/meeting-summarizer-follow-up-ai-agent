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
"${dc[@]}" pull postgres redis qdrant
"${dc[@]}" build --pull --no-cache gateway-service meeting-service ai-service search-service worker-service nginx ollama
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
    counts="$(jq -r '[.Results[].Vulnerabilities[]?.Severity] | [(map(select(.=="HIGH"))|length), (map(select(.=="CRITICAL"))|length)] | @tsv' "$report")"
    printf '%s\t%s\t%s\n' "$image" "$id" "$counts" >> "$out/counts.tsv"
    if [[ "$counts" != $'0\t0' ]]; then hold=1; fi
done < "$out/images.txt"
cat "$out/counts.tsv"
exit "$hold"
