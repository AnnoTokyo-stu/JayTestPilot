/*
 * 模块注册表。V1.0 §3.4 要求导航、路由和开放状态使用同一份定义：
 * 导航不允许显示 ACTIVE 而页面空白，PLANNED 页面展示路线图而不是伪造功能。
 *
 * 每个 ACTIVE 模块都标注它实际调用的后端 REST 接口（以本机 OpenAPI 为准，HEAD 56e43f4）。
 * `restGaps` 记录后端尚无接口、因此界面上必须显示真实受限状态的部分。
 */

export type ModuleStatus = 'ACTIVE' | 'PREVIEW' | 'PLANNED' | 'DISABLED' | 'DEPRECATED'

export interface ModuleDefinition {
  id: string
  title: string
  route: string
  group: string
  status: ModuleStatus
  targetStage: number
  description: string
  /** 该页面实际调用的后端接口。PLANNED 模块为空。 */
  rest?: string[]
  /** 该页面受限的原因：后端缺口或依赖未就绪。 */
  restGaps?: string[]
  /** 侧栏不单独列出，但保留路由（详情页等）。 */
  hidden?: boolean
}

export interface ModuleGroup {
  id: string
  title: string
  icon: string
}

export const MODULE_GROUPS: ModuleGroup[] = [
  { id: 'workbench', title: '工作台', icon: 'LayoutDashboard' },
  { id: 'project', title: '项目管理', icon: 'FolderKanban' },
  { id: 'design', title: '测试设计', icon: 'FileText' },
  { id: 'api', title: 'API 测试', icon: 'Network' },
  { id: 'web', title: 'Web 自动化', icon: 'MousePointerClick' },
  { id: 'manage', title: '测试管理', icon: 'ClipboardList' },
  { id: 'exec', title: '测试执行', icon: 'Play' },
  { id: 'ai', title: 'AI 能力中心', icon: 'Sparkles' },
  { id: 'ext', title: '扩展测试能力', icon: 'Boxes' },
  { id: 'system', title: '集成与系统', icon: 'Settings' },
]

