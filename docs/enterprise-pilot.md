# 企业试点配置

先在独立环境备份并运行 `alembic upgrade head` 至 `0023_p4_model_execution`，安装现有依赖锁。生产接入前先用合成项目完成对应验收。企业账号、组织、角色和引导摘要沿用 [P4-02 配置](access-and-model-config.md)。API 所需凭据从私有环境文件或部署环境注入。以下示例使用占位符。

## P4-03 企业登录与审计

1. 在 IdP 创建 Web OIDC 客户端。启用 Authorization Code 和 PKCE S256，签发 RS256 的 ID Token。客户端回调白名单精确登记 `https://<Dashboard域名>/api/v1/access/oidc/callback`。记录 Issuer、客户端 ID、客户端密钥和试点账号的 `sub`。试点适配器要求发现文档中的授权、Token 和 JWKS 端点与 Issuer 位于同一 HTTPS 源。LDAP 可在 IdP 侧联邦，平台使用经 OIDC 验证的固定 `sub` 绑定账号。
2. 配置 `JayTestPilot_OIDC_ISSUER`、`JayTestPilot_OIDC_CLIENT_ID`、`JayTestPilot_OIDC_CLIENT_SECRET` 和 `JayTestPilot_OIDC_REDIRECT_URI`，重建试点 API 容器。已有 HTTPS 反向代理也需屏蔽回调 URL 查询串的访问日志。
3. 用部署引导凭据建立人类账号及成员关系。向 `PUT /api/v1/enterprise/accounts/{account_id}/oidc` 发送 `{"subject":"<IdP的sub>"}`。发送 `{"subject":null}` 解除绑定。Dashboard 选择「企业单点登录」。账号停用、解除绑定和退出会删去对应会话。角色撤销在下一请求重新求值。
4. 组织管理员用 `GET /api/v1/enterprise/organizations/{org}/audit` 查询组织审计。可选过滤为 `project_id`、`subject`（操作者）、`action`、`request_id`、`since`、`until` 和 `page`。时间使用带时区的值。加 `export=true` 下载当前 100 条以内的 NDJSON，导出动作也写审计。账号和项目授权变更、可归属的拒绝与证据访问可对账。

PyJWT 2.15.1（MIT）用于固定算法、签名及 ID Token 声明校验，已加入后端依赖锁。

## P4-04 双节点与项目调度

1. 为两个可信 Worker 分别创建 `kind=runner` 的账号。把需要它执行的项目授予 `operator`，将原始令牌注入 `JTP_NODE_A_TOKEN` 和 `JTP_NODE_B_TOKEN`。在两节点统一设置 `JTP_RUNNER_PROJECT_LIMIT`。保留现有运行环境审批、Runner 镜像、内部网络和独立的执行凭据。
2. 在试点 Compose 环境追加 `-f infrastructure/compose/runner-nodes.yaml`，启用 `--profile runner-cluster` 并显式启动 `worker-a worker-b`。两个进程使用独立队列和节点编号。多主机部署为各主机选择不同节点编号及同名队列 `jtp-node-<编号>`，并为可信 Worker 配置同一 PostgreSQL / Redis 与受保护的本机 Docker 引擎。此配置用于 API / Web；阶段 3 性能预览沿用原单节点部署。
3. 组织管理员访问 `GET /api/v1/enterprise/organizations/{org}/runner-status?project_id=<项目ID>`，查看节点最近心跳、存活与排空状态、队列深度、最长等待、任务终态和 Worker 进程峰值内存。部署引导凭据通过 `PUT /api/v1/enterprise/runner-nodes/{name}` 提交 `{"draining":true}` 暂停新任务。恢复接单时设置为 `false`。
4. 执行中断后，已开始且副作用未知的任务记录为待对账，原节点重连后处理容器清理。按运行编号和步骤证据检查目标侧状态，再决定是否重新提交审批。

## P4-05 模型、密钥和断网恢复

用每项目独立的路由配置指定受信任的 OpenAI Chat Completions 兼容 API，例如以下环境变量值。

```dotenv
JayTestPilot_MODEL_ROUTES='{"proj_示例":{"daily_requests":25,"primary":{"kind":"gateway","base_url":"https://gateway.example.test/v1","model":"pilot-model","credential_ref":"vault:kv/jtp/pilot#gateway_key"},"fallback":{"kind":"local","base_url":"http://127.0.0.1:8081/v1","model":"local-pilot"}}}'
JayTestPilot_VAULT_URL=https://vault.example.test
JayTestPilot_VAULT_TOKEN=<由部署环境注入的只读凭据>
```

