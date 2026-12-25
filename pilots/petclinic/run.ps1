param([switch]$Fault, [string]$Image = 'jtp-ci-run-fbhngkgw-web-runner:ci')
$ErrorActionPreference = 'Stop'
$id = 'run_' + [guid]::NewGuid().ToString('N').Substring(0,24)
$out = (New-Item -ItemType Directory "$PSScriptRoot/../../artifacts/p701/$id").FullName
$script = [IO.File]::ReadAllText("$PSScriptRoot/test_petclinic.py")
$hash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($script))).ToLowerInvariant()
$job = @{run_id=$id;script=$script;sha256=$hash;order_token=''} | ConvertTo-Json -Compress
Write-Output "$id fault=$($Fault.IsPresent)"
$job | Set-Content "$out/job.json"
docker image inspect --format '{{.Id}}' $Image | Set-Content "$out/image.txt"
docker compose -f "$PSScriptRoot/compose.yaml" ps -q | Set-Content "$out/services.txt"
$job | docker run --rm -i --network jtp-p701_default --read-only --tmpfs /tmp:rw,size=384m --cap-drop ALL --security-opt no-new-privileges --pids-limit 256 --memory 1g -v "${out}:/evidence" -e "P7_FAULT=$([int]$Fault.IsPresent)" $Image 2>&1 | Tee-Object "$out/pytest.log"
$code = $LASTEXITCODE
@{fault=$Fault.IsPresent;code=$code;run=$id;sha256=$hash} | ConvertTo-Json | Set-Content "$out/result.json"
exit $code