export const MODULES: ModuleDefinition[] = [
  /* ---------- 工作台 ---------- */
  {
    id: 'workbench.overview',
    title: '项目总览',
    route: '/',
    group: 'workbench',
    status: 'ACTIVE',
    targetStage: 1,
    description: '项目、环境与任务的真实汇总，按当前项目上下文过滤。',
    rest: ['GET /projects', 'GET /projects/{id}/environments', 'GET /tasks'],
  },

  {
    id: 'workbench.help', title: '使用帮助', route: '/help', group: 'workbench',
    status: 'ACTIVE', targetStage: 5, description: '查找安装步骤、导入示例和运行故障的处理方法。',
  },

  /* ---------- 项目管理 ---------- */
  {
    id: 'project.list',
    title: '项目与环境',
    route: '/projects',
    group: 'project',
    status: 'ACTIVE',
    targetStage: 1,
    description: '项目列表与新建，项目下的测试环境、变量与 Secret 引用管理。',
    rest: [
      'GET /projects',
      'POST /projects',
      'GET /projects/{id}/environments',
      'POST /projects/{id}/environments',
      'PATCH /environments/{id}',
    ],
    restGaps: ['项目名称只在已加载的记录中查找。'],
  },

  /* ---------- 测试设计 ---------- */
  {
    id: 'design.documents',
    title: '文档中心',
    route: '/design/documents',
    group: 'design',
    status: 'ACTIVE',
    targetStage: 1,
    description: '导入 Markdown / TXT / 文本型 PDF、DOCX，按 ID 查看解析结果与原件。',
    rest: ['POST /documents', 'GET /documents/{id}', 'GET /documents/{id}/original'],
    restGaps: [
      '输入文档 ID 或从需求覆盖页打开已解析文档。',
    ],
  },
  {
    id: 'design.requirements',
    title: '需求与用例',
    route: '/design/requirements',
    group: 'design',
    status: 'ACTIVE',
    targetStage: 1,
    description: '按需求覆盖视图查看需求、关联用例版本与最近执行，并提交需求确认。',
    rest: ['GET /requirement-coverage', 'POST /requirements/{id}/review'],
  },
  {
    id: 'design.cases',
    title: '测试用例与版本',
    route: '/design/cases',
    group: 'design',
    status: 'ACTIVE',
    targetStage: 1,
    description: '查看用例版本、创建新版本、提交审核，并比较同一用例两个版本的字段差异。',
    rest: [
      'GET /test-case-versions/{id}',
      'PATCH /test-case-versions/{id}',
      'POST /test-case-versions/{id}/review',
      'GET /test-case-versions/{id}/diff',
    ],
    restGaps: ['从需求覆盖页打开用例，或输入版本 ID 查询。'],
  },

  /* ---------- API 测试 ---------- */
  {
    id: 'api.collections', title: 'Postman 集合', route: '/api/collections', group: 'api',
    status: 'PREVIEW', targetStage: 5, description: '编辑集合与环境，调试单个请求或运行全部迭代。',
    rest: ['POST /compatibility-runs/import', 'GET /compatibility-runs'],
  },
  {
    id: 'api.specs',
    title: 'API 规格与接口资产',
    route: '/api/specs',
    group: 'api',
    status: 'ACTIVE',
    targetStage: 1,
    description: '导入 Swagger 2.0 / OpenAPI 3.0、3.1 的 JSON 或 YAML，查看版本化操作资产。',
    rest: ['GET /api-specs', 'POST /api-specs', 'GET /api-specs/{id}', 'GET /api-endpoints'],
  },
  {
    id: 'api.dependencies',
    title: 'API 依赖图谱',
    route: '/api/dependencies',
    group: 'api',
    status: 'ACTIVE',
    targetStage: 1,
    description: '可视化操作间依赖，提交候选并人工确认或驳回；确认时检查循环依赖。',
    rest: [
      'GET /api-dependencies/graph',
      'POST /api-dependencies',
      'POST /api-dependencies/{id}/review',
    ],
  },
  {
    id: 'api.flows',
    title: 'API 业务流与预检',
    route: '/api/flows',
    group: 'api',
    status: 'ACTIVE',
    targetStage: 1,
    description: '创建顺序业务流版本，发起静态或已授权连通性预检，审核脚本并批准执行。',
    rest: [
      'POST /api-business-flows',
      'GET /api-business-flows/{id}',
      'POST /preflight-runs',
      'GET /preflight-runs/{id}',
      'GET /preflight-runs/{id}/script',
      'POST /preflight-runs/{id}/review',
      'POST /test-runs',
    ],
    restGaps: [
      '输入 ID 查询业务流与预检，本次会话的记录可直接打开。',
    ],
  },
  {
    id: 'api.fixtures',
    title: '公共 Fixture',
    route: '/api/fixtures',
    group: 'api',
    status: 'ACTIVE',
    targetStage: 1,
    description: '受控公共 Fixture 的版本列表、新建修订与人工审核，用于非敏感结构化数据。',
    rest: [
      'GET /shared-fixtures',
      'POST /shared-fixtures',
      'GET /shared-fixtures/{id}',
      'POST /shared-fixtures/{id}/review',
    ],
  },

  /* ---------- Web 自动化 ---------- */
  {
    id: 'web.snapshots',
    title: 'Web 快照与元素定位',
    route: '/web/snapshots',
    group: 'web',
    status: 'ACTIVE',
    targetStage: 1,
    description: '对授权环境采集页面快照，检查 Locator 候选的匹配数、可见性与唯一性。',
    rest: ['POST /page-snapshots', 'GET /page-snapshots/{id}'],
    restGaps: ['输入 ID 查询快照，本次会话的记录可直接打开。'],
  },
  {
    id: 'web.scripts',
    title: 'Web 脚本审核与执行',
    route: '/web/scripts',
    group: 'web',
    status: 'ACTIVE',
    targetStage: 1,
    description: '由已审用例版本与快照生成 Playwright 脚本，人工审核后在隔离 Runner 执行。',
    rest: [
      'POST /web-scripts',
      'GET /web-scripts/{id}',
      'GET /web-scripts/{id}/script',
      'POST /web-scripts/{id}/review',
      'POST /web-scripts/{id}/runs',
    ],
    restGaps: ['输入 ID 查询脚本，本次会话的记录可直接打开。'],
  },

  /* ---------- 测试管理 ---------- */
  {
    id: 'manage.suites',
    title: '测试套件',
    route: '/manage/suites',
    group: 'manage',
    status: 'ACTIVE',
    targetStage: 1,
    description: '有序组织 API 业务流版本与已审 Web 用例版本，同名创建会增加修订号。',
    rest: ['GET /test-suites', 'POST /test-suites', 'GET /test-suites/{id}'],
  },
  {
    id: 'manage.plans',
    title: '测试计划与执行',
    route: '/manage/plans',
    group: 'manage',
    status: 'ACTIVE',
    targetStage: 1,
    description: '按套件版本组装计划，配置失败策略与重试，提交计划执行并查看逐项结果。',
    rest: [
      'GET /test-plans',
      'POST /test-plans',
      'GET /test-plans/{id}',
      'POST /plan-runs',
      'GET /plan-runs/{task_id}',
      'POST /plan-runs/{task_id}/cancel',
    ],
  },
  {
    id: 'manage.coverage',
    title: '需求覆盖',
    route: '/manage/coverage',
    group: 'manage',
    status: 'ACTIVE',
    targetStage: 1,
    description: '按文档统计需求的用例覆盖、脚本就绪与执行通过，可下钻到来源与版本。',
    rest: ['GET /requirement-coverage'],
  },

  /* ---------- 测试执行 ---------- */
  {
    id: 'exec.tasks',
    title: '执行中心',
    route: '/exec/tasks',
    group: 'exec',
    status: 'ACTIVE',
    targetStage: 1,
    description: '查看任务进度和执行步骤，审批、取消或重试任务。',
    rest: [
      'GET /tasks',
      'GET /tasks/{id}',
      'POST /tasks/{id}/approve',
      'POST /tasks/{id}/cancel',
      'POST /tasks/{id}/retry',
    ],
  },
  {
    id: 'exec.run',
    title: '运行详情与证据',
    route: '/exec/runs/:runId',
    group: 'exec',
    status: 'ACTIVE',
    targetStage: 1,
    description: '单次运行的步骤级断言、证据摘要、失败截图与受控 Trace，以及 PRD 溯源链。',
    rest: [
      'GET /test-runs/{id}',
      'GET /test-runs/{id}/evidence/{evidence_id}',
      'GET /test-runs/{id}/attachments/{attachment_id}',
    ],
    hidden: true,
  },
  {
    id: 'exec.trends',
    title: '质量趋势',
    route: '/exec/trends',
    group: 'exec',
    status: 'ACTIVE',
    targetStage: 2,
    description: '查看执行、需求覆盖和 Agent 评测的变化，核对异常运行与报告证据。',
  },

  /* ---------- AI 能力中心 ---------- */
  {
    id: 'ai.agent',
    title: 'Agent 任务',
    route: '/ai/agent',
    group: 'ai',
    status: 'PREVIEW',
    targetStage: 1,
    description: '检索项目资产与历史快照，恢复预检审批，跟踪任务和运行证据。',
    rest: ['GET /agent/assets', 'GET /tasks', 'POST /tasks', 'POST /tasks/{id}/approve'],
  },
  {
    id: 'ai.knowledge',
    title: '项目知识库',
    route: '/ai/knowledge',
    group: 'ai',
    status: 'ACTIVE',
    targetStage: 2,
    description: '检索已发布资料，核对来源、版本与原文位置。',
    rest: ['POST /knowledge/search', 'GET /knowledge/sources', 'POST /knowledge/sources/{id}/review'],
  },
  {
    id: 'ai.skills',
    title: 'Skills 管理',
    route: '/ai/skills',
    group: 'ai',
    status: 'ACTIVE',
    targetStage: 2,
    description: '验证和发布可复用的测试规则，追溯每次使用的版本。',
    rest: ['GET /skills/versions', 'POST /skills/versions/{id}/validate', 'POST /skills/versions/{id}/review'],
  },
  {
    id: 'ai.model-config',
    title: '模型配置',
    route: '/ai/model-config',
    group: 'ai',
    status: 'ACTIVE',
    targetStage: 3,
    description: '管理项目模型与密钥引用，验证供应商连接。',
    rest: ['GET /model-config/{project_id}', 'PUT /model-config/{project_id}', 'POST /model-config/{project_id}/probe'],
  },
  {
    id: 'ai.models',
    title: '模型调用与费用',
    route: '/ai/models',
    group: 'ai',
    status: 'ACTIVE',
    targetStage: 2,
    description: '查看模型用量、价格估算与已核对账单。',
  },
  {
    id: 'ai.evaluation',
    title: '智能体评测',
    route: '/ai/evaluation',
    group: 'ai',
    status: 'ACTIVE',
    targetStage: 2,
    description: '导入固定题库的运行结果，对照历史基线定位退步，查看判分和运行证据。',
  },

  /* ---------- 扩展测试能力 ---------- */
  {
    id: 'ext.app',
    title: 'APP 自动化',
    route: '/ext/app',
    group: 'ext',
    status: 'PREVIEW',
    targetStage: 4,
    description: '在专用 Android 模拟器上运行计数场景，查看执行结果与截图。',
  },
  {
    id: 'ext.mini', title: '微信小程序', route: '/ext/mini', group: 'ext',
    status: 'PLANNED', targetStage: 5,
    description: '本地已验证模拟购物车，真实项目与页面执行入口尚未开放。',
  },
  {
    id: 'ext.jmeter', title: 'JMeter 计划', route: '/ext/jmeter', group: 'ext',
    status: 'PREVIEW', targetStage: 5, description: '检查 JMX 依赖，审批负载并查看采样结果。',
    rest: ['POST /compatibility-runs/import', 'GET /compatibility-runs'],
  },
  {
    id: 'ext.perf',
    title: '性能测试',
    route: '/ext/perf',
    group: 'ext',
    status: 'PREVIEW',
    targetStage: 3,
    description: '审核后运行隔离环境中的轻量 HTTP 场景，查看阈值和指标。',
  },
  {
    id: 'ext.protocols',
    title: 'TCP 协议测试',
    route: '/ext/protocols',
    group: 'ext',
    status: 'PREVIEW',
    targetStage: 4,
    description: '此页提供 TCP 回环计数。WebSocket 和 MQTT 仅支持本地命令行回环验证。',
  },
  {
    id: 'ext.defects',
    title: '缺陷管理与相似缺陷',
    route: '/ext/defects',
    group: 'ext',
    status: 'PREVIEW',
    targetStage: 3,
    description: '从失败运行创建候选、人工审核、查看相似缺陷和关联工单。',
  },
  {
    id: 'ext.multiagent',
    title: '多 Agent 协作',
    route: '/ext/multi-agent',
    group: 'ext',
    status: 'PREVIEW',
    targetStage: 3,
    description: '默认使用单 Agent。双角色仅供评测，尚未开放为默认流程。',
  },

  /* ---------- 集成与系统 ---------- */
  {
    id: 'system.integrations',
    title: 'MCP 与 REST 接入',
    route: '/system/integrations',
    group: 'system',
    status: 'ACTIVE',
    targetStage: 1,
    description: '检查服务状态，查询 REST 接口和 MCP 接入方式。',
    rest: ['GET /healthz', 'GET /readyz', 'GET /openapi.json'],
  },
  {
    id: 'system.settings',
    title: '系统设置',
    route: '/system/settings',
    group: 'system',
    status: 'ACTIVE',
    targetStage: 1,
    description: '主题、侧栏与界面偏好。偏好只保存非敏感 UI 状态，不保存任何凭据。',
  },
  {
    id: 'system.cicd',
    title: 'CI 接入',
    route: '/system/cicd',
    group: 'system',
    status: 'ACTIVE',
    targetStage: 3,
    description: '查看 GitHub Actions 和 Jenkins 构建结论、测试摘要和验收证据。',
  },
  {
    id: 'system.access',
    title: '访问权限',
    route: '/system/access',
    group: 'system',
    status: 'ACTIVE',
    targetStage: 3,
    description: '查看当前访问身份和项目角色的权能。',
  },
]

export const MODULE_BY_ROUTE = new Map(MODULES.map((m) => [m.route, m]))

export function visibleModule(module: ModuleDefinition, role: string | null | undefined): boolean {
  return !module.hidden && (module.id !== 'ai.model-config' || role === 'admin')
}

export function modulesOfGroup(groupId: string, role: string | null | undefined): ModuleDefinition[] {
  return MODULES.filter((m) => m.group === groupId && visibleModule(m, role))
}

export function findModule(id: string): ModuleDefinition | undefined {
  return MODULES.find((m) => m.id === id)
}

export const STATUS_LABEL: Record<ModuleStatus, string> = {
  ACTIVE: '已开放',
  PREVIEW: '预览版',
  PLANNED: '规划中',
  DISABLED: '暂未启用',
  DEPRECATED: '已废弃',
}