- 在 Vault 或 OpenBao 使用 KV v2。在 `kv/jtp/pilot` 保存 `gateway_key`，应用凭据仅授予 `kv/data/jtp/pilot` 的 `read`。每次调用解析当前版本。也可使用 `env:JTP_MODEL_<名称>`，并在 `JayTestPilot_MODEL_SECRETS` 提供对应值。
- 已有项目模型配置时，主路由模型 ID 应与其一致。鉴权用户向 `POST /api/v1/model-executions` 提交 `project_id`、同项目 `task_id`、`data_level`、`text`、`confirm_model_call:true`，并带 `Idempotency-Key`。同一请求键的重放返回用量和状态。持久化的是摘要、路径、用量和结果编号。配置中的 `rate` 可提供现有用量模块的价格表，实扣仍以账单对账为准。
- 核账时将模型执行返回的 `id` 与用量行 `reference` 对齐，将 `usage_id` 与用量行 `id` 对齐。若上游返回非空字符串 `id`，执行结果及同键重放另含 `provider_id_sha256`，值为该字符串 UTF-8 字节的 SHA-256 小写十六进制摘要。仅在服务方确认账单编号与响应编号一致时按摘要匹配，结合项目、供应方、模型和时间核对。缺失、重复或无法匹配的行留待查证，禁止仅凭金额认定实扣。
- 约定 `usage.prompt_tokens` 包含 `prompt_tokens_details.cached_tokens`，缺少缓存明细按零命中估算。缓存数必须是从零到输入总数的整数，异常计数使本次尝试失败。按未缓存输入、缓存输入和输出各自的每百万单价复算，每笔按四舍五入保留八位小数，按币种分别汇总。此路径不拆分缓存写入费。若供应商口径不同，需单独核验。测试票据只用 `FIXTURE`，保留未实扣状态。
- 在联网 Linux 构建机用最终源代码部署或构建所需镜像，并准备固定知识模型。用相同 `JTP_PROJECT_NAME` 和 `JTP_ENV_FILE` 执行 `bash scripts/offline-bundle.sh pack <新目录>`。把源代码和包复制到隔离主机。使用包内 `project.txt` 指定的镜像命名空间，设置 `JTP_OFFLINE_BUNDLE`，执行 `bash scripts/deploy-linux.sh up --demo`。镜像从包加载，部署使用禁拉取模式。
- 灾备先运行 `bash scripts/deploy-linux.sh backup <新目录>`，记录备份时间、当前数据库迁移头以及运行和附件摘要。将备份恢复到隔离的空数据库后，核对组织成员、项目、模型配置、审批、运行和附件。以最近可恢复备份时间计算 RPO，以启动恢复到业务可用的时间计算 RTO。凭据和环境文件通过专用渠道恢复。

