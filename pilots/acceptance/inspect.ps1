param([ValidateSet('clean01','clean02')][string]$Batch)
$ErrorActionPreference='Stop'
$env:JayTestPilot_MCP_TOKEN=[IO.File]::ReadAllText((Join-Path $env:LOCALAPPDATA "jtp-p710/$Batch/viewer.token")).Trim()
docker exec -i -e JayTestPilot_MCP_TOKEN "jtp-p710-$Batch-api-1" python -m app.mcp.server
exit $LASTEXITCODE
