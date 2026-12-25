/*
 * API 业务流、预检与审批。
 * POST/GET /api-business-flows、POST/GET /preflight-runs、
 * GET /preflight-runs/{id}/script、POST /preflight-runs/{id}/review、POST /test-runs
 *
 * 后端对业务流与预检只提供按 ID 查询，没有列表接口，所以本页用 ID 查询面板驱动，
 * 并把本次会话内创建或查看过的 ID 作为书签。
 */

import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { AlertTriangle, Play, Plus, RefreshCw, ShieldCheck } from 'lucide-react'
import { flows as flowApi, preflights as preflightApi, testRuns } from '../api/services'
import type { Flow, Preflight } from '../api/types'
import { errorText, newIdempotencyKey } from '../api/client'
import { useExpired } from '../app/clock'
import { findModule } from '../app/modules'
import { useRecentIds } from '../app/recent'
import { useUi } from '../app/store'
import { useEnvironmentsQuery } from '../shell/ContextPickers'
import { Modal } from '../components/Overlay'
import {
  CheckboxField,
  JsonField,
  SelectField,
  TextAreaField,
  TextField,
  isValidJson,
  parseJsonOr,
} from '../components/Form'
import { LookupPanel } from '../components/LookupPanel'
import {
  Card,
  CodeBlock,
  DefList,
  IdChip,
  JsonBlock,
  PageHeader,
  Timestamp,
} from '../components/Primitives'
import { EmptyState, ErrorState, GapNotice, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/Toast'
import { RequireProject } from './Shared'

const MODULE = findModule('api.flows')!

const EXAMPLE_STEPS = `[
  {
    "key": "login",
    "operation_id": "<操作资产 ID>",
    "expected_status": 200
  }
]`

export function ApiFlowsPage() {
  return (
    <>
      <PageHeader module={MODULE} />
      <RequireProject>{({ projectId }) => <Body projectId={projectId} />}</RequireProject>
    </>
  )
}

function Body({ projectId }: { projectId: string }) {
  const toast = useToast()
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [newFlowOpen, setNewFlowOpen] = useState(false)
  const [newPreflightOpen, setNewPreflightOpen] = useState(false)
  const [reviewOpen, setReviewOpen] = useState(false)
  const [runOpen, setRunOpen] = useState(false)

  const flowId = params.get('flow')
  const preflightId = params.get('preflight')

  const recentFlows = useRecentIds('flows', projectId)
  const recentPreflights = useRecentIds('preflights', projectId)

  const flowQuery = useQuery({
    queryKey: ['flow', flowId, projectId],
    queryFn: () => flowApi.get(flowId!, projectId),
    enabled: Boolean(flowId),
  })

  const preflightQuery = useQuery({
    queryKey: ['preflight', preflightId, projectId],
    queryFn: () => preflightApi.get(preflightId!, projectId),
    enabled: Boolean(preflightId),
  })

  const scriptQuery = useQuery({
    queryKey: ['preflight-script', preflightId, projectId],
    queryFn: () => preflightApi.script(preflightId!, projectId),
    enabled: Boolean(preflightId) && preflightQuery.data?.status === 'PASSED',
  })

  // 查询成功后记入书签（只存 ID，内容每次重新查询）。
  useEffect(() => {
    if (flowQuery.data) recentFlows.remember(flowQuery.data.id)
  }, [flowQuery.data, recentFlows])

  useEffect(() => {
    if (preflightQuery.data) recentPreflights.remember(preflightQuery.data.id)
  }, [preflightQuery.data, recentPreflights])

  const createFlow = useMutation({
    mutationFn: (body: Parameters<typeof flowApi.create>[0]) => flowApi.create(body),
    onSuccess: (f) => {
      toast.success(`业务流已创建：${f.name} r${f.revision}`)
      setNewFlowOpen(false)
      setParams({ flow: f.id })
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const createPreflight = useMutation({
    mutationFn: (body: Parameters<typeof preflightApi.create>[0]) => preflightApi.create(body),
    onSuccess: (p) => {
      toast.success(`预检已完成：${p.status}`)
      setNewPreflightOpen(false)
      setParams({ flow: p.flow_id, preflight: p.id })
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const review = useMutation({
    mutationFn: (vars: { decision: 'APPROVE' | 'REJECT'; digest: string; note: string | null }) =>
      preflightApi.review(preflightId!, projectId, vars),
    onSuccess: (p) => {
      toast.success(
        p.approval_status === 'APPROVED' ? '预检已批准，可以创建真实运行' : '预检已驳回',
      )
      void qc.invalidateQueries({ queryKey: ['preflight', preflightId] })
      setReviewOpen(false)
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const createRun = useMutation({
    mutationFn: (vars: { digest: string; timeoutSeconds?: number; key: string }) =>
      testRuns.create(
        {
          project_id: projectId,
          preflight_id: preflightId!,
          digest: vars.digest,
          ...(vars.timeoutSeconds ? { timeout_seconds: vars.timeoutSeconds } : {}),
        },
        vars.key,
      ),
    onSuccess: ({ status, data }) => {
      toast.success(
        status === 202
          ? `任务已创建：${data.task_id}`
          : `同一幂等键已存在任务：${data.task_id}`,
      )
      void qc.invalidateQueries({ queryKey: ['tasks'] })
      setRunOpen(false)
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const preflight = preflightQuery.data
  const expired = useExpired(preflight?.expires_at)
  const canReview =
    preflight?.status === 'PASSED' &&
    !expired &&
    Boolean(preflight.digest) &&
    (preflight.approval_status === 'PENDING_REVIEW' || preflight.approval_status === undefined)
  const canRun = preflight?.approval_status === 'APPROVED' && Boolean(preflight.digest) && !expired

  return (
    <>
      <GapNotice items={MODULE.restGaps ?? []} />

      <div className="grid grid--half">
        <LookupPanel
          kind="flows"
          projectId={projectId}
          label="API 业务流"
          placeholder="flow_…"
          hint="按业务流版本 ID 查询。同名创建会生成新版本。"
          activeId={flowId}
          onPick={(id) => setParams({ flow: id, ...(preflightId ? { preflight: preflightId } : {}) })}
        >
          <button
            type="button"
            className="btn btn--sm btn--primary"
            onClick={() => setNewFlowOpen(true)}
          >
            <Plus size={13} aria-hidden /> 新建业务流
          </button>
        </LookupPanel>

        <LookupPanel
          kind="preflights"
          projectId={projectId}
          label="预检记录"
          placeholder="预检 ID"
          hint="预检有效期为 30 分钟；流程、环境或值变化后需重新预检。"
          activeId={preflightId}
          onPick={(id) => setParams({ ...(flowId ? { flow: flowId } : {}), preflight: id })}
        >
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={!flowId}
            title={!flowId ? '先选择一个业务流' : undefined}
            onClick={() => setNewPreflightOpen(true)}
          >
            <Plus size={13} aria-hidden /> 发起预检
          </button>
        </LookupPanel>
      </div>

      {/* 业务流详情 */}
      {flowId ? (
        <Card
          title="业务流版本"
          hint="步骤按顺序执行，变量来源与断言在步骤内显式声明。"
          actions={
            <button type="button" className="btn btn--sm" onClick={() => void flowQuery.refetch()}>
              <RefreshCw size={13} aria-hidden /> 刷新
            </button>
          }
        >
          {flowQuery.error ? (
            <ErrorState error={flowQuery.error} onRetry={() => void flowQuery.refetch()} />
          ) : flowQuery.isPending ? (
            <SkeletonRows rows={5} />
          ) : flowQuery.data ? (
            <FlowDetail flow={flowQuery.data} />
          ) : (
            <EmptyState title="未找到业务流" />
          )}
        </Card>
      ) : null}

      {/* 预检详情 */}
      {preflightId ? (
        <Card
          title="预检与审批"
          hint="默认 STATIC 只做离线检查；CONNECTIVITY 仅访问授权环境的 /openapi.json，不带应用凭证。"
          actions={
            <>
              <button
                type="button"
                className="btn btn--sm"
                onClick={() => void preflightQuery.refetch()}
              >
                <RefreshCw size={13} aria-hidden /> 刷新
              </button>
              <button
                type="button"
                className="btn btn--sm"
                disabled={!canReview}
                title={
                  canReview
                    ? undefined
                    : expired
                      ? '该预检已超过 30 分钟有效期，需重新发起'
                      : '只有通过且待审核的预检可以审批'
                }
                onClick={() => setReviewOpen(true)}
              >
                <ShieldCheck size={13} aria-hidden /> 审核脚本
              </button>
              <button
                type="button"
                className="btn btn--sm btn--primary"
                disabled={!canRun}
                title={canRun ? undefined : '需要先通过人工审批'}
                onClick={() => setRunOpen(true)}
              >
                <Play size={13} aria-hidden /> 创建真实运行
              </button>
            </>
          }
        >
          {preflightQuery.error ? (
            <ErrorState
              error={preflightQuery.error}
              onRetry={() => void preflightQuery.refetch()}
            />
          ) : preflightQuery.isPending ? (
            <SkeletonRows rows={6} />
          ) : preflight ? (
            <div className="stack">
              {expired ? (
                <div
                  className="row"
                  style={{
                    gap: 'var(--sp-2)',
                    padding: 'var(--sp-3)',
                    borderRadius: 'var(--radius-control)',
                    background: 'var(--status-warning-soft)',
                    color: 'var(--status-warning)',
                  }}
                  role="status"
                >
                  <AlertTriangle size={14} aria-hidden />
                  <span className="small">
                    该预检已超过 30 分钟有效期（{new Date(preflight.expires_at).toLocaleString('zh-CN', { hour12: false })}），
                    审批与执行入口已禁用，请重新发起预检。
                  </span>
                </div>
              ) : null}

              <DefList
                items={[
                  ['预检 ID', <IdChip key="a" value={preflight.id} />],
                  ['业务流版本', <IdChip key="f" value={preflight.flow_id} />],
                  ['环境', <IdChip key="e" value={preflight.environment_id} />],
                  ['环境快照', <IdChip key="s" value={preflight.environment_snapshot_id} />],
                  ['模式', <span key="m" className="chip">{preflight.mode}</span>],
                  ['预检结论', <StatusBadge key="st" status={preflight.status} />],
                  [
                    '审批状态',
                    <StatusBadge key="ap" status={preflight.approval_status ?? 'UNAVAILABLE'} />,
                  ],
                  [
                    '执行版本摘要 digest',
                    preflight.digest ? (
                      <code key="d" className="mono micro">
                        {preflight.digest}
                      </code>
                    ) : null,
                  ],
                  [
                    '脚本 SHA-256',
                    preflight.script_sha256 ? (
                      <code key="h" className="mono micro">
                        {preflight.script_sha256}
                      </code>
                    ) : null,
                  ],
                  ['创建时间', <Timestamp key="c" value={preflight.created_at} />],
                  ['有效期至', <Timestamp key="x" value={preflight.expires_at} />],
                ]}
              />

              {preflight.issues.length > 0 ? (
                <div className="stack stack--tight">
                  <strong className="small">预检问题（{preflight.issues.length}）</strong>
                  <div className="table-wrap">
                    <table className="table">
                      <thead>
                        <tr>
                          <th>代码</th>
                          <th>说明</th>
                          <th>位置</th>
                        </tr>
                      </thead>
                      <tbody>
                        {preflight.issues.map((iss, i) => (
                          <tr key={i}>
                            <td>
                              <code className="chip">{iss.code ?? iss.severity ?? '—'}</code>
                            </td>
                            <td className="small">{iss.message ?? JSON.stringify(iss)}</td>
                            <td className="small mono">{iss.location ?? '—'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : (
                <div className="small muted">预检未报告问题。</div>
              )}

              {preflight.fixture_bindings &&
              Object.keys(preflight.fixture_bindings).length > 0 ? (
                <JsonBlock
                  value={preflight.fixture_bindings}
                  label="公共 Fixture 绑定（锁定到已审核版本）"
                />
              ) : null}

              {preflight.decision ? (
                <JsonBlock value={preflight.decision} label="审核记录 decision" />
              ) : null}

              {preflight.status === 'PASSED' ? (
                scriptQuery.error ? (
                  <ErrorState
                    error={scriptQuery.error}
                    title="脚本下载失败"
                    onRetry={() => void scriptQuery.refetch()}
                  />
                ) : scriptQuery.isPending ? (
                  <SkeletonRows rows={4} />
                ) : scriptQuery.data ? (
                  <CodeBlock text={scriptQuery.data} label="待审脚本（人工核对断言与执行清单）" />
                ) : null
              ) : (
                <div className="small muted">
                  只有预检通过（PASSED）时后端才提供待审脚本。
                </div>
              )}

              {preflight.ir ? <JsonBlock value={preflight.ir} label="Test IR" /> : null}
            </div>
          ) : (
            <EmptyState title="未找到预检记录" />
          )}
        </Card>
      ) : null}

      {!flowId && !preflightId ? (
        <Card>
          <EmptyState
            title="先选择或创建业务流"
            message="业务流是顺序 API 流程的版本化定义。创建后发起预检、人工审批，再创建真实运行。"
            action={
              <button
                type="button"
                className="btn btn--sm btn--primary"
                onClick={() => setNewFlowOpen(true)}
              >
                新建业务流
              </button>
            }
          />
        </Card>
      ) : null}

      <NewFlowModal
        open={newFlowOpen}
        onClose={() => setNewFlowOpen(false)}
        pending={createFlow.isPending}
        onSubmit={(body) => createFlow.mutate({ ...body, project_id: projectId })}
      />

      {flowId ? (
        <NewPreflightModal
          open={newPreflightOpen}
          onClose={() => setNewPreflightOpen(false)}
          flowId={flowId}
          pending={createPreflight.isPending}
          onSubmit={(body) =>
            createPreflight.mutate({ ...body, project_id: projectId, flow_id: flowId })
          }
        />
      ) : null}

      {preflight && reviewOpen ? (
        <ReviewPreflightModal
          preflight={preflight}
          onClose={() => setReviewOpen(false)}
          pending={review.isPending}
          onSubmit={(decision, note) =>
            review.mutate({ decision, digest: preflight.digest!, note })
          }
        />
      ) : null}

      {preflight && runOpen ? (
        <CreateRunModal
          preflight={preflight}
          onClose={() => setRunOpen(false)}
          pending={createRun.isPending}
          onSubmit={(timeoutSeconds, key) =>
            createRun.mutate({ digest: preflight.digest!, timeoutSeconds, key })
          }
        />
      ) : null}
    </>
  )
}

function FlowDetail({ flow }: { flow: Flow }) {
  return (
    <div className="stack">
      <DefList
        items={[
          ['业务流 ID', <IdChip key="a" value={flow.id} />],
          ['名称', flow.name],
          ['修订号', `r${flow.revision}`],
          ['步骤数', flow.steps.length],
          ['创建时间', <Timestamp key="c" value={flow.created_at} />],
        ]}
      />

      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th style={{ width: 48 }}>#</th>
              <th>步骤键</th>
              <th>操作资产</th>
              <th>期望状态</th>
              <th>输入</th>
              <th>断言</th>
              <th>超时</th>
            </tr>
          </thead>
          <tbody>
            {flow.steps.map((s, i) => (
              <tr key={s.key}>
                <td className="tabular muted">{i + 1}</td>
                <td>
                  <strong className="small">{s.key}</strong>
                </td>
                <td>
                  <code className="chip truncate" style={{ maxWidth: 190 }} title={s.operation_id}>
                    {s.operation_id}
                  </code>
                </td>
                <td className="tabular small">{s.expected_status}</td>
                <td className="small mono micro">
                  {s.inputs && Object.keys(s.inputs).length > 0
                    ? Object.keys(s.inputs).join('、')
                    : '—'}
                </td>
                <td className="tabular small">{s.assertions?.length ?? 0}</td>
                <td className="tabular small">{s.timeout_seconds ?? '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {Object.keys(flow.fixtures).length > 0 ? (
        <JsonBlock value={flow.fixtures} label="内联 Fixture" />
      ) : null}
      <JsonBlock value={flow.steps} label="步骤完整定义" />
    </div>
  )
}

function NewFlowModal({
  open,
  onClose,
  pending,
  onSubmit,
}: {
  open: boolean
  onClose: () => void
  pending: boolean
  onSubmit: (body: {
    name: string
    steps: Flow['steps']
    fixtures?: Record<string, unknown>
  }) => void
}) {
  const [name, setName] = useState('')
  const [steps, setSteps] = useState(EXAMPLE_STEPS)
  const [fixtures, setFixtures] = useState('{}')

  const stepsArray = parseJsonOr<unknown>(steps, null)
  const stepsError = !isValidJson(steps, false)
    ? null
    : Array.isArray(stepsArray)
      ? stepsArray.length === 0
        ? '至少需要一个步骤'
        : null
      : 'steps 必须是数组'

  const ok = name.trim().length > 0 && isValidJson(steps, false) && !stepsError && isValidJson(fixtures)

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="新建 API 业务流"
      subtitle="同名创建会生成新版本，旧版本及其预检与报告保持可查。"
      width="min(720px, 100%)"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={!ok || pending}
            onClick={() =>
              onSubmit({
                name: name.trim(),
                steps: parseJsonOr<Flow['steps']>(steps, []),
                fixtures: parseJsonOr<Record<string, unknown>>(fixtures, {}),
              })
            }
          >
            {pending ? '提交中…' : '创建'}
          </button>
        </>
      }
    >
      <TextField
        label="业务流名称"
        required
        value={name}
        onChange={setName}
        placeholder="例如 order-lifecycle"
      />
      <JsonField
        label="有序步骤 steps"
        required
        value={steps}
        onChange={setSteps}
        rows={14}
        error={stepsError}
        hint={
          <>
            每步需要 <code>key</code>、<code>operation_id</code>（操作资产 ID，可在「API 规格与接口资产」页复制）
            与 <code>expected_status</code>；可加 <code>inputs</code>、JSON Pointer <code>assertions</code>
            和 <code>timeout_seconds</code>。输入位置为 <code>path.参数名</code>、<code>query.参数名</code>、
            <code>header.名称</code>、<code>body.字段名</code> 或整个 <code>body</code>。
          </>
        }
      />
      <JsonField
        label="内联 Fixture"
        value={fixtures}
        onChange={setFixtures}
        rows={4}
        hint="非敏感结构化数据。鉴权请用环境的 Secret 引用，不要在此填入真实凭据。"
      />
    </Modal>
  )
}

function NewPreflightModal({
  open,
  onClose,
  flowId,
  pending,
  onSubmit,
}: {
  open: boolean
  onClose: () => void
  flowId: string
  pending: boolean
  onSubmit: (body: {
    environment_id: string
    mode?: 'STATIC' | 'CONNECTIVITY'
    authorize_connectivity?: boolean
    fixture_bindings?: Record<string, { version_id: string; key: string }>
  }) => void
}) {
  const { projectId, environmentId } = useUi()
  const envQuery = useEnvironmentsQuery(projectId)
  const [envId, setEnvId] = useState(environmentId ?? '')
  const [mode, setMode] = useState<'STATIC' | 'CONNECTIVITY'>('STATIC')
  const [authorize, setAuthorize] = useState(false)
  const [bindings, setBindings] = useState('{}')

  const needsAuthorize = mode === 'CONNECTIVITY' && !authorize
  const ok = envId.length > 0 && !needsAuthorize && isValidJson(bindings)

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="发起预检"
      subtitle={`业务流 ${flowId}`}
      width="min(640px, 100%)"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={!ok || pending}
            onClick={() => {
              const parsed = parseJsonOr<Record<string, { version_id: string; key: string }>>(
                bindings,
                {},
              )
              onSubmit({
                environment_id: envId,
                mode,
                ...(mode === 'CONNECTIVITY' ? { authorize_connectivity: true } : {}),
                ...(Object.keys(parsed).length > 0 ? { fixture_bindings: parsed } : {}),
              })
            }}
          >
            {pending ? '预检中…' : '发起预检'}
          </button>
        </>
      }
    >
      <SelectField
        label="目标环境"
        required
        value={envId}
        onChange={setEnvId}
        placeholder="选择环境"
        options={(envQuery.data?.items ?? []).map((e) => ({
          value: e.id,
          label: `${e.name} · ${e.base_url}${e.allow_dynamic_actions ? ' · 允许写' : ' · 只读'}`,
        }))}
        hint="环境版本或值变化后需要重新预检。"
      />
      <SelectField
        label="预检模式"
        required
        value={mode}
        onChange={(v) => {
          setMode(v as 'STATIC' | 'CONNECTIVITY')
          if (v === 'STATIC') setAuthorize(false)
        }}
        options={[
          { value: 'STATIC', label: 'STATIC（离线检查，不发任何请求）' },
          { value: 'CONNECTIVITY', label: 'CONNECTIVITY（访问授权环境的 /openapi.json）' },
        ]}
      />
      {mode === 'CONNECTIVITY' ? (
        <CheckboxField
          label="我确认授权对该环境发起连通性探测"
          checked={authorize}
          onChange={setAuthorize}
          hint="后端只访问该环境的 /openapi.json，不带应用凭证，也不跟随重定向。未显式授权时不会发出任何请求。"
        />
      ) : null}
      <JsonField
        label="公共 Fixture 绑定"
        value={bindings}
        onChange={setBindings}
        rows={5}
        hint='可选。把业务流中的命名输入显式绑定到已审核的公共版本，例如 {"quantity": {"version_id": "fixv_…", "key": "count"}}。显式绑定会覆盖同名内联值。'
      />
    </Modal>
  )
}

function ReviewPreflightModal({
  preflight,
  onClose,
  pending,
  onSubmit,
}: {
  preflight: Preflight
  onClose: () => void
  pending: boolean
  onSubmit: (decision: 'APPROVE' | 'REJECT', note: string | null) => void
}) {
  const [note, setNote] = useState('')
  const [confirmed, setConfirmed] = useState(false)

  return (
    <Modal
      open
      onClose={onClose}
      title="审核预检脚本"
      subtitle="批准即授权按该执行版本运行。资产、环境或摘要变化后审批自动失效。"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--danger"
            disabled={pending}
            onClick={() => onSubmit('REJECT', note.trim() || null)}
          >
            驳回
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={pending || !confirmed}
            title={confirmed ? undefined : '请先确认已核对脚本与断言'}
            onClick={() => onSubmit('APPROVE', note.trim() || null)}
          >
            {pending ? '提交中…' : '批准'}
          </button>
        </>
      }
    >
      <DefList
        items={[
          ['预检 ID', <code key="a" className="mono micro">{preflight.id}</code>],
          ['预检结论', <StatusBadge key="s" status={preflight.status} />],
          ['问题数', preflight.issues.length],
          [
            '提交的 digest',
            <code key="d" className="mono micro">
              {preflight.digest}
            </code>,
          ],
          ['有效期至', <Timestamp key="x" value={preflight.expires_at} />],
        ]}
      />
      <div style={{ marginTop: 'var(--gap-form-group)' }}>
        <CheckboxField
          label="我已核对待审脚本、断言与执行清单"
          checked={confirmed}
          onChange={setConfirmed}
          hint="人工审核是控制点。批准会把该执行版本绑定到资产版本、环境快照与授权范围。"
        />
        <TextAreaField
          label="审核备注"
          value={note}
          onChange={setNote}
          rows={3}
          hint="可选。建议记录核对要点或驳回原因。"
        />
      </div>
    </Modal>
  )
}

function CreateRunModal({
  preflight,
  onClose,
  pending,
  onSubmit,
}: {
  preflight: Preflight
  onClose: () => void
  pending: boolean
  onSubmit: (timeoutSeconds: number | undefined, key: string) => void
}) {
  const [timeout, setTimeoutValue] = useState('')
  const [key, setKey] = useState(() => newIdempotencyKey('run'))

  const timeoutNum = timeout.trim() ? Number(timeout) : undefined
  const timeoutError =
    timeout.trim() && (!Number.isInteger(timeoutNum) || (timeoutNum ?? 0) <= 0)
      ? '超时秒数必须是正整数'
      : null

  return (
    <Modal
      open
      onClose={onClose}
      title="创建真实运行"
      subtitle="按已批准的执行版本在隔离容器中执行。同一批准只会创建一个任务。"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={pending || Boolean(timeoutError) || !key.trim()}
            onClick={() => onSubmit(timeoutNum, key.trim())}
          >
            {pending ? '提交中…' : '创建运行'}
          </button>
        </>
      }
    >
      <DefList
        items={[
          ['预检 ID', <code key="a" className="mono micro">{preflight.id}</code>],
          [
            '批准的 digest',
            <code key="d" className="mono micro">
              {preflight.digest}
            </code>,
          ],
          ['环境快照', <code key="e" className="mono micro">{preflight.environment_snapshot_id}</code>],
        ]}
      />
      <div style={{ marginTop: 'var(--gap-form-group)' }}>
        <TextField
          label="幂等键 Idempotency-Key"
          required
          mono
          value={key}
          onChange={setKey}
          hint="同键同请求返回同一 task_id；同键异请求返回 409 IDEMPOTENCY_CONFLICT。默认已生成随机键。"
        />
        <TextField
          label="超时秒数"
          value={timeout}
          onChange={setTimeoutValue}
          error={timeoutError}
          placeholder="留空使用后端默认值"
          hint="可选。"
        />
      </div>
      <p className="small muted" style={{ marginTop: 'var(--sp-4)' }}>
        创建后可在
        <Link to="/exec/tasks"> 执行中心 </Link>
        查看任务状态、运行步骤与证据。
      </p>
    </Modal>
  )
}
