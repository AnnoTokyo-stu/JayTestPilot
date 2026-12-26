<h1 align="center">JayTestPilot</h1>

<p align="center"><strong>从一份需求、一组接口，到一份能定位失败原因的测试报告。</strong></p>
<p align="center">可自部署的测试工作台，集中管理用例、自动化脚本、测试计划和运行证据。<br>用浏览器操作，也可以让 AI 助手查询已授权项目的结果。</p>

<p align="center">
<a href="#start">快速安装</a> · <a href="#tour">订单实例</a> · <a href="#features">功能全览</a> · <a href="#connect">AI 与 MCP</a> · <a href="#ops">部署运维</a> · <a href="LICENSE">Apache 2.0</a>
</p>

![工作台总览，查看近期执行、成功率和待审批任务](https://raw.githubusercontent.com/AnnoTokyo-stu/JayTestPilot/main/docs/screens/overview.png)

[工作台总览，查看近期执行、成功率和待审批任务 · 查看原图](docs/screens/overview.png)

## 先选一个起点

| 你手上有什么 | 从哪里开始 | 下一步 |
| --- | --- | --- |
| 一份产品需求文档 | 文档中心 → 需求与用例 | 核对原文，审核草稿，保存用例版本 |
| 一份 OpenAPI 规格 | API 规格与接口资产 → API 依赖图谱 | 确认参数来自哪里，组装业务流并预检 |
| 一套 Postman 请求 | [Postman 集合](docs/postman-workflow.md) | 检查变量和脚本，选择环境，查看 Newman 运行结果 |
| 一个改版后的页面 | [Web 快照与元素定位](docs/web-locator-review.md) | 对比原定位和新候选，复核后再执行 |
| 一批回归用例 | [测试套件 → 测试计划](docs/plan-stages.md) | 固定版本、设置失败策略，分阶段运行 |
| 一份 JMeter 计划 | [JMeter 导入](docs/native-imports.md) | 检查 CSV、参数和依赖，配置[调度](docs/jmeter-schedule.md) |
| 一条失败的构建 | 执行中心 → 运行详情 | 查看失败步骤、请求、截图，核对关联缺陷 |
| 一个任务编号 | [只读 MCP 客户端](docs/mcp-clients.md) | 让助手核对项目权限、任务状态和运行报告 |

<a id="start"></a>
## 快速安装

准备 Linux 或 Windows WSL2、Docker Engine 和 Docker Compose 2.24.4 以上版本。首次构建需要联网下载依赖、镜像和知识检索模型。使用可信的本机环境，Worker 需要访问 Docker。

```bash
git clone --depth 1 https://github.com/AnnoTokyo-stu/JayTestPilot.git
cd JayTestPilot
bash scripts/deploy-linux.sh up --demo
curl -fsS http://127.0.0.1:8080/readyz
```

打开 [本机工作台](http://127.0.0.1:8080)，在「项目与环境」中新建项目。首次使用可从「使用帮助」搜索「导入 Postman」。`--demo` 会启动合成测试服务，数据库中不会预置截图里的历史运行。

**第一次使用**　进入「项目与环境」选择项目和目标环境。按 **Ctrl + K** 搜索页面、项目或编号。想先熟悉界面，可以去「使用帮助」搜索“排查断言失败”。对真实服务发起测试前，请先确认测试范围和写操作授权。

<a id="tour"></a>
## 跟着一笔订单读懂报告

假设你要验证一条业务规则，订单取消后不能再支付。只确认“取消接口返回成功”还不够，最后还要发起一次支付，验证系统确实拒绝了它。

| 环节 | 检查什么 | 失败时先看哪里 |
| --- | --- | --- |
| 登录、创建 | 登录结果能否传给后续请求，是否生成订单编号 | 环境变量、认证信息引用、响应提取路径 |
| 查询、取消 | 查询到的是不是刚才的订单，状态是否按预期变化 | 步骤间参数映射、目标环境和响应断言 |
| 取消后支付 | 服务能否按业务约定拒绝支付 | 预期错误码和实际响应。正确拒绝应判为通过 |

![七步合成订单报告，逐步查看结果与耗时](https://raw.githubusercontent.com/AnnoTokyo-stu/JayTestPilot/main/docs/screens/report.png)

[七步合成订单报告，逐步查看结果与耗时 · 查看原图](docs/screens/report.png)

**任务结束后，怎样确认测试真的通过了？** 先看任务状态，再打开关联运行，核对每一步断言。还要查看证据是否完整、测试数据是否清理。若只有部分步骤失败，可以带着失败步骤、用例版本和执行环境去排查，修复后再比较两次运行。

![在帮助中心用自然语言搜索断言失败的排查步骤](https://raw.githubusercontent.com/AnnoTokyo-stu/JayTestPilot/main/docs/screens/help.png)

[在帮助中心用自然语言搜索断言失败的排查步骤 · 查看原图](docs/screens/help.png)

<a id="features"></a>
## 功能全览

### 01　需求、用例和版本

- **项目与环境**　把测试目标按项目分开管理。执行前确认环境，复查报告时按运行使用的版本定位。
- **文档中心**　从 PRD 提取需求，回看来源，人工确认生成的用例草稿。把正常路径、边界值和异常分支分别写清楚。
- **测试用例与版本**　保留修改前后的内容。需求变化时先比较版本，再选择需要回归的用例。
- **需求覆盖**　从已评审需求出发，区分已有批准用例、已有批准脚本和最近执行通过。保存覆盖快照，便于比较改版前后的遗漏。

### 02　API 自动化与测试数据

| 工具 | 用途 |
| --- | --- |
| API 规格与接口资产 | 从规格建立接口清单，查看请求参数与返回结构 |
| API 依赖图谱 | 检查上游返回值和下游输入之间的关系，定位缺失依赖 |
| API 业务流与预检 | 将多个请求按顺序编排，保存版本，预检并经人工审批后执行 |
| 公共 Fixture | 复用测试准备步骤，减少每个流程各写一份初始化逻辑 |
| Postman 集合 | 沿用现有集合，核对变量、脚本和运行环境，查看导入限制与执行结果 |

建议先用合成数据跑通一条短流程，再加入异常断言。已有资产可以先查阅[原生导入支持范围](docs/native-imports.md)。

### 03　Web 自动化与定位维护

页面改版后，“找不到按钮”和“找到两个同名按钮”需要不同的处理方式。

1. 采集页面快照，选择目标控件，必要时限定范围和稳定锚点。
2. 在原页面建立基线。改版后比较命中数、可访问名称、测试标识和元素 ID。
3. 复核候选的唯一性与可操作性。出现歧义时缩小范围，确认脚本版本和目标网站后再批准执行。
4. 运行失败时结合截图与 Trace 还原操作顺序。详见[定位改版复验指南](docs/web-locator-review.md)。

### 04　测试套件与回归计划

把登录、下单、退款等流程组织成套件，计划引用确定的套件版本。给冒烟测试设置首个失败即停，避免在登录失败后继续产生大量无效结果。对允许重试的任务设置最大尝试次数，复盘时同时看首轮和重试结果。

![测试计划页面展示套件数量、修订号、失败策略和最大尝试次数](https://raw.githubusercontent.com/AnnoTokyo-stu/JayTestPilot/main/docs/screens/plans.png)

[测试计划页面展示套件数量、修订号、失败策略和最大尝试次数 · 查看原图](docs/screens/plans.png)

[分阶段执行](docs/plan-stages.md)支持设置阶段宽度、重复次数和执行条件。可以先验证关键路径，成功后再进入后续阶段。

### 05　执行、趋势与缺陷

- **执行中心**　按任务找到运行，查看状态、步骤、耗时和证据。区分业务断言失败、超时和取消。
- **质量趋势**　按日期查看成功、失败、重试和超时。比较同一脚本与环境版本的多次执行，识别结果不一致的情况。
- **缺陷管理与相似缺陷**　从失败记录整理缺陷候选，先查相似问题，再决定是否新建或关联已有工单。保留修复前后的运行依据。

![质量趋势页，按日期查看任务结果和重复执行稳定性](https://raw.githubusercontent.com/AnnoTokyo-stu/JayTestPilot/main/docs/screens/trends.png)

[质量趋势页，按日期查看任务结果和重复执行稳定性 · 查看原图](docs/screens/trends.png)

### 06　性能、移动端与协议

| 场景 | 可以做什么 | 使用条件 |
| --- | --- | --- |
| HTTP 负载 | 配置负载，观察请求结果与监控数据，按需使用 k6、Locust 等执行方式 | 管理员开启性能执行器并准备好镜像，参见[性能指南](docs/performance-testing.md) |
| JMeter | 导入 JMX，核对数据文件和参数，安排执行时间 | 使用支持的组件与依赖，参见[调度说明](docs/jmeter-schedule.md) |
| Android | 在专用执行环境中运行计数示例，检查断言、失败截图和复跑结果 | 已在 MuMu 验证。不同真机的安装和系统权限需要单独验证 |
| TCP | 在受控环境中执行回环测试，检查收发结果 | 需要专用执行环境 |
| 微信小程序、WebSocket、MQTT | 有独立脚本验证记录 | 当前工作台没有相应的一键执行入口 |

<a id="connect"></a>
## AI 能力与外部助手

### 在平台内管理 AI 测试

| 页面 | 你可以做什么 |
| --- | --- |
| Agent 任务 | 查看任务输入、生成结果及失败情况，复核建议后再使用 |
| 项目知识库 | 添加项目资料，检索相关内容，检查回答依据 |
| Skills 管理 | 从模板创建测试规则，验证、发布并追踪使用版本 |
| 模型配置 | 管理员配置可用模型与凭据引用，按[权限与模型配置指南](docs/access-and-model-config.md)管理访问 |
| 模型调用与费用 | 对照调用记录、Token 用量与估算费用，逐笔扣款以供应商账单为准 |
| 智能体评测 | 对照基线与当前结果，在相同环境和判分规则下比较共同题目 |
| 多 Agent 协作评测 | 查看多角色协作的评测表现，与单 Agent 结果分开分析 |

### 在 DeepSeek Harness 中查一次运行

给助手配置项目范围内的只读身份后，可以直接问下面的问题。把方括号内的内容换成工作台里的真实编号。

> 请确认我能否查看项目 【项目编号】，再检查合成订单任务 【任务编号】 是否完成。请说明依据，查不到的内容不要猜测。

一次真实对话中，DeepSeek 自主选择了以下四个工具。这里省略了本机标识。

| 助手做了什么 | 调用工具 | 核对的内容 |
| --- | --- | --- |
| 查找可访问的项目 | `list_projects` | 目标项目是否在授权列表 |
| 确认项目上下文 | `get_project_context` | 当前身份能否读取该项目 |
| 查询任务 | `get_task_status` | 任务状态及关联运行编号 |
| 读取运行报告 | `get_test_result` | 七步通过、退出码为 0、证据完整、清理完成 |

**可选接入方式**　[DeepSeek Harness 插件](docs/integrations.md)使用内置 MCP 客户端。也可以用 [MCP Inspector CLI 或 MCPorter](docs/mcp-clients.md)查询同一个任务。只读桥接提供 15 个工具，需要项目范围内的 viewer 身份。平台中的 Skills 管理与 Harness 插件分别配置。

外部助手会把可见的工具结果发送给所选模型。请只授权必要项目，先用合成数据验证。助手自身的模型费用需要在客户端与供应商侧核对，不会自动计入平台内的模型账本。

<a id="ops"></a>
## 团队接入与日常运维

| 需求 | 推荐做法 |
| --- | --- |
| 接入持续集成 | 通过 [REST 与 CI 接入指南](docs/integrations.md)连接 GitHub Actions 或 Jenkins，核对构建和测试结果，保留失败与修复后的记录 |
| 管理访问 | 个人部署采用可信本机环境。多人使用时为每人配置独立身份与项目范围，按角色分配查看、操作、审批权限 |
| 统一登录 | 在独立环境中配置 OIDC，使用 Keycloak 等身份提供方，验证组织隔离、撤权与恢复。参见[企业环境指南](docs/enterprise-pilot.md) |
| 迁移与恢复 | 分别保存数据库、附件和私有配置，在隔离空库恢复，并核对关键记录与附件摘要 |
| 选择版本 | 本页对应主分支。需要固定快照可从[发行页](https://github.com/AnnoTokyo-stu/JayTestPilot/releases)下载，按 SHA256SUMS 校验。旧快照界面可能与本页不同 |

<details>
<summary><b>查看服务、备份或停止</b></summary>

```bash
bash scripts/deploy-linux.sh status
bash scripts/deploy-linux.sh backup ../jtp-backup
bash scripts/deploy-linux.sh stop
```

备份目标应为新目录。附件和密钥配置需要另行保存。恢复时请使用隔离空库。详见[个人部署与回退](docs/personal.md)。

</details>

### 更多资料

[个人部署手册](docs/personal.md) · [Linux 部署与恢复](docs/linux-deployment.md) · [安全说明](SECURITY.md) · [依赖与限制](docs/preview.md) · [自动化检查](https://github.com/AnnoTokyo-stu/JayTestPilot/actions/workflows/ci.yml) · [开发者手册](DEVELOPMENT.md) · [参与贡献](CONTRIBUTING.md) · [第三方许可](THIRD_PARTY.md)

如果图片未显示，可以直接[打开截图目录](docs/screens)或下载源码后查看 `docs/screens/`。
