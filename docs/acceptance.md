# P6-25 独立用户操作手册

**验收未执行。** 本手册供未参与开发的测试工程师使用。它和同目录的 [操作与复测记录](acceptance.csv) 需一同纳入签发材料。只有正式候选、E10 人员和环境已登记，才可开始正式验收。开发者或脚本代跑、预填结果、旧样本报告均不计入。

## 1　开始前

- 验收负责人发放候选、独立摘要、授权范围、停机时段及本表。指定使用者 U 和另一位审核人 R，分配个人身份。使用者只读本手册与包内文件，不接收作者指导。使用空白 Linux x86-64 主机、新浏览器配置、独立 Harness 配置和获准的合成数据，禁用预置业务数据和私人账号。管理员只负责授权与凭据交接。
- 每项填一行，操作前登记时区、构建和角色，操作后附脱敏截图、命令退出码和原始证据索引。无法继续时填“受阻”，记首个卡点、原文、编号、耗时和介入情况。记录违规外发、越权或错误目标后立即停止。不把凭据、Cookie、环境文件或完整会话日志写入记录。开发者介入后保留旧记录，修正后由独立人员在新环境重新执行，另起批次。
- 本手册按联网安装编写，需获准访问依赖、模型仓库和 Harness。准备 Docker Engine、Compose ≥ 2.24.4、可访问的 /var/run/docker.sock、Bash、GNU coreutils、tar、curl、unzip、Python 3、Node.js 24、npm、npx 和 pnpm。Docker 权限只授予可信操作者。隔离主机离线演练按 docs/linux-deployment.md 的离线交付章节执行，另需同架构镜像和模型包。仅有源码无法断网首装。
- 先运行 sha256sum，再与独立发放的候选摘要核对。正式验收使用新签发的文件及摘要。解压到空目录，在包含 scripts、docs、infrastructure 的根目录执行后续命令。所有命令使用同一 Bash 会话。

## 2　安装和创建项目

采用 docs/linux-deployment.md 的单入口部署。README 的 5173、8000、.env 属于早期开发部署，本流程默认使用 8080、.env.deploy。宿主 8080 需空闲。

~~~bash
export JTP_PROJECT_NAME=jtp-e10
export JTP_ENV_FILE=.env.deploy JTP_DASHBOARD_PORT=8080
export JTP_NATIVE_RUNNERS=true JTP_PERF_ENABLED=true
docker version
docker compose version
node -v
npm -v
pnpm -v
(cd tests/fixtures/phase5 && sha256sum --strict -c SHA256SUMS)
bash scripts/deploy-linux.sh up --demo
bash scripts/deploy-linux.sh status
curl -fsS http://127.0.0.1:8080/readyz
dc=(docker compose --project-name "$JTP_PROJECT_NAME" --env-file "$JTP_ENV_FILE" -f infrastructure/compose/compose.yaml -f infrastructure/compose/deploy.yaml)
"${dc[@]}" exec -T api alembic current
"${dc[@]}" exec -T worker python -c 'import docker; print(docker.from_env().ping())'
~~~

逐条确认退出 0。应看到 ready=true、postgres 和 redis 正常、Worker 返回 True、迁移头与候选清单一致（本样本为 0027_p5_native_inputs）。打开 http://127.0.0.1:8080/help ，核对帮助版本、搜索 CSV、断言，打开三张帮助原图，试用帮助页的跳转按钮。若失败，先保留报错，再检查本机端口、Docker 套接字权限、网络和模型摘要。不要跳过校验。

在 /projects 建立本批次唯一项目，记录项目 ID。仅限获准的内置合成环境。分别创建以下环境，切换操作前在顶部核实所选项目和环境。

| 名称 | 基础地址 | 配置 |
| --- | --- | --- |
| API | http://sut-a:8001 | 允许本次合成订单写入，Secret 引用填 {"order":"env:JAYTESTPILOT_ORDER_TOKEN"} |
| Web | http://ui-sut:3000 | 允许动态操作，供合成账号和购物车使用 |
| 原生 | http://sut-a:8001 | 只读，集合和 JMX 使用环境文件里的回环映射 |

## 3　分离权限与安装插件

local 单用户只作隔离初始化。提交业务前按 docs/access-and-model-config.md 为管理员、U（operator）、R（reviewer）、插件（独立 operator）分配不同令牌。管理员在私有环境文件中设置 JayTestPilot_ACCESS_MODE=token、JayTestPilot_ACCESS_GRANTS。仅登记 SHA-256，逐个限定非管理员的 projects 为本项目 ID。保留原数据库与演示凭据，重新运行 bash scripts/deploy-linux.sh up --demo 生效。若组织要求企业身份，按 docs/enterprise-pilot.md 使用授权企业部署。U、R 用不同浏览器配置进入 /system/access，确认身份和项目权限，U 不得自行批准。身份未分离则暂停验收。

按 docs/integrations.md 的私有包步骤操作。把插件专用 JayTestPilot_MCP_TOKEN 通过批准的私密通道注入当前会话，切勿写入命令历史。首次安装在授权的空白配置进行，保留 DSH_HOME 供重连。

