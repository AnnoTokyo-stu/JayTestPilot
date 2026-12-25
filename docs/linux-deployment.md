# Linux 部署与恢复

使用 Linux Docker Engine、支持 `!reset` 的 Docker Compose（2.24.4 或更新）、Bash、curl 和 GNU coreutils。Docker 用户须能访问本机 `/var/run/docker.sock`。构建和首次准备模型需要访问镜像、依赖及模型仓库。Dashboard 使用 [Docker 官方公开 ECR 镜像](https://gallery.ecr.aws/docker/) 中带摘要的 Node.js 和 NGINX。

## 启动和确认

从仓库根目录启动。脚本首次生成本地数据库密码和合成环境凭据，验证模型 SHA-256，构建镜像，在 API 启动前迁移数据库，然后等待 API 和 Dashboard 就绪并检查 Worker 的 Runner 连接。

```bash
bash scripts/deploy-linux.sh up
curl -fsS http://127.0.0.1:8080/readyz
bash scripts/deploy-linux.sh status
```

Dashboard 和 API 共用 `http://127.0.0.1:8080`，API 前缀为 `/api/v1`，REST 契约见 `/openapi.json`。PostgreSQL、Redis、API 容器和合成站点均走 Docker 网络。当前版本按本地单用户使用，远程同事可使用受控 SSH 端口转发。Worker 通过 Docker 套接字启动测试容器，部署主机应只授予可信操作者 Docker 权限。

| 配置 | 默认值和用途 |
|---|---|
| `JTP_PROJECT_NAME` | `jaytestpilot-local`。Compose 项目名决定容器、网络和数据库卷。 |
| `JTP_ENV_FILE` | `.env.deploy`。首次初始化时按私有权限创建。可指定仓库内其他 `.env.*` 文件或私有绝对路径。 |
| `JTP_DASHBOARD_PORT` | `8080`。多个项目并存时为各项目指定不同端口。 |
| `JTP_DOCKER_SOCKET_GID` | 从本地 Docker 套接字取得。仅在部署主机需要覆盖时设置。 |
| `JTP_KNOWLEDGE_MODEL_HOST` | `https://huggingface.co`。原站不可达时可指定可信的 HTTPS 镜像源地址。模型仓库、修订和每个文件的 SHA-256 仍由脚本固定。 |
| `POSTGRES_PASSWORD`、`SUT_A_ORDER_TOKEN`、`SUT_B_ORDER_TOKEN` | 环境文件中的必填值。数据库卷已初始化时沿用该卷的数据库密码。合成 Token 供本地演练使用。 |

启用合成订单和 Chromium 站点时运行 `bash scripts/deploy-linux.sh up --demo`，再按 [基准操作说明](../benchmarks/README.md) 运行固定业务题。停止时执行 `bash scripts/deploy-linux.sh stop`，数据库卷可用于下次启动。

指定镜像时，将 `JTP_KNOWLEDGE_MODEL_HOST` 导出到执行部署或 CI 验收的环境。也可先运行 `bash scripts/prepare-knowledge-model.sh` 验证模型下载链路。全部文件通过摘要校验后，后续启动复用本地模型。

## 备份与恢复演练

建议在停止提交测试并等现有运行结束后做备份。备份目录应放在权限受控的存储上，包含 PostgreSQL 自定义格式归档和 SHA-256。归档包括平台记录及存入数据库的运行证据。环境变量中的密钥、Redis 队列、外部系统的数据及宿主机运行日志须按各自来源保管。

```bash
mkdir -p artifacts/backups
bash scripts/deploy-linux.sh backup artifacts/backups/jtp-20261211

export JTP_PROJECT_NAME=jaytestpilot-restore
export JTP_ENV_FILE=.env.deploy.restore
export JTP_DASHBOARD_PORT=8081
bash scripts/deploy-linux.sh restore artifacts/backups/jtp-20261211
bash scripts/deploy-linux.sh up --demo
curl -fsS http://127.0.0.1:8081/readyz
```

恢复需要独立项目和空数据库。脚本校验归档摘要，以单事务恢复。演练先使用生成的独立演练凭据，再按环境配置重新提供所需 Secret Reference。恢复后通过 Dashboard 核对同一项目、历史运行、断言结果和证据摘要。生产切换前先在独立目标完成这些核对。

恢复或升级前保留旧版本提交和备份。若演练失败，用目标项目名及相同环境文件停掉目标，保留其卷用于排查。更新版本涉及数据库迁移时，先安排维护窗口，备份并停止当前部署，然后用同一项目与环境配置运行新版本。


## 阶段 5 离线交付

使用相同的 Linux x86-64 平台。构建机需要[原生执行器依赖](native-imports.md)。在干净的候选源码目录执行以下命令。首次联网部署会构建两个原生执行器、k6 和演示服务。只在构建机上使用构建所需的环境文件。

```bash
export JTP_PROJECT_NAME=jtp-p5-rc
export JTP_NATIVE_RUNNERS=true JTP_PERF_ENABLED=true
bash scripts/deploy-linux.sh up --demo
bash scripts/offline-bundle.sh pack ../p5-offline
(cd ../p5-offline && sha256sum --strict -c SHA256SUMS)
```

将已校验的源码包和离线目录复制到隔离主机。独立核对交付方提供的清单摘要。离线包包括 13 个镜像（含两个原生执行器与 k6）、每个镜像的 ID 和 6 个模型文件。使用全新目录和空卷。导入会加载同名标签，避免与现有部署共用 Docker 主机。若构建时自定义了 JTP_API_RUNNER_IMAGE、JTP_WEB_RUNNER_IMAGE 或 JTP_PERF_RUNNER_IMAGE，目标机也要导出相同值。脚本开关需通过 shell 导出。

```bash
export JTP_OFFLINE_BUNDLE="$(cd ../p5-offline && pwd)"
export JTP_PROJECT_NAME="$(cat "$JTP_OFFLINE_BUNDLE/project.txt")"
export JTP_NATIVE_RUNNERS=true JTP_PERF_ENABLED=true
bash scripts/deploy-linux.sh up --demo
bash scripts/deploy-linux.sh status
curl -fsS http://127.0.0.1:8080/readyz
```

JTP_NATIVE_RUNNERS 默认关闭，仅控制联网构建和离线打包、导入检查。沿用手动构建流程时，在打包和离线启动前开启。JTP_PERF_ENABLED 控制性能测试。JTP_OFFLINE_BUNDLE 启用校验、导入和禁拉取模式。离线包本身不会更改宿主机的网络策略。可用 JTP_DEPLOY_COMPOSE_OVERRIDE 指定受信任的额外 Compose 文件，按环境覆盖网段和模型挂载。将平台网络 internal 设置为 `internal: true` 后，可在 Dashboard 容器内执行 `wget -qO- http://127.0.0.1:8080/readyz` 核验就绪。所有部署、备份和恢复命令沿用同一套目标配置。

### 故障定位与升级回退

- 清单、镜像 ID 或模型不一致时停止部署，核查提交、项目名及 Runner 标签，换用完整且来源可信的交付包。旧包缺原生镜像时用对应版本重新打包。
- `status` 检查容器健康状态。在同一项目的 API 容器执行 `alembic current`，阶段 5 应为 `0027_p5_native_inputs`。检查 Worker 与 Docker 套接字连接、合成服务健康状态及 Runner 内部网络。对任务失败，按运行编号核对审批摘要、附件与清理标记。核实日志脱敏后再归档。
- 升级前排空任务、备份并核对 database.sha256，留存旧提交、离线包、环境与密钥引用。在独立空环境执行 `restore` 再执行 `up --demo`，核验迁移头、组织与角色、审批、历史运行和附件，复跑两类样本。重复迁移后数据仍须一致。核验通过再切换入口。
- 迁移或核验失败时，暂停写入，停止失败目标，保留其日志和卷。优先切回未改动的原环境。如果原库已升级，在另一台隔离主机解开旧源码，使用旧包记录的项目名和对应环境，校验升级前备份，在空库恢复并启动旧版本。复核原迁移头、权限、记录、附件和就绪状态，再恢复流量。禁止将旧二进制直接接入已升级库。备份之后的新增数据需另行对账。
