/*
 * 后端契约类型。字段取自本机 `http://127.0.0.1:8000/openapi.json`（HEAD 56e43f4）
 * 与实测响应。部分接口在 OpenAPI 中未声明响应模型（返回裸 dict），这些类型按实测
 * 响应定义，并在注释中标注来源。
 */

/* ---------- 项目与环境（P1-02） ---------- */

export interface Project {
  id: string
  organization_id: string
  name: string
  description: string | null
  status: string
  default_environment_id: string | null
  created_at: string
  updated_at: string
}

export interface Environment {
  id: string
  project_id: string
  name: string
  base_url: string
  allowed_hosts: string[]
  variables: Record<string, unknown>
  secret_refs: Record<string, unknown>
  allow_dynamic_actions: boolean
  enabled: boolean
  version: number
  created_at: string
  updated_at: string
}

export interface EnvironmentUpdate {
  base_url?: string | null
  allowed_hosts?: string[] | null
  variables?: Record<string, unknown> | null
  secret_refs?: Record<string, unknown> | null
  allow_dynamic_actions?: boolean | null
  enabled?: boolean | null
}

/* ---------- 任务（P1-02 / P1-05 / P1-07） ---------- */

export interface Approval {
  approver: string
  approved_execution_version: string
  note: string | null
  approved_at: string
}

export interface Task {
  task_id: string
  project_id: string
  environment_id: string
  environment_snapshot_id: string
  environment_version: number | null
  task_type: string
  status: string
  idempotency_key: string
  requires_approval: boolean
  attempt_count: number
  reason_code: string | null
  run_ids?: string[]
  cancel_requested?: boolean
  approval?: Approval | null
  created_at: string
  updated_at: string
}

/* ---------- API 规格与依赖（P1-03） ---------- */

export interface ApiSpec {
  id: string
  project_id: string
  source: string
  title: string
  openapi_version: string
  document_version: string
  revision: number
  digest: string
  created_at: string
}

export interface ApiSpecDetail extends ApiSpec {
  document: Record<string, unknown>
}

/** `GET /api-endpoints` 在 OpenAPI 中无响应模型；字段按实测的操作资产定义。 */
export interface ApiEndpoint {
  id: string
  api_spec_id: string
  operation_id: string
  method: string
  path: string
  summary?: string | null
  request_schema?: unknown
  response_schema?: unknown
  security?: unknown
}

export interface ApiOperationNode {
  id: string
  api_spec_id: string
  operation_id: string
  method: string
  path: string
}

export type DependencyType = 'TOKEN' | 'RESPONSE_FIELD' | 'PATH_PARAM' | 'BUSINESS'
export type DependencySource = 'OPENAPI' | 'MANUAL' | 'AI_SUGGESTED'
export type DependencyStatus = 'PROPOSED' | 'CONFIRMED' | 'REJECTED'

export interface ApiDependency {
  id: string
  project_id: string
  source_endpoint_id: string
  target_endpoint_id: string
  dependency_type: DependencyType
  mapping: Record<string, string>
  source: DependencySource
  source_ref: string | null
  status: DependencyStatus
  reviewed_by: string | null
  review_note: string | null
  reviewed_at: string | null
}

export interface ApiDependencyGraph {
  nodes: ApiOperationNode[]
  edges: ApiDependency[]
}

/* ---------- 业务流与预检（P1-04 / P1-09） ---------- */

export interface FlowStep {
  key: string
  operation_id: string
  expected_status: number
  inputs?: Record<string, unknown>
  assertions?: unknown[]
  timeout_seconds?: number | null
}

export interface Flow {
  id: string
  project_id: string
  name: string
  revision: number
  steps: FlowStep[]
  fixtures: Record<string, unknown>
  created_at: string
}

export interface PreflightIssue {
  code?: string
  message?: string
  severity?: string
  location?: string
  [k: string]: unknown
}

export type ApprovalStatus = 'UNAVAILABLE' | 'PENDING_REVIEW' | 'APPROVED' | 'REJECTED' | 'STALE'

export interface Preflight {
  id: string
  project_id: string
  flow_id: string
  environment_id: string
  environment_snapshot_id: string
  mode: string
  status: 'PASSED' | 'FAILED' | 'BLOCKED'
  issues: PreflightIssue[]
  fixture_bindings?: Record<string, unknown> | null
  ir: unknown
  script_sha256: string | null
  digest: string | null
  created_at: string
  expires_at: string
  approval_status?: ApprovalStatus
  decision?: Record<string, unknown> | null
}

