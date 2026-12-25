/*
 * 领域服务层：把后端 REST 契约按业务域收口，页面组件只调用这里的函数。
 * 每个函数的路径、必填查询参数和请求头都与本机 OpenAPI 一致。
 * 写操作必须带项目上下文（project_id），归属不符时后端返回 403 PROJECT_SCOPE_MISMATCH。
 */

import { buildPath, newIdempotencyKey, request, requestWithStatus, type Page } from './client'
import type {
  ApiDependency,
  ApiDependencyGraph,
  ApiEndpoint,
  ApiSpec,
  ApiSpecDetail,
  ApprovalBinding,
  CaseDiffEntry,
  CaseScenario,
  CaseVersion,
  DependencyType,
  DocumentOut,
  Environment,
  EnvironmentUpdate,
  EvaluationDetail,
  ModelCall,
  EvaluationSummary,
  Flow,
  FlowStep,
  KnowledgeAsset,
  KnowledgeChunk,
  KnowledgeCitation,
  KnowledgeKind,
  KnowledgeMaterialKind,
  KnowledgePage,
  KnowledgeSource,
  KnowledgeVisibility,
  Locator,
  LocatorCandidate,
  LocatorTarget,
  PageSnapshot,
  PlanRun,
  Preflight,
  Project,
  QualityFailures,
  QualityFilters,
  QualityReport,
  QualitySnapshot,
  QualitySnapshotDetail,
  RequirementCoverage,
  SharedFixture,
  SkillDiagnosis,
  SkillDraft,
  SkillTemplate,
  SkillUse,
  SkillVersion,
  SkillVisibility,
  SuiteItem,
  SuiteItemKind,
  Task,
  TestPlan,
  TestRun,
  TestSuite,
  WebScript,
} from './types'

export const skills = {
  templates: () => request<{ items: SkillTemplate[] }>('/skills/templates'),
  versions: (projectId: string, page: number) =>
    request<KnowledgePage<SkillVersion>>('/skills/versions', {
      query: { project_id: projectId, page },
    }),
  detail: (projectId: string, versionId: string, page: number) =>
    request<SkillVersion & { usages: SkillUse[]; has_more: boolean }>('/skills/versions/' + versionId, {
      query: { project_id: projectId, page },
    }),
  create: (projectId: string, draft: SkillDraft) =>
    request<SkillVersion>('/skills/versions', {
      method: 'POST', body: { ...draft, project_id: projectId },
    }),
  validate: (projectId: string, versionId: string) =>
    request<SkillVersion>('/skills/versions/' + versionId + '/validate', {
      method: 'POST', query: { project_id: projectId },
    }),
  review: (
    projectId: string, versionId: string, action: 'PUBLISH' | 'WITHDRAW',
    visibility: SkillVisibility, confirmPublic: boolean,
  ) => request<SkillVersion>('/skills/versions/' + versionId + '/review', {
    method: 'POST', query: { project_id: projectId },
    body: { action, visibility, confirm_public: confirmPublic },
  }),
  use: (
    projectId: string, versionId: string, targetId: string, diagnosis: SkillDiagnosis | null,
  ) => request<SkillUse>('/skills/versions/' + versionId + '/uses', {
    method: 'POST', query: { project_id: projectId },
    body: { target_id: targetId, diagnosis },
  }),
}

