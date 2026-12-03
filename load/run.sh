#!/usr/bin/env bash
set -euo pipefail

K6_IMAGE="${K6_IMAGE:-docker.io/grafana/k6:2.3.0}"
LOAD_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RESULTS_ROOT="${RESULTS_ROOT:-$LOAD_DIR/results}"
SETTINGS=(TARGET DURATION HEALTHY_RATE DECOY_PER_MINUTE DECOY_MAX_CONCURRENT REPORT_AIRPORT REPORT_LAST_DAY
  REPORT_DAYS REPORT_START REPORT_INTERVAL DEPARTURES_FIRST_DAY DEPARTURES_LAST_DAY RANDOM_SEED USER_AGENT)

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

runtime_args=()
if command -v docker >/dev/null 2>&1; then
  runtime=docker
elif command -v podman >/dev/null 2>&1; then
  runtime=podman
  runtime_args=(--userns=keep-id)
else
  die "docker or podman is needed"
fi
[[ -f "$LOAD_DIR/data.json" ]] || die "$LOAD_DIR/data.json is missing; run load/extract-data.sh first"

run_id="$(date -u +%Y%m%dT%H%M%SZ)"
results="$RESULTS_ROOT/$run_id"
mkdir -p "$results"

env_args=()
for name in "${SETTINGS[@]}"; do
  if [[ -n "${!name:-}" ]]; then
    env_args+=(-e "$name")
    printf '%s=%s\n' "$name" "${!name}" >>"$results/settings.txt"
  fi
done
printf 'K6_IMAGE=%s\n' "$K6_IMAGE" >>"$results/settings.txt"

printf '==> Results go to %s\n' "$results"
started="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
printf 'started=%s\n' "$started" >"$results/window.txt"
status=0
"$runtime" run --rm "${runtime_args[@]}" --network host \
  --user "$(id -u):$(id -g)" \
  -v "$LOAD_DIR:/load:ro,z" \
  -v "$results:/results:z" \
  "${env_args[@]}" \
  "$K6_IMAGE" run --summary-mode=full --out json=/results/k6.json.gz /load/airline.js \
  2>&1 | tee "$results/k6.log" || status=$?
finished="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
printf 'finished=%s\n' "$finished" >>"$results/window.txt"

printf '==> Load window (UTC): %s to %s\n' "$started" "$finished"
exit "$status"
