#!/usr/bin/env bash
set -euo pipefail

die() { printf '%s\n' "$*" >&2; exit 1; }

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
project=${JTP_PROJECT_NAME:-jaytestpilot-local}
env_file=${JTP_ENV_FILE:-.env.deploy}
export COMPOSE_PROJECT_NAME="$project"
compose=(docker compose --project-name "$project" --env-file "$env_file"
    -f infrastructure/compose/compose.yaml -f infrastructure/compose/deploy.yaml)

if [[ -n ${JTP_DEPLOY_COMPOSE_OVERRIDE:-} ]]; then
    compose+=(-f "$JTP_DEPLOY_COMPOSE_OVERRIDE")
fi

initialize_env() {
    if [[ -e "$env_file" ]]; then
        return
    fi
    local key
    (
        umask 077
        set -o noclobber
        for key in POSTGRES_PASSWORD SUT_A_ORDER_TOKEN SUT_B_ORDER_TOKEN; do
            printf '%s=%s\n' "$key" "$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"
        done > "$env_file"
    )
}

deploy() {
    local -a demo=()
    if [[ ${1:-} == --demo ]]; then
        demo=(sut-a sut-b ui-sut)
        shift
    fi
    [[ $# == 0 ]] || die 'Usage: deploy-linux.sh up [--demo]'
    initialize_env
    if [[ -z ${JTP_DOCKER_SOCKET_GID:-} ]]; then
        JTP_DOCKER_SOCKET_GID=$(stat -c '%g' /var/run/docker.sock)
    fi
    export JTP_DOCKER_SOCKET_GID
    "${compose[@]}" config --quiet
    local -a offline_up=() offline_run=()
    if [[ -n ${JTP_OFFLINE_BUNDLE:-} ]]; then
        bash scripts/offline-bundle.sh import "$JTP_OFFLINE_BUNDLE"
        offline_up=(--pull never --no-build)
        offline_run=(--pull never)
    else
        bash scripts/prepare-knowledge-model.sh
        "${compose[@]}" --profile runner build runner-image web-runner-image
        if [[ ${JTP_PERF_ENABLED:-false} == true ]]; then
            "${compose[@]}" --profile runner build perf-runner-image
        fi
        if [[ ${JTP_NATIVE_RUNNERS:-false} == true ]]; then
            bash scripts/build-native-runners.sh
        fi
        "${compose[@]}" build api worker dashboard "${demo[@]}"
    fi
    "${compose[@]}" up -d --wait "${offline_up[@]}" postgres redis "${demo[@]}"
    "${compose[@]}" run --rm --no-deps -T "${offline_run[@]}" api alembic upgrade head
    "${compose[@]}" up -d --wait "${offline_up[@]}" api worker dashboard
    "${compose[@]}" exec -T worker python -c 'import docker; assert docker.from_env().ping()'
    "${compose[@]}" ps
}

backup() {
    [[ $# == 1 ]] || die 'Usage: deploy-linux.sh backup NEW_DIRECTORY'
    local destination=${1%/}
    local temporary
    [[ -n "$destination" && ! -e "$destination" && ! -L "$destination" ]] ||
        die 'Backup destination must be a new directory'
    [[ -f "$env_file" ]] || die "Missing environment file: $env_file"
    umask 077
    temporary=$(mktemp -d -- "$destination.tmp.XXXXXXXX")
    trap 'rm -f -- "$temporary/database.dump" "$temporary/database.sha256" "$temporary/backup-created-at.txt"; rmdir -- "$temporary"' EXIT
    "${compose[@]}" exec -T postgres pg_dump -U JayTestPilot -d JayTestPilot --format=custom \
        > "$temporary/database.dump"
    (cd -- "$temporary" && sha256sum database.dump > database.sha256)
    date -u +%Y-%m-%dT%H:%M:%SZ > "$temporary/backup-created-at.txt"
    mv -T --no-clobber -- "$temporary" "$destination"
    [[ ! -e "$temporary" ]] || die 'Backup destination appeared during backup'
    trap - EXIT
    printf 'Saved %s\n' "$destination"
}

restore() {
    [[ $# == 1 && -n ${JTP_PROJECT_NAME:-} && "$project" != jaytestpilot-local &&
        "$project" != jaytestpilot ]] ||
        die 'Set JTP_PROJECT_NAME to a separate project and pass its backup directory'
    local archive="$1/database.dump" expected actual running relations
    [[ -f "$archive" && -f "$1/database.sha256" ]] || die 'Backup files are missing'
    read -r expected _ < "$1/database.sha256"
    actual=$(sha256sum < "$archive")
    [[ "$expected" =~ ^[a-f0-9]{64}$ && "$expected" == "${actual%% *}" ]] ||
        die 'Backup checksum mismatch'
    initialize_env
    running=$("${compose[@]}" ps --all --services | tr -d '\r')
    [[ -z "$running" || "$running" == postgres ]] ||
        die 'Restore project must contain no containers except PostgreSQL'
    local -a offline_up=()
    if [[ -n ${JTP_OFFLINE_BUNDLE:-} ]]; then
        bash scripts/offline-bundle.sh import "$JTP_OFFLINE_BUNDLE"
        offline_up=(--pull never --no-build)
    fi
    "${compose[@]}" up -d --wait --no-recreate "${offline_up[@]}" postgres
    relations=$("${compose[@]}" exec -T postgres psql -X -v ON_ERROR_STOP=1 \
        -U JayTestPilot -d JayTestPilot -Atc \
        "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public';" |
        tr -d '\r')
    [[ "$relations" == 0 ]] || die 'Restore database must be empty'
    "${compose[@]}" exec -T postgres pg_restore -U JayTestPilot -d JayTestPilot \
        --no-owner --no-privileges --single-transaction < "$archive"
    printf 'Restored %s into %s\n' "$archive" "$project"
}

case "${1:-}" in
    up) shift; deploy "$@" ;;
    backup) shift; backup "$@" ;;
    restore) shift; restore "$@" ;;
    status) "${compose[@]}" ps ;;
    stop) "${compose[@]}" stop ;;
    *) die 'Usage: deploy-linux.sh {up [--demo]|backup NEW_DIRECTORY|restore BACKUP_DIRECTORY|status|stop}' ;;
esac