export const knowledge = {
  import: (projectId: string, kind: KnowledgeMaterialKind, source: string, payload: unknown) =>
    request<KnowledgeSource>('/knowledge/materials', { method: 'POST', query: { project_id: projectId },
      body: { kind, source, payload } }),
  originalHref: (projectId: string, assetId: string, image = false) =>
    buildPath('/knowledge/materials/' + assetId + (image ? '/image' : ''), { project_id: projectId }),
  original: (projectId: string, assetId: string) =>
    request<{ payload: { width?: number; height?: number } }>('/knowledge/materials/' + assetId, {
      query: { project_id: projectId },
    }),
  assets: (projectId: string, kind: KnowledgeKind, page: number) =>
    request<KnowledgePage<KnowledgeAsset>>('/knowledge/assets', {
      query: { project_id: projectId, kind, page },
    }),
  sources: (projectId: string, page: number) =>
    request<KnowledgePage<KnowledgeSource>>('/knowledge/sources', {
      query: { project_id: projectId, page },
    }),
  index: (projectId: string, kind: KnowledgeKind, assetId: string) =>
    request<KnowledgeSource>('/knowledge/sources', {
      method: 'POST', body: { project_id: projectId, kind, asset_id: assetId },
    }),
  detail: (projectId: string, sourceId: string) =>
    request<KnowledgeSource & { chunks: KnowledgeChunk[] }>(`/knowledge/sources/${sourceId}`, {
      query: { project_id: projectId },
    }),
  review: (
    projectId: string, sourceId: string, action: 'PUBLISH' | 'WITHDRAW',
    visibility: KnowledgeVisibility, confirmPublic: boolean,
  ) => request<KnowledgeSource>(`/knowledge/sources/${sourceId}/review`, {
    method: 'POST', query: { project_id: projectId },
    body: { action, visibility, confirm_public: confirmPublic },
  }),
  search: (projectId: string, query: string, signal: AbortSignal) =>
    request<{ status: 'FOUND' | 'NO_EVIDENCE'; items: KnowledgeCitation[] }>('/knowledge/search', {
      method: 'POST', body: { project_id: projectId, query }, signal,
    }),
}

/* ---------- 项目与环境 ---------- */

export const projects = {
  list: (page = 1, pageSize = 50) =>
    request<Page<Project>>('/projects', { query: { page, page_size: pageSize } }),

  get: (projectId: string) => request<Project>(`/projects/${projectId}`),

  create: (body: { name: string; description?: string | null; organization_id?: string }) =>
    request<Project>('/projects', { method: 'POST', body }),
}

export const environments = {
  list: (projectId: string, page = 1, pageSize = 50) =>
    request<Page<Environment>>(`/projects/${projectId}/environments`, {
      query: { page, page_size: pageSize },
    }),

  get: (environmentId: string, projectId?: string) =>
    request<Environment>(`/environments/${environmentId}`, {
      query: projectId ? { project_id: projectId } : undefined,
    }),

  create: (
    projectId: string,
    body: {
      name: string
      base_url: string
      allowed_hosts?: string[]
      variables?: Record<string, unknown>
      secret_refs?: Record<string, unknown>
      allow_dynamic_actions?: boolean
      enabled?: boolean
    },
  ) => request<Environment>(`/projects/${projectId}/environments`, { method: 'POST', body }),

  /** project_id 是必填查询参数，归属校验在后端。 */
  update: (environmentId: string, projectId: string, body: EnvironmentUpdate) =>
    request<Environment>(`/environments/${environmentId}`, {
      method: 'PATCH',
      query: { project_id: projectId },
      body,
    }),
}

/* ---------- 任务 ---------- */

export const tasks = {
  list: (params: {
    projectId?: string
    status?: string
    taskType?: string
    page?: number
    pageSize?: number
  }) =>
    request<Page<Task>>('/tasks', {
      query: {
        project_id: params.projectId,
        status: params.status,
        task_type: params.taskType,
        page: params.page ?? 1,
        page_size: params.pageSize ?? 25,
      },
    }),

  get: (taskId: string, projectId?: string) =>
    request<Task>(`/tasks/${taskId}`, {
      query: projectId ? { project_id: projectId } : undefined,
    }),

  /** 首次提交 202，同键同请求重复提交 200；同键异请求 409 IDEMPOTENCY_CONFLICT。 */
  create: (
    body: {
      project_id: string
      environment_id: string
      task_type: string
      payload?: Record<string, unknown>
    },
    idempotencyKey = newIdempotencyKey('task'),
  ) =>
    requestWithStatus<Task>('/tasks', {
      method: 'POST',
      body,
      headers: { 'Idempotency-Key': idempotencyKey },
    }),

  approve: (
    taskId: string,
    projectId: string,
    body: { approver: string; approved_execution_version: string; note?: string | null },
  ) =>
    request<Task>(`/tasks/${taskId}/approve`, {
      method: 'POST',
      query: { project_id: projectId },
      body,
    }),

  cancel: (taskId: string, projectId: string) =>
    request<Task>(`/tasks/${taskId}/cancel`, {
      method: 'POST',
      query: { project_id: projectId },
    }),

  /** 仅适用于已确认清理、未尝试启动的基础设施失败。 */
  retry: (taskId: string, projectId: string) =>
    request<Task>(`/tasks/${taskId}/retry`, {
      method: 'POST',
      query: { project_id: projectId },
    }),
}

