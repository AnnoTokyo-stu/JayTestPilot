param(
    [Parameter(Mandatory)][string]$Project,
    [Parameter(Mandatory)][string]$Cli
)
$ErrorActionPreference = 'Stop'
$Project = (Resolve-Path -LiteralPath $Project).Path
$config = Get-Content -LiteralPath (Join-Path $Project 'project.config.json') -Raw | ConvertFrom-Json
$package = Get-Content -LiteralPath (Join-Path $Project 'package.json') -Raw | ConvertFrom-Json
if ($package.name -ne '@tencent/tdesign-miniprogram-starter-retail') { throw 'Unexpected project' }
if ($config.appid -notmatch '^wx[0-9a-f]{16}$') { throw 'Select your test AppID in DevTools first' }
if (Get-NetTCPConnection -LocalPort 19420 -State Listen -ErrorAction SilentlyContinue) {
    throw 'Port 19420 is already in use'
}
$ErrorActionPreference = 'Continue'
$outputLines = & $Cli auto --project $Project --auto-port 19420 2>&1
$outputLines | ForEach-Object {
    if ("$_" -match 'IDE server|code:|message:|auto success|auto$') {
        "$_" -replace 'wx[0-9a-fA-F]{16}', '[masked]'
    }
}
if ($LASTEXITCODE -ne 0 -or "$outputLines" -match '\[error\]') { throw 'DevTools auto failed' }
$deadline = (Get-Date).AddSeconds(60)
do {
    $listener = Get-NetTCPConnection -LocalPort 19420 -State Listen -ErrorAction SilentlyContinue
    if ($listener) { Write-Output 'Automation listener ready'; return }
    Start-Sleep -Milliseconds 500
} while ((Get-Date) -lt $deadline)
throw 'Automation listener timeout'
