# 基础权限与模型配置

## 配置访问令牌

默认 `JayTestPilot_ACCESS_MODE=local`，适用于既有回环单用户部署。启用项目权限时，将私有部署环境文件中的模式设为 `token`，为每位调用者生成独立 URL 安全随机令牌，分发原值，并在服务端登记 SHA-256。API 启动时校验授权清单是否包含管理员，以及每个项目角色的授权范围。修改授权清单后重新创建 API 容器并重新连接 MCP 启动进程。浏览器在下一次请求时按新清单校验。

```bash
python3 -c 'import hashlib,secrets; token=secrets.token_urlsafe(32); print(token); print(hashlib.sha256(token.encode()).hexdigest())'
```

示例中的摘要和项目 ID 均需替换。可先通过管理员身份建立项目，再按项目 ID 绑定其他角色。

```dotenv
JayTestPilot_ACCESS_MODE=token
JayTestPilot_ACCESS_GRANTS='[{"actor":"owner","role":"admin","sha256":"<管理员令牌摘要>"},{"actor":"review-user","role":"reviewer","projects":["<项目ID>"],"sha256":"<审核人令牌摘要>"}]'
```

| 角色 | 权限 |
|---|---|
| `admin` 管理员 | 访问全部项目，管理环境、审批、执行及模型配置。 |
| `operator` 执行者 | 读取授权项目及证据、准备资产、预检和提交已批准的执行。 |
| `reviewer` 审核人 | 读取授权项目及证据，执行审核和账单核对。 |
| `viewer` 只读 | 读取授权项目、运行和证据，以及按项目检索知识。 |

REST 调用使用 `Authorization: Bearer <令牌>`，并按接口传递 `project_id`。项目列表按授权过滤，资源仍须通过原有归属检查。Dashboard 使用同源的 HttpOnly 会话 Cookie。令牌模式下，审批记录的操作者由服务端身份确定。

Harness 的本地 stdio 配置沿用现有示例。在启动 Harness 的环境中导出该进程专用的 `JayTestPilot_MCP_TOKEN`，并在运行 API 容器中配置相同的授权清单。对于 Linux 部署入口，沿用启动时的 Compose 项目名、`--env-file` 和 Compose 文件参数，在 `exec -T` 后透传 `-e JayTestPilot_MCP_TOKEN`。项目角色调用 `get_task_status` 时需带项目 ID。MCP 不提供审批工具。

## 项目模型

管理员可在「AI 能力中心 → 模型配置」中设置供应商、模型 ID 和密钥引用。每个项目可保存一份当前配置，保存时递增版本。服务端从 `JayTestPilot_MODEL_SECRETS` 映射读取凭据，数据库和接口只记录引用。

```dotenv
JayTestPilot_MODEL_SECRETS='{"JTP_MODEL_TEAM":"replace-with-provider-key"}'
```

对应引用填写 `env:JTP_MODEL_TEAM`。配置构成调用准备信息，显式点击「验证连接」后，服务端仅向 [DeepSeek 模型列表](https://api-docs.deepseek.com/zh-cn/api/list-models/) 或 [OpenAI 模型列表](https://developers.openai.com/api/reference/resources/models/methods/list) 发起带凭据的查询，并验证所选模型 ID。探测结果记录在审计日志中。模型配置与连通性验证不改变现有 Harness 的模型选择和阶段二用量账单流程。


## 企业模式（阶段 4）

后续 OIDC、审计、Runner、模型路由和工单接入见 [企业试点配置](enterprise-pilot.md)。

升级至 `0019_p4_organizations` 后启用 `JayTestPilot_ACCESS_MODE=enterprise`。迁移把已有项目归到 `org_default`，领域对象沿用原项目 ID。项目名在组织内唯一。先备份和演练恢复，再切换环境。回退时使用升级前的备份恢复原版本，迁移不会移除企业隔离边界。

部署操作员为引导凭据生成独立高熵令牌，在 API 环境中配置其 SHA-256 为 `JayTestPilot_ENTERPRISE_BOOTSTRAP_SHA256`。原始令牌只为下面的管理调用提供 Bearer 凭据。每个账号有独立令牌，平台只接收和保存其 SHA-256。可用已有令牌生成方式为人类、MCP、CI 和 Worker 分别生成值。

| 维护任务 | REST 路径与请求字段 |
| --- | --- |
| 新建和列出组织 | `POST /api/v1/enterprise/organizations` 提交 `name`。同路径 `GET` 返回可见组织。默认组织已随迁移创建。 |
| 创建、停用和轮换账号 | `POST /api/v1/enterprise/accounts` 提交 `actor`、`kind`、`token_sha256`。账号类型用 `human`、`mcp`、`ci` 或 `runner`。对 `/enterprise/accounts/{account_id}` 提交 `PATCH {"enabled": false}` 停用。对其 `/credential` 提交 `PUT` 轮换摘要。 |
| 组织成员 | 对 `/api/v1/enterprise/organizations/{org}/members/{account_id}` 提交 `PUT {"role":"admin"}` 委派组织管理员。组织管理员可管理普通 `member`。通过 `DELETE` 撤销成员关系及其项目权限。 |
| 创建项目 | 组织管理员通过 Dashboard 选择组织，或向 `POST /api/v1/projects` 提交 `organization_id` 和项目名称。 |
| 授予项目角色 | 向 `/api/v1/enterprise/organizations/{org}/projects/{project}/members/{account_id}` 提交 `PUT {"role":"operator"}` 或其他项目角色，通过 `DELETE` 撤销。组织成员是先决条件。 |
| 读取成员和角色 | 组织管理员使用 `GET /api/v1/enterprise/organizations/{org}/members` 及 `/api/v1/enterprise/organizations/{org}/projects/{project}/members`。 |

引导凭据只能调用企业管理面。人类账号使用原 Dashboard 登录入口，所选项目决定页面角色。组织管理员可以操作本组织项目。普通成员各项目独立授权。项目角色沿用管理员、执行者、审核人、只读的权限。每次请求重新读取启用状态与授权，停用、轮换和撤销在下一次请求生效。

MCP 使用 `JayTestPilot_MCP_TOKEN` 的 MCP 账号。CI 来源继续限定项目、平台、流水线和 HTTPS 主机，企业模式中将来源的 `account_id` 设置为 CI 账号 ID，并在外部作业中使用该账号的原始令牌。可信 Worker 在环境中使用 `JayTestPilot_RUNNER_TOKEN`。各服务账号须加入组织并获得允许项目的 `operator` 或 `viewer` 角色。执行、上报和领取任务需要 `operator`。无可用 Worker 时已审批的任务保留在队列，状态可由有权限的 Dashboard 用户查看。

现有单用户和部署令牌模式仍可管理默认组织。企业试点数据的恢复以备份为边界。
