# P7-05 本机灾难恢复演练

从 JayTestPilot-P7 仓库根目录用 Windows PowerShell 7、Python 3.12 和 Docker Desktop Linux 容器执行。脚本专用端口为源 18086、目标 18085，只绑定回环。管理员身份来自每个环境各自生成的 token。独立使用用户目录 %LOCALAPPDATA%/jtp-p705/批次号，严禁共享 .env 和 .token。备份包含合成项目完整数据，只留在本地。运行中的 Worker 能通过 Docker 套接字发起任务，仅用于本人控制的测试环境。

## 前提

- 需要 requests，Docker Compose 能解析 !reset。确保使用当前阶段的轻量 jtp-p703-api、jtp-p703-dashboard 与 jtp-p703-tests 镜像。分别通过 P7-03 light.yaml 构建 api、dashboard、tests。测试镜像需与 tests/integration 同步。还使用默认的项目 API/Web Runner、pgvector、Redis、Juice Shop 镜像。源环境会构建合成订单镜像。当前 Docker Desktop 套接字组号为 0。
- 空闲端口 18085、18086。先查看 docker ps。复跑时可先在当前批次完成 verify，再用下方命令暂停该批次恢复项目。保留卷及已有证据。默认子网使用 10.247.75 和 10.247.76 两段下的 /28。复跑可设置 $env:DR_NET_BASE 为另一对空闲连续网段的第三段，例如 77。
- 现有批次可直接运行 python pilots/recovery/drill.py drtql3qf verify，逐项重查备份、数据库及工作台。需要恢复环境运行，且未对演练数据另作写入。

## 新批次

以下每一步应在上一步返回 0 后执行。init 和 drill 都要求新目标，拒绝覆盖旧备份。probe 先核验源端授权、附件下载与表清单。drill 会停止本批次源端，恢复到新库。

```powershell
$batch = Get-Date -Format yyyyMMddHHmmss
foreach ($step in 'init','seed','probe','drill','verify') {
    python pilots/recovery/drill.py $batch $step
    if ($LASTEXITCODE) { throw "Failed at $step" }
}
python -m pytest pilots/recovery -q
```

脚本以单调时钟计时。执行 pg_dump 前暂停 Worker 并确认任务已结束，演练期间勿并发写入。备份包括数据库自定义归档、两份独立附件副本、表摘要、证据索引、镜像 ID 和脱敏配置。原始密钥单独保存在用户目录。未备份未完成消息、容器临时文件、样例站点运行状态或镜像文件本身。

## 暂停及回退

只对指定批次使用以下命令。检查 ps 结果与项目名后再暂停。故障回退使用原始环境、原凭据、源库和原镜像。禁止将恢复归档写回源库。

```powershell
$batch = 'drtql3qf'
function Invoke-DrStack([string]$Side) {
    if ($Side -notin @('source','restore')) { throw 'invalid side' }
    docker compose -p "jtp-p705-$batch-$Side" --env-file "$env:LOCALAPPDATA/jtp-p705/$batch/$Side.env" -f infrastructure/compose/compose.yaml -f infrastructure/compose/deploy.yaml -f pilots/recovery/compose.yaml @args
}
Invoke-DrStack restore ps
# 暂停恢复环境
Invoke-DrStack restore stop
# 如需回到演练源端
Invoke-DrStack source start
```

回退后核查 18086/readyz、源令牌登录及备份后标记，避免两个工作台同时对外提供写入。若恢复失败，保留原卷、归档和失败记录，优先恢复源端服务。