~~~bash
export DSH_HOME="$(mktemp -d)"
export JTP_API_CONTAINER="$("${dc[@]}" ps -q api)"
test -n "$JTP_API_CONTAINER"
npx --yes @deepseek-ai/dsh@0.2.2-rc.5 --profile sdk --dump-default-config >/dev/null
mkdir -p artifacts/harness
npm pack ./integrations/harness --pack-destination artifacts/harness
npx --yes @deepseek-ai/dsh@0.2.2-rc.5 plugin --profile sdk add "file:$PWD/artifacts/harness/dsh-jaytestpilot-0.1.0.tgz"
npx --yes @deepseek-ai/dsh@0.2.2-rc.5 plugin --profile sdk list
npx --yes @deepseek-ai/dsh@0.2.2-rc.5 --profile sdk
~~~

核实 dsh-jaytestpilot 和 jaytestpilot-mcp 加载。调用 list_projects、get_project_context，核对项目和三组环境。插件显示已安装不能证明工具可用。无工具时检查容器 ID、令牌授权及配置目录，重建 API 后须重新取容器 ID。只发送授权的合成编号及脱敏结果，不通过 MCP 审批。

## 4　完成 API 与 Web 流程

1. 选 API 环境。在另一终端重新设置第 2 节的项目变量与 dc 数组，或在启动 Harness 前执行下列命令导出合成站点规范。在 /api/specs 导入导出的 JSON，来源名填 e10-orders。复制 create_order 的操作资产 ID。

~~~bash
"${dc[@]}" exec -T api python -c 'import urllib.request; print(urllib.request.urlopen("http://sut-a:8001/openapi.json").read().decode())' > e10-orders.json
~~~

2. 打开 /api/flows，新建流程。Fixtures 填 {"sku":"fixture-sku","quantity":1}，下方数组中的占位符改为实际 ID。执行静态预检，查看待审脚本及摘要。R 从自己的会话打开预检，核对项目、环境、写入范围和断言，批准后 U 提交一次，查 /exec/tasks。验证创建订单响应 201、状态 PENDING，记录 flow、preflight、task、run 编号和摘要。

~~~json
[{"key":"created","operation_id":"替换为操作资产ID","expected_status":201,
"inputs":{"header.Authorization":{"source":"secret","name":"order","scheme":"bearer"},
"body.sku":{"source":"fixture","name":"sku"},"body.quantity":{"source":"fixture","name":"quantity"}},
"assertions":[{"pointer":"/status","equals":"PENDING"}]}]
~~~

3. 切到 Web 环境，在 /design/documents 以 e10-cart.md 导入以下 Markdown。在 /design/requirements 和 /design/cases 核对解析结果及版本，R 确认用例。打开 /web/snapshots 采集快照，检查目标唯一匹配。到 /web/scripts 用已审用例和快照生成脚本，R 核对脚本与摘要后批准，U 启动。查执行报告，核实商品和数量，保留页面、用例、脚本、任务及运行编号。

~~~text
需求：注册用户可搜索并加入商品购物车
规则：单次添加一件商品，购物车显示商品名称和数量
测试点：购物车数量与加购请求一致
角色：注册用户
场景：[CART] 通过商品搜索加入购物车
步骤：登录、搜索 Apple Juice、加入购物车
预期：购物车显示 Apple Juice (1000ml)，数量为 1
数据：{"query":"apple","product":"Apple Juice (1000ml)","quantity":1}
~~~

4. 在 Harness 用 get_task_status、get_test_result 传项目和对应编号，与 Dashboard 比对终态、断言与证据。用 /manage/suites、/manage/plans 建立包含 API 和 Web 已核对版本的串行计划。为每个位置准备新的预检或脚本，分别由 R 审批。用 start_plan_run 按工具输入模型提交计划、绑定和唯一幂等键，在 Dashboard 和 get_plan_run 读取同一 planrun 编号并比对各项结果。中断时先查原编号。工件过期、版本变化或重新执行需要新工件和重新审批。

## 5　原生导入和独立定位

切换原生环境，样本均在 tests/fixtures/phase5。每次先兼容预检，再冻结提交。R 在「版本与运行记录」展开冻结输入、环境、超时及审批摘要，单独批准此版本。U 启动并等到终态，核对清理状态。按次记录 compat 编号、审批人及证据摘要。

- /api/collections 选择 pass.postman_collection.json、environment.json 和 items.csv，调试序号留空。核对环境覆盖集合变量，CSV 迭代两行，下载报告检查 4 请求、6 断言。
- /ext/jmeter 选择 pass.jmx 和 items.csv。核对线程 1、启动 1 秒、循环 2，两个样本成功且错误率为零，下载 JTL。
- 由 U 在同一入口独立运行 fail.jmx 和 items.csv。只依据随包帮助和运行记录自行定位。先填预期、实测、根因和原始证据路径，再核对 /help?topic=failure 中的解释。两条失败均需由原始 JTL 的 responseCode、success 及冻结断言佐证，超时、缺文件或无采样不能代替。重新导入 pass.jmx 为新版本，重新审批并复测，保留原失败和新运行编号。
- 对下载的原文件运行 sha256sum，记录哈希及可访问的位置，上传前按授权脱敏。核实重开页面后原始记录仍可查。登记所有提示错误、文档偏差和人工介入。签认前由 R 核对各项审核身份与摘要。按窗口执行 bash scripts/deploy-linux.sh stop，保留验收记录，按运维要求处理临时卷和凭据。
