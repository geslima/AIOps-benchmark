#!/usr/bin/env bash
set -euo pipefail

UV_IMAGE="${UV_IMAGE:-ghcr.io/astral-sh/uv:0.13.6-python3.13-trixie-slim}"
HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$HARNESS_DIR/.." && pwd)"
ENV_FILE="${ENV_FILE:-$HARNESS_DIR/.env}"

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
[[ -f "$HARNESS_DIR/uv.lock" ]] || die "$HARNESS_DIR/uv.lock is missing; run harness/update-lock.sh first"
[[ -f "$ENV_FILE" ]] || die "$ENV_FILE is missing; copy harness/.env.example to it and fill in the keys you need"
(( (8#$(stat -c %a "$ENV_FILE") & 8#077) == 0 )) || die "$ENV_FILE holds API keys and must be private: chmod 600 $ENV_FILE"

mkdir -p "$HARNESS_DIR/.cache" "$HARNESS_DIR/results"

commit="$(git -C "$HARNESS_DIR" rev-parse --short=12 HEAD 2>/dev/null || echo unknown)"
if [[ "$commit" != unknown && -n "$(git -C "$HARNESS_DIR" status --porcelain -- . 2>/dev/null)" ]]; then
  commit="$commit-modified"
fi

tty=()
[[ -t 1 ]] && tty=(-t)

"$runtime" run --rm "${tty[@]}" "${runtime_args[@]}" --network host \
  --user "$(id -u):$(id -g)" \
  --env-file "$ENV_FILE" \
  -e HOME=/tmp \
  -e UV_CACHE_DIR=/workspace/harness/.cache/uv \
  -e UV_PROJECT_ENVIRONMENT=/workspace/harness/.cache/venv \
  -e UV_PYTHON_DOWNLOADS=never \
  -e UV_LINK_MODE=copy \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -e PYDANTIC_AI_NO_BANNER=1 \
  -e HARNESS_COMMIT="$commit" \
  -v "$REPO_DIR:/workspace:z" \
  -w /workspace/harness \
  "$UV_IMAGE" uv run --locked --quiet harness "$@"
