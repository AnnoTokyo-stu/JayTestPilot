#!/usr/bin/env bash
set -euo pipefail
mkdir -p evidence
chmod 777 evidence
mount=$PWD
if [[ -n "${WSL_DISTRO_NAME:-}" && ! -S /var/run/docker.sock ]]; then
    docker() { docker.exe "$@"; }
    mount=$(wslpath -m "$PWD")
fi
image=${P7_IMAGE:-jtp-ci-run-fbhngkgw-web-runner:ci}
fault=$(cat pilots/petclinic/fault)
[[ "$fault" =~ ^[01]$ ]]
echo "commit=${GITHUB_SHA:-${P7_COMMIT:?}} fault=$fault" | tee evidence/version.txt
sha256sum pilots/petclinic/test_petclinic.py >> evidence/version.txt
docker image inspect --format '{{.Id}}' "$image" >> evidence/version.txt
opts=(--rm --network jtp-p701_default --read-only --tmpfs /tmp:rw,size=384m --cap-drop ALL --security-opt no-new-privileges --pids-limit 256 --memory 1g --entrypoint python)
docker run "${opts[@]}" "$image" -c '
import time, urllib.request
for url in ("http://web:18083/owners/find","http://rest:9966/petclinic/api/owners"):
    for i in range(60):
        try:
            with urllib.request.urlopen(url,timeout=3) as r:
                if r.status == 200: break
        except OSError: pass
        time.sleep(1)
    else: raise SystemExit("not ready: "+url)
    print(url,200)'
docker run "${opts[@]}" -v "$mount/evidence:/evidence" -v "$mount/pilots/petclinic:/cases:ro"   -e P7_FAULT="$fault" "$image" -m pytest /cases/test_petclinic.py -v -p no:cacheprovider   --junitxml=/evidence/junit.xml 2>&1 | tee evidence/pytest.log