/* ---------- 执行、步骤与证据（P1-05 / P1-06 / P1-07） ---------- */

export interface RunStep {
  step_id: string
  ordinal: number
  key: string
  method: string
  path: string
  status: string
  expected_status: number | null
  http_status: number | null
  assertions_total: number
  assertions_passed: number
  duration_ms: number
  reason_code: string | null
}

export interface EvidenceRef {
  id: string
  kind: string
  sha256: string
}

export interface AttachmentRef {
  id: string
  kind: string
  sha256?: string
  size_bytes?: number
  [k: string]: unknown
}

/** `GET /test-runs/{run_id}` 无响应模型；字段按实测（API 与 Web 两类运行）定义。 */
export interface TestRun {
  locator_repair?: LocatorRepair
  run_id: string
  project_id: string
  task_id: string
  attempt: number
  preflight_id: string | null
  environment_snapshot_id: string
  approval_digest: string
  status: string
  reason_code: string | null
  exit_code: number | null
  evidence_status: string
  cleanup_status: string
  side_effects: string
  started_at: string | null
  finished_at: string | null
  steps: RunStep[]
  evidence: EvidenceRef | null
  attachments?: AttachmentRef[]
  // Web 运行附带的 PRD 溯源链
  web_artifact_id?: string
  script_sha256?: string
  page_snapshot_id?: string
  case_version_id?: string
  case_revision?: number
  requirement_id?: string
  document_id?: string
  source_location?: string
}

/* ---------- 文档、需求与用例（P1-06 / P1-09） ---------- */

/** `POST/GET /documents` 无响应模型；字段按实测定义。 */
export interface DocumentSegment {
  confidence?: number
  location: string
  text: string
}

export interface RequirementClause {
  kind: string
  text: string
  location: string
}

/** `GET /documents/{id}` 无响应模型；字段按本机实测响应定义。 */
export interface DocumentOut {
  id: string
  project_id: string
  source: string
  format: string
  revision: number
  sha256: string
  segments?: DocumentSegment[]
  requirements?: RequirementOut[]
}

export interface RequirementOut {
  id: string
  text: string
  source_location: string
  review_status: string
  /** 解析时未能确定、需人工确认的点。非空时审核该需求必须提交 confirmation。 */
  unresolved?: string[]
  rules?: RequirementClause[]
  test_points?: RequirementClause[]
  cases?: CaseVersion[]
}

/**
 * `GET /test-case-versions/{id}` 无响应模型；字段按本机实测响应定义。
 * 注意后端用单个 `expected` 字符串与 `steps: string[]`，不是结构化数组。
 */
export interface CaseVersion {
  id: string
  case_id: string
  project_id: string
  requirement_id: string | null
  revision: number
  title: string
  source_location: string | null
  scenario: CaseScenario
  steps: string[]
  expected: string
  data: Record<string, unknown> | null
  review_status: string
  reviewed_by: string | null
}

/** `CaseEdit.scenario` 的后端枚举。 */
export type CaseScenario = 'CART' | 'LOGIN_REJECTED' | 'HTTP_READ'

export interface CaseDiffEntry {
  path: string
  change: string
  from?: unknown
  to?: unknown
  [k: string]: unknown
}

/* ---------- 需求覆盖（P1-09，实测结构） ---------- */

export interface CoverageCaseRun {
  id: string
  status: string
  finished_at: string | null
}

export interface CoverageCase {
  id: string
  case_id: string
  revision: number
  review_status: string
  source_location: string | null
  approved_script_ids: string[]
  latest_run: CoverageCaseRun | null
}

export interface CoverageRequirement {
  requirement_id: string
  document_id: string
  document_source: string
  document_revision: number
  source_location: string | null
  review_status: string
  cases: CoverageCase[]
  covered: boolean
  script_ready: boolean
  execution_passed: boolean
}

export interface RequirementCoverage {
  project_id: string
  document_id: string | null
  as_of: string
  summary: {
    requirements: number
    reviewed: number
    covered: number
    script_ready: number
    execution_passed: number
    coverage_ratio: number
  }
  requirements: CoverageRequirement[]
}

/* ---------- Web 自动化（P1-06） ---------- */

