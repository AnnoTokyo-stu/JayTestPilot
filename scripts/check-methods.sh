#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
lock=${1:?supply images.lock}
mkdir -p artifacts/methods
out=$(mktemp -d artifacts/methods/run-XXXXXXXX)
echo "$out"
trap 'echo "$?" > "$out/exit.txt"' EXIT
(cd tests/fixtures/phase5 && sha256sum -c SHA256SUMS) > "$out/inputs.log"
sha256sum scripts/check-methods.sh scripts/method.cjs infrastructure/compatibility/runner.cjs "$lock" >> "$out/inputs.log"
root=${JTP_MOUNT_ROOT:-$PWD}
rc=0
for kind in postman jmeter; do
  entry=$(awk -v name="jaytestpilot-$kind:" 'index($2,name)==1 {sub(/\r$/, "", $2); print $1,$2}' "$lock")
  [[ $(wc -w <<< "$entry") == 2 ]]
  read -r id tag <<< "$entry"
  [[ $(docker image inspect --format '{{.Id}}' "$tag") == "$id" ]]
  echo "$entry" >> "$out/inputs.log"
  for pair in 'HEAD direct' 'GET forwarded' 'HEAD forwarded'; do
    read -r method route <<< "$pair"
    code=0
    docker run --pull never --network none --rm --read-only --cap-drop=ALL --security-opt=no-new-privileges \
      --tmpfs /tmp:rw,noexec,nosuid,nodev,size=32m,mode=1777 --memory 512m --pids-limit 96 \
      -v "$root/tests/fixtures/phase5:/samples:ro" --entrypoint node -i "$id" - "$kind" "$method" "$route" \
      < scripts/method.cjs >> "$out/observations.jsonl" 2>> "$out/stderr.log" || code=$?
    echo "$kind $method $route $code" | tee -a "$out/status.txt"
    if [[ "$code" -ne 0 ]]; then rc=1; fi
  done
done
test "$(wc -l < "$out/observations.jsonl")" -eq 6
cat "$out/observations.jsonl"
exit "$rc"