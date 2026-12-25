param([switch]$Live,[switch]$Build)
$ErrorActionPreference='Stop'
Set-Location "$PSScriptRoot/../.."
$lab="$env:LOCALAPPDATA/jtp-p703"
function Invoke-Light {
    docker compose -p jtp-p703 --env-file "$lab/lab.env" -f infrastructure/compose/compose.yaml -f infrastructure/compose/deploy.yaml -f pilots/deepseek/light.yaml @args
    if($LASTEXITCODE){throw 'P7-03 compose step failed'}
}
if(!(Test-Path $lab)){
    New-Item -ItemType Directory $lab|Out-Null
    $b=[guid]::NewGuid().ToString('N')+[guid]::NewGuid().ToString('N')
    $b|Set-Content "$lab/bootstrap"
    $hash=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($b))).ToLowerInvariant()
    @("POSTGRES_PASSWORD=$([guid]::NewGuid().ToString('N'))","SUT_A_ORDER_TOKEN=$([guid]::NewGuid().ToString('N'))","SUT_B_ORDER_TOKEN=$([guid]::NewGuid().ToString('N'))","JTP_DASHBOARD_PORT=18084","JayTestPilot_ACCESS_MODE=enterprise","JayTestPilot_ENTERPRISE_BOOTSTRAP_SHA256=$hash")|Set-Content "$lab/lab.env"
}
if($Build){Invoke-Light build api dashboard}
Invoke-Light up -d --wait postgres redis
Invoke-Light run --rm --no-deps -T api alembic upgrade head
Invoke-Light up -d --wait api dashboard
python pilots/deepseek/lab.py
if($LASTEXITCODE){throw 'Project initialization failed'}
if(!$Live){Invoke-Light up -d --wait api dashboard; return}
$key=[Environment]::GetEnvironmentVariable('JTP_MODEL_P7','User')
if(!$key){$key=$env:JTP_MODEL_P7}
if(!$key -and (Test-Path "$env:LOCALAPPDATA/jtp-p702/deepseek.key")){
    $key=(Get-Content "$env:LOCALAPPDATA/jtp-p702/deepseek.key" -Raw).Trim()
}
if(!$key){throw 'JTP_MODEL_P7 missing'}
try {
    $env:JayTestPilot_MODEL_SECRETS=(@{JTP_MODEL_P7=$key}|ConvertTo-Json -Compress)
    Invoke-Light up -d --wait api dashboard
    python pilots/deepseek/agent.py
    if($LASTEXITCODE){throw 'Live run incomplete. Check records before any retry.'}
} finally {
    Remove-Item Env:JayTestPilot_MODEL_SECRETS -ErrorAction SilentlyContinue
    Invoke-Light up -d --wait api dashboard
}
