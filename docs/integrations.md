# REST、MCP 与 CI 接入

## REST

标准部署的单入口是 `http://127.0.0.1:8080`。`GET /readyz` 返回依赖就绪状态，`GET /openapi.json` 为运行版本的完整契约。CI 导出的 `contracts/openapi.json` 可导入 API 客户端。领域路由使用 `/api/v1`，运行及证据查询需要正确的 `project_id`。令牌模式使用 `Authorization: Bearer <令牌>`，按 [项目角色](access-and-model-config.md) 分配凭据。

| 工作流 | 入口 |
|---|---|
| 项目与环境 | `GET /api/v1/projects`，`GET /api/v1/projects/{project_id}/environments` |
| API 资产 | `POST /api/v1/api-specs`，`POST /api/v1/api-business-flows`，`POST /api/v1/preflight-runs` |
| 审核 | `POST /api/v1/preflight-runs/{preflight_id}/review`，`POST /api/v1/web-scripts/{script_id}/review` |
| 运行与状态 | `POST /api/v1/plan-runs`，`GET /api/v1/tasks/{task_id}`，`GET /api/v1/plan-runs/{run_id}` |
| 报告及文件 | `GET /api/v1/test-runs/{run_id}`；其下的 `/evidence/{evidence_id}`、`/attachments/{attachment_id}` 和 Trace 附件的 `/timeline`。 |

正式提交使用 `Idempotency-Key`。同一次提交的传输重试需沿用原键及请求体。接受任务后继续查询终态，以运行断言与证据判分。`401` 表示凭据未通过，`403` 包含项目归属与角色拒绝，`409` 包含审批、版本与幂等冲突。失败响应带机器可读错误码和请求编号。

## Harness MCP

MCP 使用 stdio，与 REST 共用项目、任务及证据。以 [示例配置](../infrastructure/compose/harness.patch.example.yaml) 为起点，将工作目录配置为实际检出目录，并使用部署时的 Compose 项目名和环境文件。令牌模式下在 Harness 启动环境设置专用的 `JayTestPilot_MCP_TOKEN`。首次连接后用 `list_projects` 验证可见项目。完整输入模型和只读标记见 CI 输出的 `contracts/mcp-tools.json`。

`get_test_result` 和 `get_plan_run` 返回测试平台留存的结果。`start_plan_run` 提交已人工批准的工件。人工审核经 Dashboard 或 REST 完成。

## CI 与 Jenkins

在 Linux 构建节点准备 Docker Compose、Bash、Python 3.12、uv 0.13.13、Node 24.24.0 和 pnpm 11.25.0。运行 `bash scripts/ci-check.sh` 执行锁定安装、静态检查、阶段零用例收集和前端编译。运行 `bash scripts/ci-acceptance.sh` 在唯一的临时项目中创建合成站点，执行两次迁移、产品全量回归和 12 次固定业务运行。用例包含指定购物车断言失败及其截图和 Trace。

CI 执行账号需要访问 Docker Engine。Jenkins 将受信任的仓库流水线作业分配给标有 `linux-docker` 的节点并从 SCM 读取 `Jenkinsfile`。GitHub Actions 按 `.github/workflows/ci.yml` 执行同一脚本。两个工作流均保留测试和业务证据。脚本退出时清理本次生成的容器、网络和临时卷。默认输出位于 `artifacts/ci/run-*`，包括 JUnit、迁移记录、业务证据与两份接口契约。CI 使用公开的固定模型资源和本地合成数据。

## 外部 CI 构建回传

在获准的 HTTPS 部署配置服务端变量 `JayTestPilot_CI_SOURCES`。它是 JSON 对象，键为上报来源名。每项包含 `project_id`、`platform`（`github` 或 `jenkins`）、`pipeline`、小写 `host` 和独立高熵令牌的 `sha256`。GitHub 流水线标识为仓库全名加工作流名称，例如 `example/project/ci`。Jenkins 使用作业全名。来源只接受作用域内的项目和平台，返回项目内的构建记录。

可信的 GitHub 默认分支作业通过变量 `JTP_CI_URL`、`JTP_CI_SOURCE`、`JTP_CI_PROJECT` 和 Secret `JTP_CI_TOKEN` 启用回传。可信的 Jenkins 主线作业使用同名变量和 Secret Text 凭据 ID `JTP_CI_CREDENTIALS_ID`。凭据只配置在受维护者控制的作业。仪表板在「CI 接入」显示构建摘要，原始证据由构建平台归档。未收到终态时显示「待回传」。

企业模式下每个来源绑定不同的 CI 服务账号和项目操作权限，见 [企业试点](enterprise-pilot.md)。Jenkins 将本次验收、JUnit 收集、归档和回传限定到 `artifacts/ci/build-<构建号>/`。手动复跑时显式指定同一构建的 `--evidence` 目录，优先级高于 `JTP_CI_EVIDENCE_DIR`。无 JUnit 时不附工件链接。

连接故障或 HTTP 408、502、503、504 时，回传脚本以原始请求体最多重发两次，间隔 0.25 秒和 0.5 秒。证书校验失败、拒绝授权和终态冲突直接报错。先查平台构建号、尝试号与 Dashboard 的记录，再决定是否补发。迟到的待处理事件不能覆盖终态。回传耗尽仍失败时检查 CI 日志，流水线本身的结果不能证明回传成功。

