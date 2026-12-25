# 个人安装与部署

## 从发行包开始

在 GitHub Releases 下载 JayTestPilot-source.zip、SHA256SUMS 和演示视频。Linux 或 Windows WSL2 使用 Bash、unzip、curl、GNU coreutils 及 Docker Compose 2.24.4 以上版本。Windows 在 Docker Desktop 开启 WSL 集成，源码放在 Linux 用户目录。先确认 docker info、docker compose version 及 /var/run/docker.sock 可用。仅在可信本机运行带 Docker 权限的 Worker。

```bash
sha256sum --ignore-missing -c SHA256SUMS
unzip JayTestPilot-source.zip -d jtp-preview
cd jtp-preview
bash scripts/deploy-linux.sh up --demo
bash scripts/deploy-linux.sh status
curl -fsS http://127.0.0.1:8080/readyz
```

启动脚本生成 .env.deploy，下载并校验知识模型，构建 Runner 和应用镜像，迁移空库并检查服务。首次安装需能访问依赖、镜像及 Hugging Face。端口被占用时先导出 JTP_DASHBOARD_PORT=18080 并相应调整访问地址。模型下载或摘要检查失败时停止安装，检查网络与缓存，勿跳过摘要。默认 local 为本机单用户，勿开放公网或将 Docker 套接字提供给远端客户端。

## 跟着演示操作

1. 打开回环地址的工作台。新库无演示历史，创建项目后记录项目 ID。使用[接入手册](integrations.md)及[订单样例步骤](acceptance.md)准备合成环境和 API 流程。依次预检、审批、执行。需要角色隔离时先配置独立身份。
2. 从最近任务进入运行详情，核对状态、步骤、任务 ID 和报告。打开帮助中心搜索“排查断言失败”。演示使用已有的合成订单成功记录，下载包不带数据库。
3. 按 [MCP 指南](mcp-clients.md) 配置 viewer。对比两款工具查询到的项目、任务和越权错误。默认部署未启用付费模型，使用 DeepSeek 时单独配置和核对账单。

## 仅验证源码

在 Windows PowerShell 安装 Python 3.12、uv、Node.js 24、pnpm 后，从解压目录执行。轻量检查跳过本地向量模型，不代表完整服务上线。

```powershell
uv sync --project backend --locked --python 3.12 --no-install-package fastembed --no-install-package onnxruntime --no-install-package tokenizers
Set-Location backend
.\.venv\Scripts\python.exe -m pytest ../tests/unit -q
Set-Location ../frontend
pnpm install --frozen-lockfile
pnpm build
Set-Location ..
```

## 备份、回退和卸载

升级前执行 `bash scripts/deploy-linux.sh backup ../jtp-db-before`，另行备份附件、密钥配置和模型目录。数据库转储不包含这些文件。按[恢复说明](linux-deployment.md)向独立空库恢复并核对数据。回退时使用旧版源码、相应环境和升级前备份，不对已迁移的库直接降级。

执行 `bash scripts/deploy-linux.sh stop` 停止本实例，撤销测试令牌并移除 MCP 配置。若要卸载容器，确认项目名后执行 `docker compose -p jaytestpilot-local --env-file .env.deploy -f infrastructure/compose/compose.yaml -f infrastructure/compose/deploy.yaml down`。保留卷供恢复，清除数据前请单独核对备份。
