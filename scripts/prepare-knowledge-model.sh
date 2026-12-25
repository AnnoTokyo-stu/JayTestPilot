#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
model_dir="$repo/artifacts/runtime/knowledge-model"
host=${JTP_KNOWLEDGE_MODEL_HOST:-https://huggingface.co}
host=${host%/}
if [[ ! $host =~ ^https://[A-Za-z0-9.-]+(:[0-9]+)?$ ]]; then
    printf 'JTP_KNOWLEDGE_MODEL_HOST must be an HTTPS origin\n' >&2
    exit 2
fi
origin="$host/Qdrant/bge-small-zh-v1.5/resolve/46fbe35fd4374a00fee7de77dfddaeb6dd6a2c59"
mkdir -p -- "$model_dir"
# The non-root API container must be able to traverse this read-only mount.
chmod a+rx -- "$model_dir"
while read -r digest name; do
    file="$model_dir/$name"
    check() { printf '%s  %s\n' "$digest" "$1" | sha256sum --check --status; }
    if ! check "$file" 2>/dev/null; then
        partial=$(mktemp "$model_dir/$name.XXXXXX")
        trap 'rm -f -- "$partial"' EXIT
        curl --fail --location --proto '=https' --proto-redir '=https' \
            --silent --show-error --retry 2 --connect-timeout 12 --max-time 180 \
            --output "$partial" "$origin/$name?download=true"
        check "$partial" || { printf 'Checksum failed for %s\n' "$name" >&2; exit 1; }
        chmod 644 "$partial"
        mv -f -- "$partial" "$file"
        trap - EXIT
    fi
    printf 'Verified %s\n' "$name"
done <<'CHECKSUMS'
9088751d39abbf86ec3d19ffca92ad62ad19075f7e59712e6c71217fa125d1d3 config.json
48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26 tokenizer.json
e6f3b96db926a37d4039995fbf5ad17de158dfb8f6343d607e4dbaad18d75f5a tokenizer_config.json
b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3 special_tokens_map.json
45bbac6b341c319adc98a532532882e91a9cefc0329aa57bac9ae761c27b291c vocab.txt
1294ea4b6331115a353d81f96b85e8c8d7fdcc284453d5b2fab5b016230aad38 model_optimized.onnx
CHECKSUMS
