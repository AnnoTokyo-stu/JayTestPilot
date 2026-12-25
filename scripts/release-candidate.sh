#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 3 || ! $2 =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-rc\.[0-9]+)?$ ]]; then
    printf '%s\n' 'Usage: release-candidate.sh COMMIT VERSION NEW_OUTPUT_DIRECTORY' >&2
    exit 2
fi
ref=$1
version=$2
output=$3
commit=$(git rev-parse --verify "$ref^{commit}")
for required in LICENSE NOTICE THIRD_PARTY.md README.md Jenkinsfile scripts/deploy-linux.sh \
    scripts/offline-bundle.sh scripts/build-native-runners.sh infrastructure/compatibility/package-lock.json \
    tests/fixtures/phase5/SHA256SUMS; do
    git cat-file -e "$commit:$required"
done
mkdir -- "$output"
archive="JayTestPilot-$version-source.tar.gz"
git archive --format=tar.gz --prefix="JayTestPilot-$version/" \
    --output "$output/$archive" "$commit"
printf '%s\n' "$commit" > "$output/commit.txt"
(cd -- "$output" && sha256sum "$archive" commit.txt > SHA256SUMS)
printf 'Packaged %s at %s\n' "$commit" "$output/$archive"
