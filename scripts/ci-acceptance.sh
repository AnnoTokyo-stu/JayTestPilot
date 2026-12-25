#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd -- "$repo"
umask 077
output_root=${JTP_CI_EVIDENCE_DIR:-"$repo/artifacts/ci"}
mkdir -p -- "$output_root"
output_root=$(cd -- "$output_root" && pwd)
out=$(mktemp -d "$output_root/run-XXXXXXXX")
project="jtp-ci-$(basename "$out" | tr '[:upper:]' '[:lower:]')"
export COMPOSE_PROJECT_NAME="$project"
export JTP_API_RUNNER_IMAGE="$project-api-runner:ci"
export JTP_WEB_RUNNER_IMAGE="$project-web-runner:ci"
export JTP_PERF_RUNNER_IMAGE="$project-perf-runner:ci"
export JTP_POSTMAN_RUNNER_IMAGE="$project-postman-runner:ci"
export JTP_JMETER_RUNNER_IMAGE="$project-jmeter-runner:ci"
export JTP_PERF_ENABLED=true
export JTP_DOCKER_SOCKET_GID=${JTP_DOCKER_SOCKET_GID:-$(stat -c '%g' /var/run/docker.sock)}
unset POSTGRES_PASSWORD SUT_A_ORDER_TOKEN SUT_B_ORDER_TOKEN
unset JayTestPilot_ACCESS_GRANTS JayTestPilot_MODEL_SECRETS JayTestPilot_MCP_TOKEN
unset JayTestPilot_CI_SOURCES JayTestPilot_TARGET_GRANTS
export JayTestPilot_ACCESS_MODE=local
config=$(mktemp)
printf 'Evidence directory: %s\n' "$out"
python3 - <<'PY' > "$config"
from secrets import token_hex

for name in ("POSTGRES_PASSWORD", "SUT_A_ORDER_TOKEN", "SUT_B_ORDER_TOKEN"):
    print(f"{name}={token_hex(24)}")
PY
compose=(docker compose --project-name "$project" --env-file "$config"
    -f infrastructure/compose/compose.yaml -f infrastructure/compose/deploy.yaml
    -f infrastructure/compose/ci.yaml)
if [[ -n ${JTP_CI_COMPOSE_OVERRIDE:-} ]]; then
    compose+=(-f "$JTP_CI_COMPOSE_OVERRIDE")
fi
cleanup() {
    local status=$?
    trap - EXIT
    set +e
    "${compose[@]}" logs --no-color > "$out/services.log" 2>&1
    "${compose[@]}" --profile runner --profile tests down --volumes --rmi local > "$out/cleanup.log" 2>&1
    local stopped=$?
    for image in "$JTP_API_RUNNER_IMAGE" "$JTP_WEB_RUNNER_IMAGE" "$JTP_PERF_RUNNER_IMAGE" "$JTP_POSTMAN_RUNNER_IMAGE" "$JTP_JMETER_RUNNER_IMAGE"; do
        if docker image inspect "$image" >/dev/null 2>&1; then
            docker image rm "$image" >> "$out/cleanup.log" 2>&1 || stopped=$?
        fi
    done
    rm -f -- "$config"
    if (( status == 0 )); then status=$stopped; fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [[ -n ${JTP_CI_POSTMAN_ID:-} ]]; then
    [[ $JTP_CI_POSTMAN_ID =~ ^sha256:[0-9a-f]{64}$ ]] || exit 1
    docker tag "$JTP_CI_POSTMAN_ID" "$JTP_POSTMAN_RUNNER_IMAGE"
else
    bash scripts/build-native-runners.sh --postman-only
fi
docker image inspect --format '{{.Id}}' "$JTP_POSTMAN_RUNNER_IMAGE" > "$out/postman-image.txt"
if [[ -n ${JTP_CI_JMETER_ID:-} ]]; then
    [[ $JTP_CI_JMETER_ID =~ ^sha256:[0-9a-f]{64}$ ]] || exit 1
    docker tag "$JTP_CI_JMETER_ID" "$JTP_JMETER_RUNNER_IMAGE"
else
    bash scripts/build-native-runners.sh --jmeter-only
fi
docker image inspect --format '{{.Id}}' "$JTP_JMETER_RUNNER_IMAGE" > "$out/jmeter-image.txt"
locust_image=locustio/locust@sha256:878af5232072a7379157ddfbb87a63a4be54c854f7bee4626aab4831fcadb88c
docker image inspect "$locust_image" >/dev/null 2>&1 || docker pull "$locust_image"
docker image inspect --format '{{.Id}}' "$locust_image" > "$out/locust-image.txt"
bash scripts/prepare-knowledge-model.sh | tee "$out/model.log"
"${compose[@]}" --profile runner build runner-image web-runner-image perf-runner-image
"${compose[@]}" build api worker dashboard sut-a sut-b tests
"${compose[@]}" up -d --wait --wait-timeout 120 postgres redis sut-a sut-b ui-sut
"${compose[@]}" run --rm --no-deps -T api alembic upgrade head |& tee "$out/migrate.log"
"${compose[@]}" run --rm --no-deps -T api alembic upgrade head |& tee "$out/migrate-repeat.log"
"${compose[@]}" up -d --wait --wait-timeout 120 api worker dashboard
"${compose[@]}" exec -T api alembic current |& tee "$out/migration-head.log"
"${compose[@]}" exec -T dashboard wget -qO- http://127.0.0.1:8080/readyz > "$out/ready.json"
"${compose[@]}" exec -T worker python -c 'import docker; assert docker.from_env().ping()'

container_user=(--user "$(id -u):$(id -g)")
"${compose[@]}" run --rm --no-deps -T "${container_user[@]}" -v "$out:/output" \
    -e RUFF_CACHE_DIR=/tmp/jtp-ruff --entrypoint pytest tests -q -c pyproject.toml -ra ../tests \
    -o cache_dir=/tmp/jtp-pytest --junitxml=/output/pytest.xml \
    |& tee "$out/pytest.log"
mkdir -- "$out/business"
"${compose[@]}" run --rm --no-deps -T "${container_user[@]}" \
    -v "$repo/benchmarks:/benchmark:ro" -v "$out/business:/output" \
    -e JTP_BENCHMARK_OUTPUT=/output -e PYTHONPATH=/app/backend:/app \
    --entrypoint python tests /benchmark/phase2_runs.py |& tee "$out/business.log"
"${compose[@]}" run --rm --no-deps -T "${container_user[@]}" \
    -v "$repo/scripts/export-contracts.py:/export-contracts.py:ro" -v "$out:/output" \
    -e PYTHONPATH=/app/backend --entrypoint python tests /export-contracts.py /output/contracts