收到 PASSED 终态且附带的 JUnit 中 failures 或 errors 非零时，服务端拒绝写入并返回 400。没有 JUnit 的构建状态不能用作测试全通过的证明。

## 扩展约定

缺陷分流预览从失败运行进入。执行者创建候选，审核人确认、排除或选择一个已确认的重复项。相似建议只查询当前项目最近 1000 条可匹配候选。确认项可下载缺陷 JSON 草稿。若需要关联外部工单，在 `JayTestPilot_DEFECT_ISSUE_HOSTS` 配置空白分隔的 HTTPS 主机名。工单链接在浏览器打开，原运行与附件继续使用项目权限。

性能预览通过 `JTP_PERF_ENABLED=true bash scripts/deploy-linux.sh up --demo` 启用。仅支持登记到当前项目的合成 SUT A 或 B，使用固定 GET 路径及独立网络中的 k6 镜像。批准后从页面执行或取消，结果摘要可下载。通过和阈值失败的合成场景随共用 CI 验收脚本运行。企业专用 Worker 的使用方式见 [P4-07 性能测试](performance-testing.md)。

MCP 扩展以代码提交接入。业务实现放入领域服务，适配层为输入提供类型校验和项目上下文。在 `app/mcp/tools.py` 注册处理函数，在 `app/mcp/server.py` 注册输入 Schema 与说明。工具若有写入副作用，须保留服务端授权、审批、幂等和审计。只读工具必须在只读清单中登记。接口变更同步更新导出契约与集成用例。

Runner 扩展沿用版本化工件、环境快照、步骤结果、任务状态和附件约定。使用合成目标验证允许路径、跨项目拒绝、失败时的证据和 Runner 清理。执行依旧使用受控镜像及目标网络。新增外部 SDK、镜像或资源时记录版本、来源和许可。


## 安装 JayTestPilot 私有 Harness 包

插件通过 Harness 内置 MCP 客户端接入，无需复制 Skill 文件。若只需查询，请先按[只读桥接指南](mcp-clients.md)配置 viewer，并将 JTP_MCP_ADAPTER 指向调用 scripts/mcp_viewer.py 的本机可执行脚本。未设置适配器时，默认容器入口按服务端身份授权，本机 local 模式有管理权限。

从仓库根目录使用 Node.js 24、pnpm 和锁定的 DeepSeek Harness 0.2.2-rc.5 操作。选择独立的 DSH_HOME，避免影响已有配置。插件包复用 Harness 内置的 MCP 客户端和已部署 API 容器的 stdio 服务。

```bash
export DSH_HOME="$(mktemp -d)"
export JTP_API_CONTAINER="$(docker compose --project-name "${JTP_PROJECT_NAME:-jaytestpilot-local}" --env-file "${JTP_ENV_FILE:-.env.deploy}" -f infrastructure/compose/compose.yaml -f infrastructure/compose/deploy.yaml ps -q api)"
npx --yes @deepseek-ai/dsh@0.2.2-rc.5 --profile sdk --dump-default-config >/dev/null
mkdir -p artifacts/harness
npm pack ./integrations/harness --pack-destination artifacts/harness
npx --yes @deepseek-ai/dsh@0.2.2-rc.5 plugin --profile sdk add "file:$PWD/artifacts/harness/dsh-jaytestpilot-0.1.0.tgz"
npx --yes @deepseek-ai/dsh@0.2.2-rc.5 plugin --profile sdk list
npx --yes @deepseek-ai/dsh@0.2.2-rc.5 --profile sdk --dump-config
```

按实际部署调整 Compose 项目、环境文件和配置路径。在同一环境启动 sdk 配置，确认已加载 dsh-jaytestpilot 和 jaytestpilot-mcp。运行者需要 Bash 和当前 Docker 守护进程的访问权。令牌模式下使用专用的 JayTestPilot_MCP_TOKEN 环境变量，令牌由 docker exec 透传。用 list_projects 确认可见项目，再用 get_project_context 复核项目范围。只读授权的跨项目查询应返回 PROJECT_SCOPE_MISMATCH。保留 DSH_HOME 路径供后续重新加载。

## 独立运行与恢复

仅默认适配器需要 Docker。可在启动 Harness 前设置 JTP_MCP_ADAPTER 指向可信的 stdio 可执行文件绝对路径，带空格的路径作为整体传入。该变量不接受附加参数。替代程序自行连接同一部署并遵守相同授权。取消设置可切回默认连接。插件启动失败时允许 Harness 继续启动，工具不可用时请转到工作台。工作台直接访问核心 REST，关闭 Harness 不影响已提交的任务。

在 /ai/agent 选择项目，用“查找 关键词”搜索资产名称、编号或历史环境快照。每类最多显示最近 10 条。查询只输入非敏感标识。对话采用本地指令，未接入在线模型。选择“恢复预检”读取服务端状态。“暂停”仅收起当前审批与提交操作，不会中止已提交任务。刷新后选择“继续预检”，或在新会话用原预检 ID、任务 ID 查找。核对环境、摘要与脚本后单独审批和提交。过期时请重新预检。

重新连接后，用 get_preflight_status 核对预检摘要和审批，用 get_task_status 核对项目、任务及运行编号，再用 get_test_result 核对报告和证据元数据。执行中断时先查状态，避免另建任务。
