#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
(
    cd backend
    uv sync --locked --python 3.12
    uv run --locked ruff check . ../tests ../benchmarks
)
(
    cd poc
    uv sync --locked --python 3.12
    uv run --locked ruff check . ../scripts
    result=$(uv run --locked pytest --collect-only -q)
    printf '%s\n' "$result"
    grep -Eq '^20 tests collected' <<< "$result"
)
(
    cd frontend
    pnpm install --frozen-lockfile
    pnpm lint
    pnpm typecheck
    pnpm build
)