/** `GET /page-snapshots/{id}` 无响应模型；字段按实测定义。 */
/** `SnapshotCreate.candidates` 的值类型（OpenAPI schema `Locator`）。 */
export type LocatorStrategy = 'css' | 'label' | 'text' | 'testid' | 'role' | 'placeholder'

export interface Locator {
  strategy: LocatorStrategy
  value: string
  name?: string | null
}

/** 实测：后端返回页面控件的原始属性，没有 selector 或 role 字段。 */
export interface SnapshotElement {
  tag?: string
  id?: string
  type?: string
  label?: string
  placeholder?: string
  text?: string
}

/** 实测：候选校验结果按候选名返回匹配数、是否可用与命中的控件。 */
export interface CandidateResult {
  count: number
  verified: boolean
  element: SnapshotElement | null
}

export interface WebArtifactDetail {
  url?: string
  candidates?: Record<string, CandidateResult>
  controls?: SnapshotElement[]
  [k: string]: unknown
}

/**
 * `POST /page-snapshots`、`GET /page-snapshots/{id}`、`POST /web-scripts` 与
 * `GET /web-scripts/{id}` 共用同一个响应信封；OpenAPI 未声明响应模型，
 * 以下字段按本机实测响应定义。
 */
export interface WebArtifact {
  id: string
  project_id: string
  environment_id: string
  environment_snapshot_id: string
  case_version_id: string | null
  page_snapshot_id: string | null
  detail: WebArtifactDetail | null
  ir: Record<string, unknown> | null
  script_sha256: string | null
  digest: string | null
  expires_at: string | null
  task_id: string | null
  status: string
  reason_code: string | null
  run_ids?: string[]
  /**
   * 审批状态。本机已在 P1-07 的 `web_…` 工件上实测到取值（例如 `STALE`），
   * 但 `POST /web-scripts` 的生成仍要求环境开启 allow_dynamic_actions，
   * 未授权环境返回 403 DYNAMIC_ACTIONS_NOT_AUTHORIZED，因此仍按可选处理。
   */
  approval_status?: ApprovalStatus
  locator_check?: LocatorCheck
  locator_result?: LocatorCheckResult | null
  locator_repair?: LocatorRepair
}

export type LocatorTarget = 'submit' | 'add' | 'email' | 'password' | 'login_link'
export type LocatorCandidate = 'role' | 'testid' | 'id'

export interface LocatorIdentity {
  semantic?: string | null
  id: string
  tag: string
  type: string
  label: string
  text: string
  testid?: string
}

export interface LocatorMatch {
  count: number | null
  verified: boolean
}

export interface LocatorCheck {
  target: LocatorTarget
  configuration?: { scope: string | null; anchor: string; tag: string; role: string }
  source_script_id: string
  baseline_id: string
  baseline_control?: LocatorIdentity | null
  previous_locator: Locator
}

export interface LocatorCheckResult {
  preview?: { box: number[]; ancestors: string[]; role: string }
  status: 'HEALTHY' | 'REPAIRABLE' | 'BLOCKED'
  scope_count: number
  control_count: number
  previous: LocatorMatch
  control: LocatorIdentity | null
  candidates: Partial<Record<LocatorCandidate, LocatorMatch & { binding: Locator }>>
}

export interface LocatorRepair {
  target: LocatorTarget
  source_script_id: string
  check_id: string
  baseline_id: string
  candidate: LocatorCandidate
  previous_locator: Locator
  new_locator: Locator
}

export type PageSnapshot = WebArtifact
export type WebScript = WebArtifact

/* ---------- 套件与计划（P1-07） ---------- */

export type SuiteItemKind = 'API' | 'WEB' | 'POSTMAN'

export interface SuiteItem {
  kind: SuiteItemKind
  version_id: string
  environment_id: string
  timeout_seconds?: number | null
}

export interface TestSuite {
  id: string
  project_id: string
  name: string
  revision: number
  items: SuiteItem[]
  created_at: string
}

export interface TestPlan {
  id: string
  project_id: string
  name: string
  revision: number
  suite_ids: string[]
  failure_policy: 'STOP' | 'CONTINUE'
  max_attempts: number
  created_at: string
}

export interface ApprovalBinding {
  artifact_id: string
  digest: string
}

/**
 * `GET /plan-runs/{task_id}` 无响应模型；字段按本机实测响应定义
 * （证据 `artifacts/runs/p107-codex-20261207/planrun_<id>/report.json` 与实时接口一致）。
 * 来源在 `source`、统计在 `summary`、执行位置在 `items[].position`，都不在顶层。
 */