/* ---------- API 规格、接口资产与依赖 ---------- */

export const apiSpecs = {
  list: (projectId: string, page = 1, pageSize = 25) =>
    request<Page<ApiSpec>>('/api-specs', {
      query: { project_id: projectId, page, page_size: pageSize },
    }),

  get: (specId: string, projectId: string) =>
    request<ApiSpecDetail>(`/api-specs/${specId}`, { query: { project_id: projectId } }),

  /** 新建返回 201，等价文档复用返回 200。 */
  import: (body: {
    project_id: string
    source: string
    format: 'json' | 'yaml'
    content: string
  }) => requestWithStatus<ApiSpec>('/api-specs', { method: 'POST', body }),
}

export const apiEndpoints = {
  list: (projectId: string, apiSpecId: string) =>
    request<ApiEndpoint[]>('/api-endpoints', {
      query: { project_id: projectId, api_spec_id: apiSpecId },
    }),
}

export const apiDependencies = {
  graph: (projectId: string) =>
    request<ApiDependencyGraph>('/api-dependencies/graph', { query: { project_id: projectId } }),

  propose: (body: {
    project_id: string
    source_endpoint_id: string
    target_endpoint_id: string
    dependency_type: DependencyType
    mapping: Record<string, string>
    source_ref?: string | null
  }) => request<ApiDependency>('/api-dependencies', { method: 'POST', body }),

  /** 确认会检查循环依赖；审核结果写审计记录。 */
  review: (
    dependencyId: string,
    projectId: string,
    body: { decision: 'CONFIRMED' | 'REJECTED'; note?: string | null },
  ) =>
    request<ApiDependency>(`/api-dependencies/${dependencyId}/review`, {
      method: 'POST',
      query: { project_id: projectId },
      body,
    }),
}

/* ---------- 业务流与预检 ---------- */

export const flows = {
  get: (flowId: string, projectId: string) =>
    request<Flow>(`/api-business-flows/${flowId}`, { query: { project_id: projectId } }),

  create: (body: {
    project_id: string
    name: string
    steps: FlowStep[]
    fixtures?: Record<string, unknown>
  }) => request<Flow>('/api-business-flows', { method: 'POST', body }),
}

export const preflights = {
  get: (preflightId: string, projectId: string) =>
    request<Preflight>(`/preflight-runs/${preflightId}`, { query: { project_id: projectId } }),

  /** CONNECTIVITY 模式必须显式传 authorize_connectivity: true。 */
  create: (body: {
    project_id: string
    flow_id: string
    environment_id: string
    mode?: 'STATIC' | 'CONNECTIVITY'
    authorize_connectivity?: boolean
    fixture_bindings?: Record<string, { version_id: string; key: string }>
  }) => request<Preflight>('/preflight-runs', { method: 'POST', body }),

  script: (preflightId: string, projectId: string) =>
    request<string>(`/preflight-runs/${preflightId}/script`, {
      query: { project_id: projectId },
      asText: true,
    }),

  /** 必须提交该预检当前的 digest；摘要变更或超过 30 分钟有效期后失效。 */
  review: (
    preflightId: string,
    projectId: string,
    body: { decision: 'APPROVE' | 'REJECT'; digest: string; note?: string | null },
  ) =>
    request<Preflight>(`/preflight-runs/${preflightId}/review`, {
      method: 'POST',
      query: { project_id: projectId },
      body,
    }),
}

