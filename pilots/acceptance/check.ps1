param([ValidateSet('clean01','clean02')][string]$Batch,[switch]$Negative)
$ErrorActionPreference='Stop'
$images=@('jtp-p710-dashboard','jtp-p703-api','jtp-p703-tests','jaytestpilot-jmeter:p6','jaytestpilot-postman:p623-389c22a28d','jaytestpilot-web-runner:p1-06','jaytestpilot-api-runner:p1-05')
if ($Negative) {$images+="jtp-p710-missing-$Batch"}
foreach($item in $images){
    $id=docker image inspect --format '{{.Id}}' $item 2>$null
    if($LASTEXITCODE){throw "缺少 Docker 镜像 $item，请先构建或导入，尚未启动服务"}
    Write-Output "$item $id"
}
