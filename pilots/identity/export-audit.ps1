Set-Location "$PSScriptRoot/../.."; $lab="$env:LOCALAPPDATA/jtp-p702"; function Invoke-LabCompose {docker compose -p jtp-p702 --env-file "$lab/lab.env" -f infrastructure/compose/compose.yaml -f infrastructure/compose/deploy.yaml -f pilots/identity/local.yaml @args}; 
$ErrorActionPreference='Stop'
foreach($folder in Get-ChildItem artifacts/p702/p702-* -Directory){
$events=Get-Content "$folder/events.jsonl" |ConvertFrom-Json
$ids=$events.request_id|ForEach-Object{if($_ -notmatch '^[a-z0-9-]+$'){throw 'Invalid request ID'}; "'$_'"}
$sql="select created_at,request_id,actor,action,case when action='account.status' then details->>'enabled' end as enabled from audit_logs where request_id in ("+($ids -join ',')+") order by created_at"
$rows=Invoke-LabCompose exec -T postgres psql -U JayTestPilot -d JayTestPilot --csv -c $sql
if($LASTEXITCODE){throw 'audit query failed'}
$rows|Set-Content "$folder/audit.csv"
$folder.Name
$rows|ConvertFrom-Csv|Group-Object action|Select-Object Name,Count
$rows|Select-String 'account.status|old-revoked'|ForEach-Object Line
}