/* ---------- 执行与证据 ---------- */

export const testRuns = {
  get: (runId: string, projectId: string) =>
    request<TestRun>(`/test-runs/${runId}`, { query: { project_id: projectId } }),

  evidence: (runId: string, evidenceId: string, projectId: string) =>
    request<unknown>(`/test-runs/${runId}/evidence/${evidenceId}`, {
      query: { project_id: projectId },
    }),

  attachmentPath: (runId: string, attachmentId: string, projectId: string) =>
    `/api/v1/test-runs/${runId}/attachments/${attachmentId}?project_id=${encodeURIComponent(projectId)}`,

  timeline: (runId: string, attachmentId: string, projectId: string) =>
    request<{ total: number; sha256: string; events: { operation: string; offset_ms: number; duration_ms: number | null }[] }>(
      `/test-runs/${runId}/attachments/${attachmentId}/timeline`, { query: { project_id: projectId } },
    ),

  /** 按已批准的预检创建真实运行。首次 202。 */
  create: (
    body: { project_id: string; preflight_id: string; digest: string; timeout_seconds?: number },
    idempotencyKey = newIdempotencyKey('run'),
  ) =>
    requestWithStatus<Task>('/test-runs', {
      method: 'POST',
      body,
      headers: { 'Idempotency-Key': idempotencyKey },
    }),
}

/* ---------- 文档、需求与用例 ---------- */

export const documents = {
  get: (documentId: string, projectId: string) =>
    request<DocumentOut>(`/documents/${documentId}`, { query: { project_id: projectId } }),

  originalPath: (documentId: string, projectId: string) =>
    `/api/v1/documents/${documentId}/original?project_id=${encodeURIComponent(projectId)}`,

  /** Markdown/TXT 传文本；文本型 PDF/DOCX 传 Base64。上限 512 KiB。 */
  import: (body: { project_id: string; source: string; format: string; content: string }) =>
    requestWithStatus<DocumentOut>('/documents', { method: 'POST', body }),
}

export const requirements = {
  /** 后端 RequirementReview 只接受 confirmation（additionalProperties=false）。 */
  review: (requirementId: string, projectId: string, body: { confirmation?: string | null }) =>
    request<unknown>(`/requirements/${requirementId}/review`, {
      method: 'POST',
      query: { project_id: projectId },
      body,
    }),
}

export const testCases = {
  get: (caseId: string, projectId: string) =>
    request<CaseVersion>(`/test-case-versions/${caseId}`, { query: { project_id: projectId } }),

  /** PATCH 会创建新版本（201）。字段按后端 CaseEdit，全部必填（data 可选）。 */
  edit: (
    caseId: string,
    projectId: string,
    body: {
      title: string
      scenario: CaseScenario
      expected: string
      steps: string[]
      data?: Record<string, unknown>
    },
  ) =>
    request<CaseVersion>(`/test-case-versions/${caseId}`, {
      method: 'PATCH',
      query: { project_id: projectId },
      body,
    }),

  /** 后端 CaseReview 只接受 decision 与 confirmation，没有 note。 */
  review: (
    caseId: string,
    projectId: string,
    body: { decision: 'APPROVED' | 'REJECTED'; confirmation?: string | null },
  ) =>
    request<CaseVersion>(`/test-case-versions/${caseId}/review`, {
      method: 'POST',
      query: { project_id: projectId },
      body,
    }),

  diff: (versionId: string, projectId: string, compareTo: string) =>
    request<{ entries?: CaseDiffEntry[]; [k: string]: unknown }>(
      `/test-case-versions/${versionId}/diff`,
      { query: { project_id: projectId, compare_to: compareTo } },
    ),
}

export const coverage = {
  get: (projectId: string, documentId?: string) =>
    request<RequirementCoverage>('/requirement-coverage', {
      query: { project_id: projectId, document_id: documentId },
    }),
}

/* ---------- Web 自动化 ---------- */

