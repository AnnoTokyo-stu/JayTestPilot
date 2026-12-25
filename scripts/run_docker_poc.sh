#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
rebuild=false
if [ "${1:-}" = "--build" ]; then
    rebuild=true
    shift
fi
test_file="${1:-$repo_root/poc/tests/test_generated_login.py}"
if [ ! -f "$test_file" ]; then
    printf 'Generate the login test first. Missing: %s\n' "$test_file" >&2
    exit 2
fi

export RUNNER_UID="$(id -u)" RUNNER_GID="$(id -g)"
if [ "$RUNNER_UID" -eq 0 ]; then
    echo 'Run as a regular WSL user.' >&2
    exit 2
fi

export JAYTESTPILOT_RUN_ID="run_$(date -u +%Y%m%dT%H%M%SZ)_$(od -An -N3 -tx1 /dev/urandom | tr -d ' \n')"
export RUNNER_TEST_FILE="$(realpath "$test_file")"
export RUNNER_RUN_DIR="$repo_root/artifacts/runs/$JAYTESTPILOT_RUN_ID"
mkdir -p "$repo_root/artifacts/runs"
mkdir "$RUNNER_RUN_DIR"
printf 'Evidence: %s\n' "$RUNNER_RUN_DIR"

compose=(docker compose --project-name "jaytestpilot-${JAYTESTPILOT_RUN_ID,,}" --file "$repo_root/poc/runner/compose.yaml")
cleanup() {
    "${compose[@]}" logs --no-color juice-shop > "$RUNNER_RUN_DIR/sut.log" 2>&1 || true
    "${compose[@]}" down --timeout 5 >> "$RUNNER_RUN_DIR/runner.log" 2>&1 || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

"${compose[@]}" config > "$RUNNER_RUN_DIR/compose.yaml"
{
    if "$rebuild" || ! docker image inspect jaytestpilot-poc-runner:py312-pw1653 >/dev/null 2>&1; then
        "${compose[@]}" build runner
    fi
    "${compose[@]}" up -d --wait --wait-timeout 90 juice-shop
    "${compose[@]}" run --rm --no-deps -T runner
} 2>&1 | tee "$RUNNER_RUN_DIR/runner.log"
