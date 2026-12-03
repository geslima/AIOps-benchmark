#!/usr/bin/env bash
set -euo pipefail

K6_IMAGE="${K6_IMAGE:-grafana/k6:2.3.0}"
LOAD_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NAME=airline-background

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

command -v docker >/dev/null 2>&1 || die "docker is needed to run k6"
[[ -f "$LOAD_DIR/data.json" ]] || die "$LOAD_DIR/data.json is missing; run load/extract-data.sh first"

running() { [[ -n "$(docker ps -aq --filter "name=^/${NAME}\$")" ]]; }

case "${1:-}" in
  start)
    running && die "background traffic is already running; stop it first with $0 stop"
    docker run -d --name "$NAME" --restart unless-stopped --network host \
      --user "$(id -u):$(id -g)" \
      --log-opt max-size=10m --log-opt max-file=2 \
      -v "$LOAD_DIR:/load:ro" \
      -e TARGET -e BACKGROUND_RATE -e BACKGROUND_DECOY_PER_MINUTE -e DECOY_MAX_CONCURRENT -e USER_AGENT \
      -e RANDOM_SEED="${RANDOM_SEED:-$(date -u +%s)}" \
      "$K6_IMAGE" run --quiet /load/background.js >/dev/null
    printf '==> Background traffic started at %s: %s healthy requests per second, %s passenger searches per minute\n' \
      "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${BACKGROUND_RATE:-8}" "${BACKGROUND_DECOY_PER_MINUTE:-20}"
    ;;
  stop)
    running || die "background traffic is not running"
    docker rm -f "$NAME" >/dev/null
    printf '==> Background traffic stopped at %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    ;;
  status)
    if running; then
      docker ps -a --filter "name=^/${NAME}\$" --format '{{.Names}}: {{.Status}}, started {{.CreatedAt}}'
    else
      printf 'background traffic is not running\n'
    fi
    ;;
  *)
    printf 'usage: %s start|stop|status\n' "$0" >&2
    exit 2
    ;;
esac