export const snapshots = {
  get: (snapshotId: string, projectId: string) =>
    request<PageSnapshot>(`/page-snapshots/${snapshotId}`, { query: { project_id: projectId } }),

  /**
   * 异步任务，返回 202；用返回的 id 轮询。
   * candidates 是「候选名 → Locator」的对象，最多 10 项；后端不接受 url 字段。
   */
  create: (body: {
    project_id: string
    environment_id: string
    candidates?: Record<string, Locator>
  }) => requestWithStatus<PageSnapshot>('/page-snapshots', { method: 'POST', body }),
}

export const webScripts = {
  get: (scriptId: string, projectId: string) =>
    request<WebScript>(`/web-scripts/${scriptId}`, { query: { project_id: projectId } }),

  create: (body: { project_id: string; case_version_id: string; page_snapshot_id: string }) =>
    request<WebScript>('/web-scripts', { method: 'POST', body }),

  checkLocator: (scriptId: string, projectId: string, target: LocatorTarget, baselineId?: string,
    scope?: string, anchor?: string) =>
    request<PageSnapshot>('/web-scripts/' + scriptId + '/locator-checks', {
      method: 'POST', query: { project_id: projectId },
      body: { target, baseline_id: baselineId || null, scope: scope || null, anchor: anchor || null },
    }),

  repairLocator: (scriptId: string, projectId: string, checkId: string, candidate: LocatorCandidate) =>
    request<WebScript>('/web-scripts/' + scriptId + '/locator-repairs', {
      method: 'POST', query: { project_id: projectId },
      body: { check_id: checkId, candidate, confirmed: true },
    }),
  script: (scriptId: string, projectId: string) =>
    request<string>(`/web-scripts/${scriptId}/script`, {
      query: { project_id: projectId },
      asText: true,
    }),

  review: (
    scriptId: string,
    projectId: string,
    body: { decision: 'APPROVE' | 'REJECT'; digest: string; note?: string | null },
  ) =>
    request<WebScript>(`/web-scripts/${scriptId}/review`, {
      method: 'POST',
      query: { project_id: projectId },
      body,
    }),

  run: (
    scriptId: string,
    projectId: string,
    body: { digest: string; timeout_seconds?: number },
    idempotencyKey = newIdempotencyKey('webrun'),
  ) =>
    requestWithStatus<Task>(`/web-scripts/${scriptId}/runs`, {
      method: 'POST',
      query: { project_id: projectId },
      body,
      headers: { 'Idempotency-Key': idempotencyKey },
    }),
}

/* ---------- 套件、计划与计划执行 ---------- */

export const suites = {
  list: (projectId: string, page = 1, pageSize = 25) =>
    request<Page<TestSuite>>('/test-suites', {
      query: { project_id: projectId, page, page_size: pageSize },
    }),

  get: (suiteId: string, projectId: string) =>
    request<TestSuite>(`/test-suites/${suiteId}`, { query: { project_id: projectId } }),

  create: (body: { project_id: string; name: string; items: SuiteItem[] }) =>
    request<TestSuite>('/test-suites', { method: 'POST', body }),
}

export const plans = {
  list: (projectId: string, page = 1, pageSize = 25) =>
    request<Page<TestPlan>>('/test-plans', {
      query: { project_id: projectId, page, page_size: pageSize },
    }),

  get: (planId: string, projectId: string) =>
    request<TestPlan>(`/test-plans/${planId}`, { query: { project_id: projectId } }),

  create: (body: {
    project_id: string
    name: string
    suite_ids: string[]
    failure_policy?: 'STOP' | 'CONTINUE'
    max_attempts?: number
  }) => request<TestPlan>('/test-plans', { method: 'POST', body }),
}