export interface PlanRunSource {
  kind: string
  id: string
  name?: string | null
  revision?: number | null
  suite_ids?: string[]
}

export interface PlanRunSummary {
  items: number
  item_statuses: Record<string, number>
  attempts: number
  steps: number
  evidence: number
}

export interface PlanRun {
  task_id: string
  project_id: string
  status: string
  reason_code: string | null
  cancel_requested?: boolean
  source: PlanRunSource
  manifest_sha256?: string | null
  failure_policy?: string
  max_attempts?: number
  created_at?: string | null
  finished_at?: string | null
  summary: PlanRunSummary
  items: PlanRunItem[]
}

export interface PlanRunItem {
  stage?: number
  branch?: number
  iteration?: number
  when?: string
  /** 1 起的执行位置，后端字段名是 position（不是 ordinal）。 */
  position: number
  kind: SuiteItemKind | string
  /** 套件项引用的业务流/用例版本 ID（`flow_…` / `casev_…`）。 */
  version_id: string
  environment_id: string
  timeout_seconds?: number | null
  suite_id?: string
  name?: string | null
  revision?: number | null
  /** 本次执行实际绑定的已批准工件 ID（`pre_…` / `web_…`）。 */
  artifact_id?: string | null
  approval_digest?: string | null
  script_sha256?: string | null
  environment_snapshot_id?: string | null
  environment_version?: number | null
  /** 子任务的真实 ID（`task_…`），执行中心按它查询。 */
  task_id?: string | null
  status: string
  reason_code?: string | null
  /** 每次尝试是一个完整的 TestRun。 */
  attempts?: PlanRunAttempt[]
}

export type PlanRunAttempt = TestRun

/* ---------- 公共 Fixture（P1-09） ---------- */

export interface SharedFixture {
  id: string
  project_id: string
  name: string
  revision: number
  digest: string
  review_status: string
  reviewed_by: string | null
  reviewed_at: string | null
  created_at: string
  values?: Record<string, unknown>
}
export type KnowledgeMaterialKind = 'DB_SCHEMA' | 'SCREENSHOT' | 'DEFECTS'
export type KnowledgeKind = 'DOCUMENT' | 'OPENAPI' | KnowledgeMaterialKind
export type KnowledgeVisibility = 'LOCAL' | 'PUBLIC'

export interface KnowledgeAsset {
  id: string
  source: string
  revision: number
  knowledge_id: string | null
}

export interface KnowledgeSource {
  id: string
  kind: KnowledgeKind
  asset_id: string
  source: string
  revision: number
  index_status: 'PENDING' | 'READY' | 'FAILED'
  publication_status: 'DRAFT' | 'PUBLISHED' | 'SUPERSEDED' | 'WITHDRAWN'
  visibility: KnowledgeVisibility
  chunk_count: number
  index_error: string | null
}

export interface KnowledgeChunk {
  id: string
  location: string
  content: string
}

export interface KnowledgeCitation {
  id: string
  knowledge_id: string
  asset_id: string
  kind: KnowledgeKind
  source: string
  revision: number
  location: string
  excerpt: string
}

export interface KnowledgePage<T> {
  items: T[]
  has_more: boolean
}

export type SkillKind = 'ORDER_CONSISTENCY' | 'WEB_DIAGNOSIS' | 'TEST_DESIGN' | 'LOCATOR_ANALYSIS' | 'API_TESTING'
export type SkillStatus = 'DRAFT' | 'PUBLISHED' | 'SUPERSEDED' | 'WITHDRAWN'
export type SkillVisibility = 'LOCAL' | 'PUBLIC'

export interface SkillTemplate {
  kind: SkillKind
  title: string
  checks: { id: string; label: string }[]
}

export interface SkillDraft {
  key: string
  kind: SkillKind
  title: string
  checks: string[]
  knowledge_id: string | null
}

export interface SkillCheck {
  id: string
  label: string
  passed: boolean
}

export interface SkillVersion extends SkillDraft {
  id: string
  revision: number
  digest: string
  status: SkillStatus
  visibility: SkillVisibility
  validation: null | {
    passed: boolean
    missing: string[]
    cases: {
      name: string
      expected: boolean
      actual: boolean
      passed: boolean
      checks: SkillCheck[]
    }[]
  }
}