参考 [Vault KV v2 读接口](https://developer.hashicorp.com/vault/docs/secrets/kv/kv-v2/cookbook/read-data) · [Chat Completions 请求契约](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)

### 模型异常与对账

模型调用结果中的 elapsed_ms 记录路由尝试总耗时。超时和非法 JSON 以 TIMEOUT、INVALID_JSON 标识，失败尝试的 usage_status 为 UNCONFIRMED。不得把缺少计量解释为免费。同一键重放不会重复发送。若原请求超过五分钟仍停在 RUNNING，重放视图显示 UNKNOWN 和 RECONCILIATION_REQUIRED。五分钟是本地排查提示阈值，不能证明供应方已停止执行。原记录保留，先按项目、调用编号和时间核对网关日志与账单，不要直接换键重发。

## P4-06 缺陷管理和 CI 回传

- 在 Dashboard 确认候选后，更新负责人和处理状态。负责人必须是拥有当前项目权限的启用人类账号。处理记录进入审计。审核人使用同项目的成功验收运行作为关闭证据。
- 要接外部工单，设置 `JayTestPilot_DEFECT_CONNECTORS` 为按项目 ID 映射的 JSON。每项提供 `base_url`、`token` 和用于校验链接的 `issue_host`。连接器契约为 `PUT /issues/{defect_id}` 接受 `{"title":"…"}`，并以该稳定资源键重复返回同一工单。通过 `GET /issues/{defect_id}` 读取现状。响应提供 `id`、`url`、单调递增的整数 `version` 和 `status`（OPEN、IN_PROGRESS 或 CLOSED）。目标工单产品若只有非幂等 POST，应先部署兼容的连接器，在目标侧持久化该映射。Dashboard 的审批发布只发送标题及稳定缺陷 ID。
- 为 GitHub Actions 和 Jenkins 分别创建 `kind=ci` 的专用账号与项目角色。配置 `JayTestPilot_CI_SOURCES`，每个来源指定对应的 `account_id`、`project_id`、`platform`、`pipeline` 和允许的 CI `host`。给两处作业配置 `JTP_CI_URL`（作业可达的可信 Dashboard HTTPS 地址）、`JTP_CI_SOURCE`、`JTP_CI_PROJECT` 和专用 Token。Jenkins 将 Token 存为 Secret Text 并设置 `JTP_CI_CREDENTIALS_ID`。各触发一次通过和一次受控失败，核对 Dashboard 终态及 CI 工件链接。 [已有 CI 回传配置](integrations.md)

## 阶段 6 模型调用与数据边界

调用方必须按数据来源声明 data_level，缺失或未知等级返回 400。旧版客户端应先升级。调用方负责确认分级，部署者负责管控路由和审查脱敏样本。禁止用公开等级提交内部资料。

| 等级 | 允许范围 |
|---|---|
| L0 | 公开资料，可用已配置的主路由及备用路由 |
| L1 | 已脱敏内部资料。外发必须同时启用项目路由 allow_redacted_egress 和单次请求 approve_redacted_egress，二者默认关闭。否则只允许本地回环。系统补充遮盖常见邮箱与中国大陆手机号，提交前仍须人工核对其他个人信息及商业标识 |
| L2 | 内部资料，仅允许 kind 为 local 的 127.0.0.1 或 IPv6 回环端点。不可用时返回失败或拒绝调用，不得切换到网关 |
| L3 | 凭据禁止提交或进入模型。检测到常见凭据赋值时拒绝调用，不能将模式识别当作完整密钥识别能力 |

Docker 内回环地址指 API 容器本身的网络命名空间。当前未授权跨主机本地模型端点。集合草稿按 L2 处理，仅向本地模型提供受限路径，不发送描述、查询串或标题。模型输出仍需走导入、审批和启动流程。

普通日志与 MCP 输出限制常见凭据字段和值，访问日志去除查询串。截图、Trace 与附件按内部证据管理，保持项目权限和访问审计。接入真实业务之前，需分别验证 Harness 主机文件隔离、自动标题、附加日志、网关实际留存及删除规则。运行时配置无法代替这些外部验收。

## 受控业务目标

默认只启用原合成执行目标。部署者先为每个试点项目准备独立的 Docker internal 网络及唯一的 pilot- 服务别名。创建项目和环境，将别名和端口列入环境允许列表，读取真实项目 ID、环境 ID 和版本。在 API 与 Worker 同步设置 JayTestPilot_TARGET_GRANTS，重建对应服务。以下 JSON 仅演示格式，启用前替换标识、网络和带时区的截止时间。

```json
{
  "http://pilot-library:8010": {
    "project_id": "proj_example",
    "environment_id": "env_example",
    "environment_version": 1,
    "revision": 1,
    "network": "pilot-library-private",
    "engines": ["postman"],
    "max_units": 1,
    "expires_at": "2026-01-01T00:00:00Z",
    "writes": false
  }
}
```

仅接受明确端口的内部 HTTP 源。一个源只能对应一个项目环境。部署者须独立核实网络成员、别名解析和隔离性。执行器启动前会检查网络的 Internal 标记。不要使用共享网络或公开服务。需要认证时，在授权内增加 credential_env 字段，填写以 JTP_PILOT_ 开头的专用环境变量名，仅向 Worker 注入对应值。继续使用原有输入凭据引用规则。轮换凭据时递增 revision。审批摘要包含授权摘要，改变授权内容后需重新生成和审批。撤销时移除对应条目并同步重建服务，另外取消在途任务。

max_units 是单次执行上限，范围为 1 至 10000。api 和 web 按脚本步骤计算，postman 按行数乘选中请求数，jmeter 按采样器数乘线程数和循环次数，performance 按速率乘秒数。Web 步骤可能触发多个网络请求。配额不统计项目累计用量。原有更严格的执行上限保持有效。

API 写操作和 Web 测试需同时开启 writes 和环境动态操作并完成原审批。试点 Web 快照和定位检查只放行同源 GET、HEAD 和 OPTIONS。原生导入仍限 GET 和 HEAD。目标授权不扩展脚本编译能力，Web 仍需兼容现有页面模板，性能目标需兼容现有 k6 场景。真实企业目标另行验收。
