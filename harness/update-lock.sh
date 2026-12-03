#!/usr/bin/env bash
set -euo pipefail

UV_IMAGE="${UV_IMAGE:-ghcr.io/astral-sh/uv:0.13.6-python3.13-trixie-slim}"
HARNESS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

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

mkdir -p "$HARNESS_DIR/.cache"

"$runtime" run --rm "${runtime_args[@]}" \
  --user "$(id -u):$(id -g)" \
  -e HOME=/tmp \
  -e UV_CACHE_DIR=/harness/.cache/uv \
  -e UV_PYTHON_DOWNLOADS=never \
  -v "$HARNESS_DIR:/harness:z" \
  -w /harness \
  "$UV_IMAGE" uv lock "$@"

printf '==> %s/uv.lock written; commit it with the change that needed it\n' "$HARNESS_DIR"