export interface SkillDiagnosis {
  failed_step: string
  reason_code: string
  evidence_sha256: string | null
  observed_facts: string
  possible_causes: string
}

export interface SkillUse {
  id: string
  skill_version_id: string
  target_id: string
  target_kind: 'FLOW' | 'WEB_RUN' | 'CASE' | 'LOCATOR_CHECK' | 'PREFLIGHT'
  result: { passed: boolean; checks: SkillCheck[]; evidence?: Record<string, unknown> }
  diagnosis: SkillDiagnosis | null
  created_at: string
}
export type EvaluationCount = { passed: number; total: number }

export type EvaluationSummary = {
  id: string
  session: string
  created_at: string
  digest: string
  dataset: string
  rule_version: string
  revision: string
  environment: string
  harness: string | null
  model: string | null
  prompt_version: string | null
  task: EvaluationCount
  gate_failed: boolean
}

export type EvaluationValue = string | number | boolean | null

export type QualityFilters = {
  start: string
  end: string
  grain: 'day' | 'week'
  channel: 'all' | 'api' | 'web'
}

export type QualityCounts = {
  total: number; passed: number; failed: number; timeout: number; cancelled: number
  retries: number; eligible: number; pass_rate: number | null
}

export type QualityCoverage = {
  requirements: number; reviewed: number; covered: number; script_ready: number; execution_passed: number
  coverage_ratio: number | null
}

export type QualitySnapshot = { id: string; created_at: string; summary: QualityCoverage }
export type QualitySnapshotDetail = QualitySnapshot & {
  requirements: {
    requirement_id: string; document_source: string; document_revision: number; source_location: string
    review_status: string; covered: boolean; script_ready: boolean; execution_passed: boolean
  }[]
}

export type QualityReport = {
  total: QualityCounts
  periods: (QualityCounts & {
    start: string; end: string; coverage: QualitySnapshot | null; repeat_groups: number; inconsistent_groups: number
  })[]
  failure_groups: { reason: string; total: number }[]
  stability: {
    comparable: number; inconsistent: number
    examples: {
      kind: 'web' | 'api'; version_id: string; environment_id: string; environment_version: number
      observations: number; examples: Record<string, string>
    }[]
  }
  coverage: { current: QualityCoverage; snapshots: QualitySnapshot[] }
  evaluations: {
    id: string; created_at: string; session: string; dataset: string; prompt_version: string | null
    model: string | null; rule_version: string; baseline_id: string | null; comparable: number
    passed: number; regressed: number; improved: number; gate_failed: boolean
  }[]
  model_cost: (ModelCostSummary & { periods: ({ start: string; end: string } & ModelCostSummary)[] }) | null
}

export type QualityFailures = {
  items: { task_id: string; run_id: string | null; status: string; finished_at: string; step: string | null }[]
  has_more: boolean
}

export type EvaluationDetail = EvaluationSummary & {
  cost: (ModelCostSummary & { samples: Record<string, ModelCostSummary> }) | null
  metrics: Record<string, EvaluationCount>
  latency_seconds: number | null
  latency_samples: number
  rows: {
    key: string
    title: string
    passed: boolean
    checks: { key: string; label: string; actual: EvaluationValue; expected: EvaluationValue; passed: boolean }[]
    proof: Record<string, string>
    run_id: string | null
    source_project_id: string | null
    source_available: boolean
    elapsed_seconds: number | null
  }[]
  comparison?: {
    baseline: EvaluationSummary
    comparable: number
    changes: Record<string, 'NEW' | 'REGRESSED' | 'UNCHANGED' | 'IMPROVED'>
  }
}

export type ModelAmount = { kind: 'BILLED' | 'ESTIMATE' | 'FIXTURE'; currency: string; amount: string; calls: number }
export type ModelCostSummary = { calls: number; uncollected: number; amounts: ModelAmount[] }
export type ModelCall = {
  id: string; provider: string; model: string; reference: string; observed_at: string
  task_id: string | null; evaluation_id: string | null; sample_key: string | null
  usage: { uncached_input: number; cached_input: number; cache_write: number; output: number; evidence_sha256: string }
  estimate: { currency: string; amount: string; rate: { source: string } } | null
  bill: { kind: 'PROVIDER' | 'FIXTURE'; currency: string; amount: string; receipt_line: string; evidence_sha256: string } | null
}
