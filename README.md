# JayTestPilot

[40 秒演示视频](https://github.com/AnnoTokyo-stu/JayTestPilot/releases/download/v0.1.0-rc.1/JayTestPilot-demo.mp4) · [个人安装与部署](docs/personal.md) · [MCP 客户端矩阵](docs/mcp-clients.md) · [CI 运行记录](https://github.com/AnnoTokyo-stu/JayTestPilot/actions) · [贡献说明](CONTRIBUTING.md)

从测试需求到运行报告，JayTestPilot 将用例、审批、隔离执行和证据放在同一个项目里。个人预览版采用 Apache-2.0 许可。建议先用合成数据在本机试用。

```mermaid
flowchart LR
  A[浏览器工作台] --> C[FastAPI 与权限校验]
  B[本机 MCP 只读客户端] --> D[项目范围检查]
  D --> E[共享业务服务]
  C --> E
  E --> F[(PostgreSQL)]
  E --> G[Redis 与 Worker]
  G --> H[隔离 Runner]
  H --> I[报告与证据]
```

Linux 或启用 Docker 集成的 WSL2 中执行以下命令。首次构建需要联网，默认入口仅限本机。

```bash
git clone --branch v0.1.0-rc.1 --depth 1 https://github.com/AnnoTokyo-stu/JayTestPilot.git
cd JayTestPilot
bash scripts/deploy-linux.sh up --demo
curl -fsS http://127.0.0.1:8080/readyz
```

本次个人实测包括三条可复核路径。合成订单流程返回 SUCCEEDED，两个 MCP 客户端分别查到同一任务，未授权项目查询均返回 PROJECT_SCOPE_MISMATCH。复现方法见上方指南。完整部署需要自行生成环境文件并准备模型。DeepSeek 为可选付费服务，Android 仅覆盖模拟器试点，微信零售使用 Mock 数据。未做生产认证，执行端请留在私网。

部署与试用请先阅读 [Linux 部署](docs/linux-deployment.md) 和 [独立操作手册](docs/acceptance.md)。部署默认入口为 127.0.0.1:8080，使用独立的 .env.deploy。下文开发环境的 5173、8000 和 .env 只适用于开发流程。独立审批需要不同身份，默认本地单用户环境不能验证角色隔离。

面向测试开发工程师的 AI 辅助测试工程平台。阶段 0 技术评估已完成，基线固定在 tag `phase0-baseline`，仓库保留可运行的 UI、API、审核、Runner 和 MCP 原型。

```
需求 / OpenAPI → 需求理解 → 测试用例 → 页面理解与 Locator → Test IR → 脚本生成
      → 人工审核 → 隔离执行 → 结果验证 → 失败诊断与证据归档
```

阶段 1 按 V1.0 交付本地单用户 MVP：Web Dashboard 与 DeepSeek Harness 双入口共用 FastAPI / Testing Core，接通多环境、API 业务流、预执行、套件计划和步骤级证据。当前原型适用于本地公开页面和合成数据。

## 目录结构

```text
JayTestPilot/
├── AGENTS.md                     # AI Coding Agent 约束
├── RULE.md
├── README.md
├── .gitignore
├── .env.example
├── poc/                          # 阶段 0 原型代码（阶段 1 只读不改）
│   ├── browsers/                 # UI 操作、Page Snapshot、Locator Engine
│   ├── tests/                    # 人工基线、定位基准、生成器校验
│   ├── codegen/                  # Test IR → Pytest 脚本生成
│   ├── api_testing/              # OpenAPI 与本地合成订单测试
│   ├── integration/              # MCP、FastAPI 与审批
│   └── runner/                   # Docker Runner
├── backend/                      # 产品后端（FastAPI / 领域服务 / MCP 适配）
├── infrastructure/               # Compose、Dockerfile、数据库迁移
├── tests/                        # 产品侧单元、集成与安全测试
├── artifacts/                    # 运行证据和指标 CSV（不进 Git）
└── scripts/                      # 本地执行脚本
```

## 快速开始（阶段 0 回归基线，tag `phase0-baseline`）

执行环境为 WSL2 Ubuntu 24.04 的普通用户，已启用 Docker 集成。本机 nvm 未在任何 rc 文件中自动加载，**需要 Node.js 的步骤必须先显式加载**，并核对 node 指向 Linux 而非 Windows：

```bash
export NVM_DIR="$HOME/.nvm" && . "$NVM_DIR/nvm.sh" && command -v node pnpm
```

静态检查与用例收集。**干净检出为 20 项**，生成登录脚本后为 21 项。

```bash
cd poc
uv sync --locked --python 3.12
uv run --locked ruff check . ../scripts
uv run --locked pytest --collect-only -q
```

UI 实测需要专用的 Juice Shop 20.5.0 发布包解压目录。将 `SUT_DIR` 替换为实际路径，从仓库根目录开始。SUT 启动时会重建该目录中的测试数据库。

```bash
uv sync --project poc --locked --python 3.12
uv run --project poc playwright install chromium --only-shell
uv run --project poc python scripts/run_phase0.py SUT_DIR tests/test_baseline_journey.py -q
uv run --project poc python scripts/run_phase0.py SUT_DIR tests/test_locator_benchmark.py -q
```

从仓库根目录进入 `poc/`。订单入口会在本机回环启动合成服务、导入 OpenAPI、生成脚本并运行测试，期望收集并通过 12 项。

```bash
cd poc
uv run --locked python -m api_testing.run
```

要在 Docker 中执行生成的登录脚本，在 `poc/` 中将 `LOCATOR_RUN_DIR` 替换为 UI 定位基准实际输出的证据目录，再生成脚本。最后一条命令在已启用 Docker 的普通 WSL 用户环境运行。生成的 `poc/tests/test_generated_login.py` 不进 Git。

```bash
uv run --locked python -m codegen.generate codegen/login.json LOCATOR_RUN_DIR tests/test_generated_login.py
cd ..
bash scripts/run_docker_poc.sh
```

运行输出中的 `Evidence` 指向日志、快照和失败证据，默认在 `artifacts/runs/<run_id>/`。Harness 联调配置的模板见 [POC overlay 示例](poc/integration/harness.patch.example.yaml)：复制为 `poc/integration/harness.patch.yaml`，把 `<REPO_DIR>` 换成本机检出路径、`<VENV_DIR>` 换成实际虚拟环境目录，后端的基准证据标识也需适配本机。实际配置文件已按 Git 忽略规则排除。仓库保留运行配置及开发规范；项目总体设计、实施计划、ADR 与阶段报告维护在本地工作区的相邻 `实施方案/` 目录（V1.0 为阶段 1 范围的权威版本）。

## P1-02 产品后端（工程、环境与安全骨架）

先复制 `.env.example` 为 `.env` 并填写占位值。`.env` 已被 Git 忽略，禁止提交。

```bash
cp .env.example .env
```

启动本地栈。用户入口只发布到 `127.0.0.1`；PostgreSQL 只回环发布供本机迁移与测试使用，Redis 不发布端口，只在 Docker 内部网络可达。

```bash
cd infrastructure/compose
docker compose --env-file ../../.env up -d --build --wait postgres redis sut-a sut-b api worker
```

| 服务 | 宿主地址 | 容器内地址 |
|---|---|---|
| FastAPI | `127.0.0.1:8000` | `api:8000` |
| 合成环境 A | `127.0.0.1:8001` | `sut-a:8001` |
| 合成环境 B | `127.0.0.1:8002` | `sut-b:8001` |
| PostgreSQL | `127.0.0.1:5432` | `postgres:5432` |
| Redis | 不发布 | `redis:6379` |

数据库迁移。空库与已迁移数据库都应成功，且保持单一 head。

```bash
cd backend
uv sync --locked --python 3.12
uv run --locked alembic upgrade head
```

完整测试在 Compose 内部网络运行，因此无需把 Redis 暴露给宿主。

```bash
cd infrastructure/compose
docker compose --env-file ../../.env run --rm --build --no-deps tests
```

只在宿主跑时，投递相关用例会被排除（Redis 不对宿主发布）。

```bash
cd backend
uv run --locked ruff check . ../tests
uv run --locked pytest -q -m "not requires_worker"
```

停机：

```bash
docker compose --env-file ../../.env --profile tests down
```

MCP 首包只提供 `list_projects`、`get_project_context`、`list_project_environments`、`get_task_status` 四个只读工具，与 REST 共用同一领域服务。

```bash
cd backend && uv run --locked python -m app.mcp.server
```

## P1-03 API 规格与依赖

以本地公开或合成契约测试。Swagger 2.0、OpenAPI 3.0 和 3.1 可按 JSON/YAML 导入，解析限于同一文档内的 JSON Pointer。`source` 是项目内的稳定规格名称。同一来源的等价文档复用已有规格与操作 ID，内容更新增加修订号，旧版本及其依赖保持可查。

| 操作 | 接口 |
|---|---|
| 导入或复用规格 | `POST /api/v1/api-specs`，提交 `project_id`、`source`、`format`（`json` 或 `yaml`）和 `content`（文档文本）。新建返回 `201`，复用返回 `200`。 |
| 规格列表与内容 | `GET /api/v1/api-specs` 和 `GET /api/v1/api-specs/{spec_id}`，传 `project_id`。规格详情提供文档内组件供 Schema 引用查阅。 |
| 查询版本化操作 | `GET /api/v1/api-endpoints`，传 `project_id` 和 `api_spec_id`。 |
| 查询依赖图 | `GET /api/v1/api-dependencies/graph`，传 `project_id`。节点的 `api_spec_id` 固定操作所属修订。 |
| 提交候选 | `POST /api/v1/api-dependencies`，传 `project_id`、源和目标操作版本 ID，以及目标字段到源表达式的 `mapping`。OpenAPI 的显式响应链接也会随导入创建候选。 |
| 人工审核 | `POST /api/v1/api-dependencies/{dependency_id}/review`，查询参数 `project_id`，请求体 `decision` 为 `CONFIRMED` 或 `REJECTED`，可附 `note`。确认会检查循环，审核结果写审计记录。 |

MCP 提供 `import_openapi`、`get_api_dependency_graph` 和 `propose_api_dependency`，与 REST 共用资产。MCP 建议标记为 `AI_SUGGESTED`，依赖审核由本机操作者通过 REST 完成。

新增直接依赖为 `openapi-spec-validator` 0.9.0（Apache-2.0，用于离线契约校验）与 `PyYAML` 6.0.4（MIT，用于读取 YAML，本仓库原有锁文件已包含该版本）。

## P1-04 顺序 API 业务流与审批

先按产品启动说明执行 `alembic upgrade head`，迁移会安装本地 PostgreSQL 的 LangGraph 检查点表。

1. `POST /api/v1/api-business-flows` 创建一个版本。提交 `project_id`、`name`、`fixtures` 与有序 `steps`。每步提供 `key`、操作资产 `operation_id`、`expected_status`，可加 `inputs`、JSON Pointer `assertions` 和 `timeout_seconds`。同名更新创建新版本。
2. `POST /api/v1/preflight-runs` 提交 `project_id`、`flow_id`、`environment_id`。默认 `STATIC`，只做离线检查。设为 `CONNECTIVITY` 且显式传 `authorize_connectivity: true` 时，只访问授权环境的 `/openapi.json`，不带应用凭证也不跟随重定向。
3. `GET /api/v1/preflight-runs/{id}/script?project_id=...` 下载待审脚本。人工通过 `POST /api/v1/preflight-runs/{id}/review?project_id=...` 提交 `decision`（`APPROVE` 或 `REJECT`）和该预检的 `digest`。审核记录可跨进程恢复，预检有效期为 30 分钟。流程新增版本、环境版本或值变化后需重新预检。
`inputs` 的位置为 `path.参数名`、`query.参数名`、`header.名称`、`body.字段名` 或整个 `body`。值可来自 `literal`、`fixture`、`environment`、`secret` 或先前 `step`。步骤引用提供 `step`、`pointer` 和 `dependency_id`，并与已确认依赖的映射一致。例如将上游 `/id` 传到 `path.orderId` 时，依赖映射保存 `{"path.orderId":"$response.body#/id"}`。Secret 仅支持 `env:` 引用，脚本在未来 Runner 中解析实际值。MCP 可建草稿、运行静态预检及查询状态，人工审批走 REST。真实运行调度属于 P1-05。

锁定依赖为 LangGraph 1.2.25（MIT，用于审批暂停和恢复）、`langgraph-checkpoint-postgres` 3.2.1（MIT，用于 PostgreSQL 检查点）及 Requests 2.34.2（Apache-2.0，用于已授权探测和生成脚本）。

## P1-05 合成 API Runner

在 WSL 的仓库根目录运行。`JTP_DOCKER_SOCKET_GID` 使用实际挂载给 Worker 的 Socket 组。Worker 是本地可信组件，Docker Socket 仅挂载给 Worker，Runner 使用独立内网、只读根文件系统和非 root 用户。API 与 Runner 均不挂载 Docker Socket。Worker 通过容器标准输入临时传入合成 Secret，普通容器配置、步骤证据和 stdout 摘要不保存 Secret 值。

```bash
export JTP_DOCKER_SOCKET_GID=$(stat -Lc %g /var/run/docker.sock)
docker compose --env-file .env -f infrastructure/compose/compose.yaml --profile runner build runner-image
docker compose --env-file .env -f infrastructure/compose/compose.yaml up -d --wait postgres redis
docker compose --env-file .env -f infrastructure/compose/compose.yaml run --rm --no-deps tests alembic upgrade head
docker compose --env-file .env -f infrastructure/compose/compose.yaml up -d --build --wait api worker sut-a sut-b
```

1. 在 `http://sut-a:8001` 或 `http://sut-b:8001` 建立合成环境，需要订单写入时显式开启 `allow_dynamic_actions`。Secret 引用使用 `env:JAYTESTPILOT_ORDER_TOKEN`，Worker 按目标环境选择合成 Token。重新生成并批准预检，以取得带步骤证据的新脚本版本。
2. `POST /api/v1/test-runs` 传 `project_id`、`preflight_id`、审批 `digest` 和 `Idempotency-Key` 请求头，可选 `timeout_seconds`。同一批准只创建一个任务。通过 `GET /api/v1/tasks/{task_id}` 轮询取得 `run_ids`。
3. `GET /api/v1/test-runs/{run_id}?project_id=...` 查看状态、执行尝试、步骤断言及证据引用。`GET /api/v1/test-runs/{run_id}/evidence/{evidence_id}?project_id=...` 可读受控 JSON 摘要。MCP 通过 `get_test_result` 查询同源结果。
4. `POST /api/v1/tasks/{task_id}/cancel?project_id=...` 申请取消。`POST /api/v1/tasks/{task_id}/retry?project_id=...` 仅适用于已确认清理、未尝试启动的基础设施失败。最多两次尝试，启动后副作用未明时先对账。

Docker SDK for Python 7.1.0（Apache-2.0）用于可信 Worker 的本地容器控制。当前 Runner 只支持上述两个合成内网地址。

## P1-06 PRD 与 Web Runner

完成 P1-05 的 Compose 启动和数据库迁移后，从仓库根目录构建浏览器镜像并启动隔离 Web 站点。Web Runner 仅访问 Compose 内网中的 `http://ui-sut:3000`。启用正式用例需在该项目环境显式开启 `allow_dynamic_actions`，因为用例会注册一次性合成用户并操作购物车。

```bash
docker compose --env-file .env -f infrastructure/compose/compose.yaml --profile runner build web-runner-image
docker compose --env-file .env -f infrastructure/compose/compose.yaml up -d --build --wait api worker ui-sut
```

1. `POST /api/v1/documents` 提交 `project_id`、项目内稳定来源名 `source`、`format` 和 `content`。Markdown/TXT 传文本，文本型 PDF/DOCX 传 Base64。按行号、页码或段号定位原文，同一来源下新内容创建新版本。文档上限 512 KiB，PDF 上限 40 页。原件可从 `GET /api/v1/documents/{id}/original?project_id=…` 下载。
2. 合成样本使用 `需求：`、`规则：`、`测试点：`、`场景：[CART] 场景名`、`步骤：`、`预期：`、`数据：`。购物车结构化数据为 `{"query":"apple","product":"Apple Juice (1000ml)","quantity":1}`，错误密码场景 `[LOGIN_REJECTED]` 使用 `{"error":"Invalid email or password."}`。自由文本存原文并生成待确认草稿。通过 `PATCH /api/v1/test-case-versions/{id}?project_id=…` 创建新版本，再通过 `POST /api/v1/test-case-versions/{id}/review?project_id=…` 提交 `APPROVED` 或 `REJECTED`。批准含待确认项的完整用例时需填写 `confirmation`。
3. `POST /api/v1/page-snapshots` 传项目和环境 ID，可附 `candidates` 检查页面 Locator。轮询 `GET /api/v1/page-snapshots/{id}?project_id=…` 查看控件和候选的匹配数。唯一、可见且匹配对应控件的候选可用于生成脚本。
4. `POST /api/v1/web-scripts` 传 `project_id`、`case_version_id` 和 `page_snapshot_id`。从 `/api/v1/web-scripts/{id}/script?project_id=…` 下载脚本，再向同一资源的 `/review` 提交 `decision: APPROVE` 和当前 `digest`。审核有效期为 30 分钟，脚本再生成、用例修订或环境变化后需要重新审核。
5. `POST /api/v1/web-scripts/{id}/runs?project_id=…` 传批准的 `digest` 及 `Idempotency-Key` 请求头。任务和执行结果沿用 P1-05 查询接口。运行结果包含来源文档、需求、用例版本、Snapshot、脚本摘要和步骤证据。失败截图与受控 Trace 通过 `GET /api/v1/test-runs/{run_id}/attachments/{id}?project_id=…` 下载。Trace 保留操作与时间线，省略凭据、DOM、网络正文和参数。MCP 可通过 `get_prd_trace`、`get_page_snapshot`、`get_test_result` 查同源结果。

新增直接依赖是 `pypdf` 6.21.4（BSD-3-Clause，用于提取 PDF 文本），浏览器镜像使用 Playwright 1.65.3（Apache-2.0，Chromium 随镜像版本锁定）。DOCX 读取本地 OOXML 正文。

## P1-07 串行套件、计划与统一报告

可选的 [P6-10 分阶段执行](docs/plan-stages.md) 支持只读集合并行、有限循环和按结果执行补偿。审批按原始位置提供，每轮沿用冻结输入。

使用 P1-05/P1-06 的本地合成环境和 Runner，先迁移数据库至 `0006_p1_07_test_plans`，再重建 API 和 Worker。

1. `POST /api/v1/test-suites` 提交 `project_id`、`name` 和有序 `items`。每项包含 `kind`（`API`、`WEB` 或 `POSTMAN`）、`version_id`（业务流版本、已审 Web 用例版本或已批准复用的集合编号）、`environment_id`，可选 `timeout_seconds`。同名创建会增加修订号。
2. `POST /api/v1/test-plans` 提交 `project_id`、`name` 和有序 `suite_ids`（套件版本 ID）。`failure_policy` 默认为 `STOP`，`CONTINUE` 用于允许独立项继续的计划。每项最多两次尝试，可将 `max_attempts` 设为 1。清理失败会停止剩余项。
3. `POST /api/v1/plan-runs` 传 `Idempotency-Key` 请求头，提交 `project_id`、`source_kind`（`PLAN`、`SUITE` 或 `SINGLE`）和 `bindings`。计划或套件传 `source_id`，单项传 `item`。按展开后的执行顺序，为每项提供已人工批准的 `{artifact_id, digest}`。API 使用预检，Web 使用脚本。API 和 Web 工件提交后即占用，包括后来被跳过的项。再次执行时需重新准备这两类审批。[冻结集合](docs/native-imports.md#计划复用)需要单独批准计划复用。任务启动前会重新校验授权。
4. `GET /api/v1/plan-runs/{task_id}?project_id=…` 查看冻结版本、状态及每次尝试的步骤和证据引用。汇总的步骤和证据计数包含全部尝试。通过相同路径的 `/cancel` 取消整个计划。已启动且副作用不明的失败需要对账。仅已确认未启动并完成清理的基础设施失败可自动重试。

MCP 的 `create_test_suite`、`create_test_plan`、`start_plan_run`、`get_plan_run` 与 REST 使用同一数据源。`start_plan_run` 接受 REST 提交字段及 `idempotency_key`，返回 `task_id`、`project_id`、`created`。执行工件须由本地操作者按摘要批准，Harness 使用已有批准提交。取消仍由本地操作者执行。

## P1-09 公共 Fixture、用例版本比较与需求覆盖

数据库迁移至 `0007_p1_09_shared_fixtures` 后重建 API 和 Worker。

- `POST /api/v1/shared-fixtures` 提交 `project_id`、`name`、`values`，同项目同名创建新修订。公共 Fixture 用于非敏感结构化数据，鉴权仍使用环境 Secret 引用。通过 `GET /api/v1/shared-fixtures/{version_id}?project_id=…` 查看具体版本。人审向同一资源的 `/review` 提交 `APPROVE` 或 `REJECT` 和该版本的 `digest`。
- 在 API 业务流中使用命名输入 `{"source":"fixture","name":"quantity"}`。创建预检时可传 `fixture_bindings: {"quantity":{"version_id":"<fixture_version_id>","key":"count"}}`，将该输入显式绑定到已审核公共版本的 `values.count`。显式绑定覆盖同名内联值。预检、单次运行和计划报告保留绑定版本与摘要。创建新版本后，原预检与报告保留旧绑定。
- `GET /api/v1/test-case-versions/{version_id}/diff?project_id=…&compare_to=…` 比较同一用例的两个版本，返回字段路径与增删改。
- `GET /api/v1/requirement-coverage?project_id=…` 默认查询项目中各来源的最新 PRD，传 `document_id` 可查询指定文档版本。用例覆盖按已审核需求中至少关联一条当前已审核用例的比例计算。脚本就绪和执行通过分别统计，执行按当前已审核用例的最近终态尝试判断。待确认需求可经 `POST /api/v1/requirements/{id}/review?project_id=…` 明示确认。

MCP 提供 `list_shared_fixtures`、`get_case_version_diff`、`get_requirement_coverage`，可在现有 `run_preflight` 工具中提交公共 Fixture 绑定。人工审核仍通过 REST。

## P1-08 双入口本地交付

以下命令在干净检出、WSL 或 Linux 的仓库根目录运行。准备 Docker Linux 容器引擎、Python 3.12 和 `uv`、Node.js 24 和 `pnpm`。依赖由仓库锁文件固定。首次启动需要拉取基础镜像和安装依赖。

1. 复制 `.env.example` 为 `.env`。为 `POSTGRES_PASSWORD`、`SUT_A_ORDER_TOKEN`、`SUT_B_ORDER_TOKEN` 分别生成新的本地值。仅使用合成测试数据。
2. 构建 API 和 Web Runner 镜像，启动 Compose，迁移至单一 head。

   ```bash
   docker compose --env-file .env -f infrastructure/compose/compose.yaml --profile runner build runner-image web-runner-image
   docker compose --env-file .env -f infrastructure/compose/compose.yaml up -d --build --wait
   docker compose --env-file .env -f infrastructure/compose/compose.yaml exec -T api alembic upgrade head
   docker compose --env-file .env -f infrastructure/compose/compose.yaml exec -T api alembic current
   curl -fsS http://127.0.0.1:8000/readyz
   ```

   Worker 启动后，运行 `docker compose --env-file .env -f infrastructure/compose/compose.yaml exec -T worker stat -c '%g' /var/run/docker.sock`。将 `.env` 中 `JTP_DOCKER_SOCKET_GID` 设为该值，再用 `up -d --no-deps --force-recreate --wait worker` 重建 Worker。执行 `exec -T worker python -c 'import docker; print(docker.from_env().ping())'` 验证连接返回 `True`。Docker Desktop 更新或重启后若出现 `RUNNER_UNAVAILABLE`，复查该组号。

3. 构建并启动 Dashboard。在 WSL 先运行 `export NVM_DIR="$HOME/.nvm" && . "$NVM_DIR/nvm.sh"` 加载本机 Node 环境。

   ```bash
   cd frontend
   pnpm install --frozen-lockfile
   pnpm build
   pnpm dev
   ```

   在浏览器打开 `http://127.0.0.1:5173`。在 `/mnt/g` 下若 Vite 继续显示旧代码，退出当前 Vite 进程后重启。

4. 从仓库根目录初始化和演示本地合成业务。以下用例在新项目内准备测试审批和试运行数据，执行订单 API、购物车及登录拒绝三项，断言报告与证据，并演示审批拒绝、幂等重放等边界。

   ```bash
   docker compose --env-file .env -f infrastructure/compose/compose.yaml run --rm --build --no-deps -T \
     --entrypoint pytest tests -q -c pyproject.toml \
     ../tests/integration/test_plan_runs.py::test_mixed_plan_serial_order_replay_scope_and_frozen_report \
     ../tests/integration/test_plan_runs.py::test_mcp_plan_launch_shares_rest_approval_and_idempotency
   ```

5. 联调真实 Harness 时，将 [阶段 1 overlay](infrastructure/compose/harness.patch.example.yaml) 复制到 Git 忽略的 `artifacts/runtime/`，把 `<REPO_DIR>` 替换成 Harness 进程可读取的绝对路径。使用独立合成工作区，按已配置的模型账号启动锁定版本。

   ```bash
   npx @deepseek-ai/dsh@0.2.2-rc.5 --profile web \
     --patch /absolute/path/to/harness.patch.yaml --host 127.0.0.1 --port 3093
   ```

   在 Dashboard 发起新计划后，把项目 ID 和 `planrun_…` 交给 Harness `get_plan_run`。反向演示使用新一批批准工件，Harness 通过 `start_plan_run` 提交，Dashboard 在计划执行查询中打开同一 `planrun_…`。核对来源修订、版本、终态和证据摘要。测试模型只接收合成 ID、已批准摘要和脱敏结果。

6. 停止 Vite 和 Harness 终端，从仓库根目录运行 `docker compose --env-file .env -f infrastructure/compose/compose.yaml stop`。数据库卷保留，之后可用步骤 2 重新启动。

## 阶段 2 基准评测

使用阶段一合成环境执行固定业务题库、真实模型诊断和两项模型异常验证。复跑入口及判分见 [阶段二基准评测](benchmarks/README.md)。

## 阶段 2 项目知识库

在仓库根目录的 PowerShell 中运行以下命令。模型准备脚本下载固定提交的公开模型，并校验文件哈希。PostgreSQL 延续现有 17 版数据卷，迁移新增知识库表和向量扩展。

```powershell
.\scripts\prepare_knowledge_model.ps1
docker compose --env-file .env -f infrastructure/compose/compose.yaml up -d --build --wait
docker compose --env-file .env -f infrastructure/compose/compose.yaml exec -T api alembic upgrade head
```

打开 Dashboard 中的项目知识库，添加现有文档、OpenAPI 修订、数据库结构 JSON、历史缺陷 JSON 或 PNG 截图。截图在本地提取中英文文字，可附带像素坐标标注。检索命中后可打开表字段、缺陷编号或截图区域核对。核对摘录后选择发布范围。明确确认可公开的当前发布版进入 Harness 的只读工具 `get_project_knowledge`。索引失败时可重试，已发布版继续提供检索。历史引用可按旧版本打开。

本地语义检索使用 FastEmbed 0.9.1（Apache-2.0）、BAAI/bge-small-zh-v1.5（MIT）和 pgvector 0.8.7（PostgreSQL License）。运行期从只读模型目录加载向量模型，资料和查询在本机计算。

## 阶段 2 Skills 管理

在 Dashboard 的 Skills 管理页可从订单交易一致性、Web 失败诊断、测试设计、Locator 分析或通用 API 测试模板创建草稿。运行样本验证后，人工核对结果并发布。每次修改创建新修订，旧修订和它的使用记录可按版本打开。

Harness 的只读工具 `get_project_skill` 按 `project_id` 和规则 `key` 返回当前已发布、已获准公开的修订和检查项。引用知识库时，公开发布要求引用资料同样处于已发布且可公开状态。

在规则详情中填写对应的业务流、Web 运行、用例版本、Locator 检查或 API 预检编号，可检查并保存使用记录。检查记录固定规则版本与目标 ID。Web 失败诊断核对真实失败步骤、原因码和证据 SHA-256，并要求分别填写事实与待验证原因。

## 阶段 2 Web 定位维护

[阶段 6 定位检查与修复](docs/web-locator-review.md)包含截图点选、快照差异、候选确认和回退步骤。

在 Dashboard 的「脚本审核」中打开现有脚本，进入「定位检查与修复」。可检查登录提交按钮、邮箱和密码输入框、找回密码链接及商品卡片的加购按钮。可以定义范围及目标 CSS 锚点，改版前运行一次检查并设为健康基线。改版后查看新旧控件、匹配数量和截图，从通过身份校验的候选里生成待审脚本。试运行仅使用已批准的脚本版本及原用例的业务断言。若 Runner 发现控件特征再度变化，运行会停在定位校验并提供截图和 Trace。

在仓库根目录的 PowerShell 中可复跑两个合成改版样本。沿用已就绪的 Web Runner 镜像和 `.env`，验收使用独立的数据库和 Runner 网络。

```powershell
$compose = @('compose', '-p', 'jtp-locator-acceptance', '--env-file', '.env',
  '-f', 'infrastructure/compose/compose.yaml', '-f', 'infrastructure/compose/locator-acceptance.yaml')
$repo = (Get-Location).Path
$fixture = New-Item -ItemType Directory -Force 'artifacts/runtime/locator-fixture'
$output = New-Item -ItemType Directory -Force 'artifacts/runs/locator-replay'
Set-Content -LiteralPath (Join-Path $fixture.FullName 'mode.txt') -Value original -Encoding ascii
docker @compose up -d --build --wait
docker @compose exec -T api alembic upgrade head
docker @compose run --rm --no-deps -T -v "${repo}/benchmarks:/benchmark:ro" -v "$($output.FullName):/output" `
  -e PYTHONPATH=/app/backend:/app --entrypoint python tests `
  /benchmark/locator_maintenance.py seed --api http://api:8000 --output /output
docker @compose run --rm --no-deps -T -v "${repo}/benchmarks:/benchmark:ro" -v "$($output.FullName):/output" `
  -v "$($fixture.FullName):/fixture" --entrypoint python tests `
  /benchmark/locator_maintenance.py verify --api http://api:8000 --output /output --mode /fixture/mode.txt
docker @compose stop
```

`results.json` 包含两种改版、同范围多匹配、旧定位命中错误控件，以及审批后页面再次变化的结果。截图和 Trace 与结果保存在同一目录。每次重跑从重新创建合成用例开始。

## 阶段 2 质量趋势与报告

在 Dashboard 选择项目，打开「质量趋势」，按日期和执行类型筛选。执行趋势按任务最终状态计数，失败分布可打开具体运行和证据。重复结果按同一脚本版本及环境版本比较。每张图显示一个指标，选择柱形查看对应时段或评测明细。

覆盖区展示当前结果，也可手动保存快照。快照记录采集时已评审需求的批准用例、有效批准脚本及最近一次执行是否通过。历史图只使用已保存快照。Agent 区按导入时间展示同判分规则和环境下共有样本的变化。模型用量与费用按调用发生时间汇总，币种及费用来源可选择。

确认本地 API 和 Worker 已启动，迁移到 `0011_p2_quality_trends`。在 PowerShell 中可复跑定向测试。

```powershell
$compose = @('compose', '--env-file', '.env', '-f', 'infrastructure/compose/compose.yaml')
docker.exe @compose exec -T api alembic upgrade head
docker.exe @compose run --rm --no-deps -T --entrypoint pytest tests `
  -q -c pyproject.toml ../tests/integration/test_quality_trends.py
```

从阶段二第五步取得历史、原提示词和结构化提示词三份评测导入文件后，可建立一个新的独立验收项目。以下示例的验收脚本先真实运行通过与失败的 Web 用例，再加入可手工对账的测试记录，最后导入三轮评测。

```powershell
$repo = (Get-Location).Path
$prior = Get-Item -LiteralPath 'artifacts/runs/phase2-agent-evaluation'
$out = New-Item -ItemType Directory -Force 'artifacts/runs/quality-replay'
docker.exe @compose run --rm --no-deps -T -v "$repo/benchmarks:/benchmark:ro" `
  -v "$($prior.FullName):/prior:ro" -v "$($out.FullName):/output" `
  -e PYTHONPATH=/app/backend:/app --entrypoint python tests /benchmark/quality_trends.py `
  /output/seed.json /prior/historical.json /prior/original-diagnosis.json /prior/evaluation.json
```

在 Dashboard 选择 `seed.json` 中的项目名称和日期范围，查看通过率、失败分布、覆盖快照和 Agent 三轮对比。

在有 Playwright Python 和 Chromium 的环境里可运行图表检查。Chromium 由 Playwright 管理时可省略 `--chromium`。

```powershell
python benchmarks/quality_trends_ui.py artifacts/runs/quality-replay --chromium 路径到Chromium
```

检查覆盖 320 至 1440 像素的七种宽度，记录图表和柱形重叠、标签越界及页面横向溢出，并保存截图。

## Linux 本地部署与备份恢复

部署编译后的 Dashboard、API、Worker、PostgreSQL 和 Redis。首次启动会准备锁定的本地知识库模型并迁移数据库。完整步骤见 [Linux 部署与恢复](docs/linux-deployment.md)。

## 基础权限与模型配置

本机部署默认沿用单用户模式。可为 REST、Dashboard 和 Harness MCP 启用项目角色，并通过 AI 能力中心保存模型配置和验证连接。见 [基础权限与模型配置](docs/access-and-model-config.md)。

## 接入与持续集成

REST 与 MCP 契约、扩展约定、GitHub Actions 和 Jenkins 配置见 [接入手册](docs/integrations.md)。

## 许可证

项目源码采用 [Apache License 2.0](LICENSE)。第三方组件见 [许可和归属说明](THIRD_PARTY.md)。候选包生成及审核见 [发布流程](docs/release.md)。