export const planRuns = {
  get: (taskId: string, projectId: string) =>
    request<PlanRun>(`/plan-runs/${taskId}`, { query: { project_id: projectId } }),

  /** API 和 Web 审批提交后即占用。允许计划复用的集合按冻结编号绑定。 */
  create: (
    body: {
      project_id: string
      source_kind: 'PLAN' | 'SUITE' | 'SINGLE'
      source_id?: string | null
      item?: { kind: SuiteItemKind; version_id: string; environment_id: string } | null
      bindings: ApprovalBinding[]
      stages?: { width: number; repeat: number; when: 'ALWAYS' | 'SUCCESS' | 'FAILURE' }[]
    },
    idempotencyKey = newIdempotencyKey('planrun'),
  ) =>
    requestWithStatus<PlanRun>('/plan-runs', {
      method: 'POST',
      body,
      headers: { 'Idempotency-Key': idempotencyKey },
    }),

  cancel: (taskId: string, projectId: string) =>
    request<PlanRun>(`/plan-runs/${taskId}/cancel`, {
      method: 'POST',
      query: { project_id: projectId },
    }),
}

/* ---------- 公共 Fixture ---------- */

export const fixtures = {
  list: (projectId: string, page = 1, pageSize = 25) =>
    request<Page<SharedFixture>>('/shared-fixtures', {
      query: { project_id: projectId, page, page_size: pageSize },
    }),

  get: (versionId: string, projectId: string) =>
    request<SharedFixture>(`/shared-fixtures/${versionId}`, { query: { project_id: projectId } }),

  create: (body: { project_id: string; name: string; values: Record<string, unknown> }) =>
    request<SharedFixture>('/shared-fixtures', { method: 'POST', body }),

  review: (
    versionId: string,
    projectId: string,
    body: { decision: 'APPROVE' | 'REJECT'; digest: string; note?: string | null },
  ) =>
    request<SharedFixture>(`/shared-fixtures/${versionId}/review`, {
      method: 'POST',
      query: { project_id: projectId },
      body,
    }),
}

/* ---------- 系统 ---------- */

export const system = {
  health: () => fetch('/healthz').then((r) => ({ ok: r.ok, status: r.status })),
  ready: () => fetch('/readyz').then((r) => ({ ok: r.ok, status: r.status })),
  openapi: () => fetch('/openapi.json').then((r) => r.json() as Promise<Record<string, unknown>>),
}
export const evaluation = {
  list: (projectId: string, page: number) =>
    request<{ items: EvaluationSummary[]; has_more: boolean }>('/agent-evaluations', {
      query: { project_id: projectId, page },
    }),
  import: (projectId: string, body: unknown) =>
    request<EvaluationSummary>('/agent-evaluations', {
      method: 'POST', query: { project_id: projectId }, body,
    }),
  detail: (projectId: string, id: string, baselineId: string | null) =>
    request<EvaluationDetail>('/agent-evaluations/' + id, {
      query: { project_id: projectId, baseline_id: baselineId },
    }),
  evidenceHref: (projectId: string, id: string, sample: string) =>
    buildPath('/agent-evaluations/' + id + '/samples/' + sample, { project_id: projectId }),
}

export const qualityTrends = {
  report: (projectId: string, filters: QualityFilters) => request<QualityReport>('/quality-trends', {
    query: { project_id: projectId, ...filters },
  }),
  failures: (projectId: string, { start, end, channel }: QualityFilters, reason: string, page: number) =>
    request<QualityFailures>('/quality-trends/failures', {
      query: { project_id: projectId, start, end, channel, reason, page },
    }),
  capture: (projectId: string) => request<QualitySnapshot>('/quality-trends/coverage-snapshots', {
    method: 'POST', query: { project_id: projectId },
  }),
  snapshot: (projectId: string, id: string) =>
    request<QualitySnapshotDetail>('/quality-trends/coverage-snapshots/' + id, {
      query: { project_id: projectId },
    }),
}

export const modelCalls = {
  list: (projectId: string, page: number) => request<{ items: ModelCall[]; has_more: boolean }>('/model-calls', {
    query: { project_id: projectId, page },
  }),
  import: (projectId: string, body: unknown) => request<ModelCall>('/model-calls', {
    method: 'POST', query: { project_id: projectId }, body,
  }),
  reconcile: (projectId: string, id: string, body: unknown) => request<ModelCall>('/model-calls/' + id + '/bill', {
    method: 'POST', query: { project_id: projectId }, body,
  }),
}
