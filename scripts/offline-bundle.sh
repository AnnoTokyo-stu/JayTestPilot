#!/usr/bin/env bash
set -euo pipefail

die() { printf '%s\n' "$*" >&2; exit 1; }
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
project=${JTP_PROJECT_NAME:-jaytestpilot-local}
model=artifacts/runtime/knowledge-model
files=(config.json tokenizer.json tokenizer_config.json special_tokens_map.json vocab.txt model_optimized.onnx)
services=(postgres redis api worker dashboard sut-a sut-b ui-sut runner-image web-runner-image)
if [[ ${JTP_PERF_ENABLED:-false} == true ]]; then services+=(perf-runner-image); fi
native=(jaytestpilot-postman:p623-389c22a28d jaytestpilot-jmeter:p6)
image_lock() {
    local image id
    for image in "$@"; do
        id=$(docker image inspect --format '{{.Id}}' "$image") || return 1
        printf '%s  %s\n' "$id" "$image"
    done
}
[[ $# == 2 ]] || die 'Usage: offline-bundle.sh {pack NEW_DIRECTORY|import BUNDLE}'

case "$1" in
    pack)
        compose=(docker compose --project-name "$project" --env-file "${JTP_ENV_FILE:-.env.deploy}"
            -f infrastructure/compose/compose.yaml -f infrastructure/compose/deploy.yaml --profile runner)
        bash scripts/prepare-knowledge-model.sh
        image_list=$("${compose[@]}" config --images "${services[@]}" | sort -u)
        mapfile -t images <<< "$image_list"
        if [[ ${JTP_NATIVE_RUNNERS:-false} == true ]]; then images+=("${native[@]}"); fi
        lock=$(image_lock "${images[@]}")
        mkdir -- "$2"
        bundle=$(cd -- "$2" && pwd)
        mkdir -- "$bundle/model"
        for file in "${files[@]}"; do install -m 0644 -- "$model/$file" "$bundle/model/$file"; done
        printf '%s\n' "$project" > "$bundle/project.txt"
        printf '%s\n' "${images[@]}" > "$bundle/images.txt"
        printf '%s\n' "$lock" > "$bundle/images.lock"
        docker image save "${images[@]}" | gzip -n > "$bundle/images.tar.gz"
        (cd -- "$bundle" && sha256sum project.txt images.txt images.lock images.tar.gz model/* > SHA256SUMS)
        ;;
    import)
        bundle=$(cd -- "$2" && pwd)
        [[ $(< "$bundle/project.txt") == "$project" ]] || die 'Use the project/image namespace recorded in the bundle'
        (cd -- "$bundle" && sha256sum --strict -c SHA256SUMS)
        mapfile -t images < "$bundle/images.txt"
        for image in "${JTP_API_RUNNER_IMAGE:-jaytestpilot-api-runner:p1-05}" "${JTP_WEB_RUNNER_IMAGE:-jaytestpilot-web-runner:p1-06}"; do
            grep -Fxq -- "$image" "$bundle/images.txt" || die "Missing runner image: $image"
        done
        if [[ ${JTP_NATIVE_RUNNERS:-false} == true ]]; then
            [[ -s "$bundle/images.lock" ]] || die 'Native imports require a bundle with an image lock'
            for image in "${native[@]}"; do
                grep -Fxq -- "$image" "$bundle/images.txt" || die "Missing native image: $image"
            done
        fi
        if [[ ${JTP_PERF_ENABLED:-false} == true ]]; then
            grep -Fxq -- "${JTP_PERF_RUNNER_IMAGE:-jaytestpilot-perf-runner:p3}" "$bundle/images.txt" ||
                die 'Missing performance image'
        fi
        docker image load -i "$bundle/images.tar.gz"
        if [[ -f "$bundle/images.lock" ]]; then
            image_lock "${images[@]}" | cmp - "$bundle/images.lock" || die 'Loaded image ID mismatch'
        fi
        mkdir -p -- "$model"
        chmod a+rx -- "$model"
        for file in "${files[@]}"; do
            if [[ -e "$model/$file" ]]; then
                cmp -s -- "$bundle/model/$file" "$model/$file" || die "Model cache differs at $file"
            else
                install -m 0644 -- "$bundle/model/$file" "$model/$file"
            fi
        done
        ;;
    *) die 'Unknown offline bundle command' ;;
esac
