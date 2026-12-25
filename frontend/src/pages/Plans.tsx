/*
 * 测试计划与计划执行。
 * GET/POST /test-plans、GET /test-plans/{id}
 * POST /plan-runs（需 Idempotency-Key）、GET /plan-runs/{task_id}、POST /plan-runs/{task_id}/cancel
 *
 * 计划执行是 Dashboard 上的「连通流程」入口：提交后得到 task_id，
 * 可在本页看逐项尝试与证据，也可在执行中心用同一 task_id 核对终态。
 * API 和 Web 审批提交后即占用，跳过的项也会占用。已批准复用的 Postman 集合可在后续计划中重复执行。
 */

import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { Ban, Play, Plus, RefreshCw, Search, Trash2 } from 'lucide-react'
import {
  planRuns as planRunApi,
  plans as planApi,
  preflights as preflightApi,
  suites as suiteApi,
  webScripts as webScriptApi,
} from '../api/services'
import type {
  ApprovalBinding,
  ApprovalStatus,
  PlanRun,
  PlanRunItem,
  SuiteItemKind,
  TestPlan,
} from '../api/types'
import { errorText, newIdempotencyKey, request as apiRequest } from '../api/client'
import { findModule } from '../app/modules'
import { useExpired, useNow } from '../app/clock'
import { useRecentIds } from '../app/recent'
import { useUi } from '../app/store'
import { useEnvironmentsQuery } from '../shell/ContextPickers'
import { DataTable, type Column } from '../components/DataTable'
import { Drawer, Modal } from '../components/Overlay'
import { SelectField, TextField } from '../components/Form'
import { LookupPanel } from '../components/LookupPanel'
import {
  Card,
  DefList,
  IdChip,
  JsonBlock,
  PageHeader,
  Timestamp,
} from '../components/Primitives'
import { EmptyState, ErrorState, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/Toast'
import { RequireProject } from './Shared'

const MODULE = findModule('manage.plans')!
const TERMINAL = new Set(['SUCCEEDED', 'FAILED', 'CANCELLED', 'SKIPPED', 'ERROR', 'TIMEOUT'])

/** 计划项展开后的一个执行位置（position 与 `GET /plan-runs/{id}` 的 items[].position 对齐）。 */
interface PlanSlot {
  position: number
  suite_id: string
  suite_name: string
  suite_revision: number
  kind: SuiteItemKind | string
  version_id: string
  environment_id: string
  timeout_seconds: number | null
}

/** 一个执行位置上待绑定的已批准工件；digest 由后端详情接口解析得到。 */
interface SlotBinding {
  artifact_id: string
  digest: string
  approval_status?: ApprovalStatus
  artifact_status?: string
  collectionTimeout?: number
  expires_at?: string | null
  resolving?: boolean
  error?: string
}

export function PlansPage() {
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
  const [page, setPage] = useState(1)
  const [createOpen, setCreateOpen] = useState(false)
  const [launchPlan, setLaunchPlan] = useState<TestPlan | null>(null)
  const recent = useRecentIds('plan-runs', projectId)

  const listQuery = useQuery({
    queryKey: ['plans', projectId, page],
    queryFn: () => planApi.list(projectId, page, 25),
  })

  const focusedId = params.get('plan')
  const runTaskId = params.get('run')

  const detailQuery = useQuery({
    queryKey: ['plan', focusedId, projectId],
    queryFn: () => planApi.get(focusedId!, projectId),
    enabled: Boolean(focusedId),
  })

  const create = useMutation({
    mutationFn: (body: {
      name: string
      suite_ids: string[]
      failure_policy: 'STOP' | 'CONTINUE'
      max_attempts: number
    }) => planApi.create({ ...body, project_id: projectId }),
    onSuccess: (p) => {
      toast.success(`计划已创建：${p.name} r${p.revision}`)
      void qc.invalidateQueries({ queryKey: ['plans'] })
      setCreateOpen(false)
      setParams({ plan: p.id })
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const launch = useMutation({
    mutationFn: (vars: {
      body: Parameters<typeof planRunApi.create>[0]
      key: string
    }) => planRunApi.create(vars.body, vars.key),
    onSuccess: ({ status, data }) => {
      toast.success(
        status === 202
          ? `计划执行已创建：${data.task_id}`
          : `同一幂等键已存在执行：${data.task_id}`,
      )
      recent.remember(data.task_id)
      void qc.invalidateQueries({ queryKey: ['tasks'] })
      setLaunchPlan(null)
      setParams({ run: data.task_id })
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const columns: Column<TestPlan>[] = [
    {
      key: 'name',
      header: '名称',
      sortable: true,
      text: (p) => p.name,
      render: (p) => <strong className="small">{p.name}</strong>,
    },
    {
      key: 'revision',
      header: '修订',
      sortable: true,
      text: (p) => String(p.revision).padStart(5, '0'),
      render: (p) => <span className="chip">r{p.revision}</span>,
    },
    {
      key: 'suites',
      header: '套件数',
      align: 'right',
      sortable: true,
      text: (p) => String(p.suite_ids.length).padStart(4, '0'),
      render: (p) => <span className="tabular small">{p.suite_ids.length}</span>,
    },
    {
      key: 'policy',
      header: '失败策略',
      sortable: true,
      text: (p) => p.failure_policy,
      render: (p) => (
        <span className="chip">
          {p.failure_policy === 'STOP' ? 'STOP（首个失败即停）' : 'CONTINUE（继续后续项）'}
        </span>
      ),
    },
    {
      key: 'attempts',
      header: '最大尝试',
      align: 'right',
      sortable: true,
      text: (p) => String(p.max_attempts).padStart(3, '0'),
      render: (p) => <span className="tabular small">{p.max_attempts}</span>,
    },
    {
      key: 'created',
      header: '创建时间',
      sortable: true,
      text: (p) => p.created_at,
      render: (p) => <Timestamp value={p.created_at} />,
    },
    {
      key: 'actions',
      header: '',
      align: 'right',
      render: (p) => (
        <button
          type="button"
          className="btn btn--sm btn--primary"
          onClick={(e) => {
            e.stopPropagation()
            setLaunchPlan(p)
          }}
        >
          <Play size={12} aria-hidden /> 执行
        </button>
      ),
    },
  ]

  const plan = detailQuery.data

  return (
    <>
      <Card
        title="测试计划版本"
        hint="计划引用套件版本 ID 并冻结失败策略与最大尝试次数。同名创建会增加修订号。"
        actions={
          <>
            <button type="button" className="btn btn--sm" onClick={() => void listQuery.refetch()}>
              <RefreshCw size={13} aria-hidden /> 刷新
            </button>
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setCreateOpen(true)}
            >
              <Plus size={13} aria-hidden /> 新建计划
            </button>
          </>
        }
        padded={false}
      >
        <DataTable
          rows={listQuery.data?.items ?? []}
          columns={columns}
          rowKey={(p) => p.id}
          loading={listQuery.isPending}
          error={listQuery.error}
          onRetry={() => void listQuery.refetch()}
          searchPlaceholder="按名称、策略或 ID 过滤"
          selectedKey={focusedId}
          onRowClick={(p) => setParams({ plan: p.id })}
          emptyMessage="该项目还没有测试计划。计划由一个或多个套件版本组成。"
          emptyAction={
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setCreateOpen(true)}
            >
              新建计划
            </button>
          }
          pagination={
            listQuery.data
              ? {
                  page: listQuery.data.page,
                  pageSize: listQuery.data.page_size,
                  total: listQuery.data.total,
                  onPageChange: setPage,
                }
              : undefined
          }
        />
      </Card>

      <LookupPanel
        kind="plan-runs"
        projectId={projectId}
        label="计划执行查询"
        placeholder="task_…"
        hint="后端按 task_id 查询计划执行。本次会话发起或查看过的 task_id 列在下方，仅保存 ID。"
        activeId={runTaskId}
        onPick={(id) => setParams({ run: id })}
      />

      {runTaskId ? (
        <PlanRunMonitor projectId={projectId} taskId={runTaskId} />
      ) : null}

      <Drawer
        open={Boolean(focusedId)}
        onClose={() => setParams({})}
        title={plan ? `计划：${plan.name}` : '计划详情'}
        subtitle={plan ? `修订 r${plan.revision} · ${plan.suite_ids.length} 个套件` : undefined}
        footer={
          plan ? (
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setLaunchPlan(plan)}
            >
              <Play size={13} aria-hidden /> 执行该计划
            </button>
          ) : undefined
        }
      >
        {detailQuery.error ? (
          <ErrorState error={detailQuery.error} onRetry={() => void detailQuery.refetch()} />
        ) : detailQuery.isPending ? (
          <SkeletonRows rows={5} />
        ) : plan ? (
          <PlanDetail plan={plan} projectId={projectId} />
        ) : (
          <EmptyState title="未找到计划" />
        )}
      </Drawer>

      <CreatePlanDrawer
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        projectId={projectId}
        pending={create.isPending}
        onSubmit={(body) => create.mutate(body)}
      />

      {launchPlan ? (
        <LaunchRunModal
          plan={launchPlan}
          projectId={projectId}
          onClose={() => setLaunchPlan(null)}
          pending={launch.isPending}
          onSubmit={(body, key) => launch.mutate({ body: { ...body, project_id: projectId }, key })}
        />
      ) : null}
    </>
  )
}

/* ---------- 计划详情（解析引用的套件） ---------- */

function PlanDetail({ plan, projectId }: { plan: TestPlan; projectId: string }) {
  const suiteQueries = useQuery({
    queryKey: ['plan-suites', plan.id, projectId],
    queryFn: async () =>
      Promise.all(plan.suite_ids.map((id) => suiteApi.get(id, projectId))),
    enabled: plan.suite_ids.length > 0,
  })

  return (
    <div className="stack">
      <DefList
        items={[
          ['计划版本 ID', <IdChip key="a" value={plan.id} />],
          ['名称', plan.name],
          ['修订号', `r${plan.revision}`],
          [
            '失败策略',
            plan.failure_policy === 'STOP'
              ? 'STOP：首个失败即停止，后续项记为 SKIPPED'
              : 'CONTINUE：失败后继续执行后续项',
          ],
          ['最大尝试次数', plan.max_attempts],
          ['创建时间', <Timestamp key="c" value={plan.created_at} />],
        ]}
      />

      <div className="stack stack--tight">
        <strong className="small">引用的套件版本（{plan.suite_ids.length}）</strong>
        {suiteQueries.error ? (
          <ErrorState
            error={suiteQueries.error}
            title="套件读取失败"
            onRetry={() => void suiteQueries.refetch()}
          />
        ) : suiteQueries.isPending && plan.suite_ids.length > 0 ? (
          <SkeletonRows rows={3} />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th style={{ width: 44 }}>#</th>
                  <th>套件</th>
                  <th>修订</th>
                  <th style={{ textAlign: 'right' }}>项数</th>
                </tr>
              </thead>
              <tbody>
                {(suiteQueries.data ?? []).map((s, i) => (
                  <tr key={s.id}>
                    <td className="tabular muted">{i + 1}</td>
                    <td>
                      <span className="stack" style={{ gap: 0, minWidth: 0 }}>
                        <Link to={`/manage/suites?suite=${s.id}`} className="small">
                          {s.name}
                        </Link>
                        <code className="muted micro truncate">{s.id}</code>
                      </span>
                    </td>
                    <td className="tabular small">r{s.revision}</td>
                    <td style={{ textAlign: 'right' }} className="tabular small">
                      {s.items.length}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

/* ---------- 计划执行监视 ---------- */

function PlanRunMonitor({ projectId, taskId }: { projectId: string; taskId: string }) {
  const toast = useToast()
  const qc = useQueryClient()
  const recent = useRecentIds('plan-runs', projectId)

  const query = useQuery({
    queryKey: ['plan-run', taskId, projectId],
    queryFn: () => planRunApi.get(taskId, projectId),
    // 未到终态时按固定间隔轮询，到终态即停（不使用固定 sleep）。
    refetchInterval: (q) => {
      const s = q.state.data?.status?.toUpperCase()
      return s && TERMINAL.has(s) ? false : 3000
    },
  })

  useEffect(() => {
    if (query.data) recent.remember(query.data.task_id)
  }, [query.data, recent])

  const cancel = useMutation({
    mutationFn: () => planRunApi.cancel(taskId, projectId),
    onSuccess: (r) => {
      toast.success(`已请求取消：${r.status}`)
      void qc.invalidateQueries({ queryKey: ['plan-run', taskId] })
      void qc.invalidateQueries({ queryKey: ['tasks'] })
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const run = query.data
  const terminal = run ? TERMINAL.has(run.status.toUpperCase()) : false

  return <>
    {run && <PlanReport run={run} />}
    <Card
      title="计划执行结果"
      hint="父计划用 GET /plan-runs/{task_id} 查询；planrun_… 不是子任务 ID，执行中心与运行详情要用逐项里各自的 task_… 与 run_…。"
      actions={
        <>
          <button type="button" className="btn btn--sm" onClick={() => void query.refetch()}>
            <RefreshCw size={13} aria-hidden /> {run && !terminal ? '轮询中…' : '刷新'}
          </button>
          <button
            type="button"
            className="btn btn--sm btn--danger"
            disabled={!run || terminal || cancel.isPending}
            title={terminal ? '已到终态，不能取消' : undefined}
            onClick={() => cancel.mutate()}
          >
            <Ban size={13} aria-hidden /> 取消执行
          </button>
        </>
      }
    >
      {query.error ? (
        <ErrorState error={query.error} onRetry={() => void query.refetch()} />
      ) : query.isPending ? (
        <SkeletonRows rows={6} />
      ) : run ? (
        <div className="stack">
          <DefList
            items={[
              ['task_id', <IdChip key="a" value={run.task_id} />],
              ['状态', <StatusBadge key="s" status={run.status} />],
              ['来源类型', <span key="k" className="chip">{run.source.kind}</span>],
              [
                '来源 ID',
                <IdChip
                  key="i"
                  value={run.source.id}
                  href={
                    run.source.kind === 'PLAN'
                      ? `/manage/plans?plan=${run.source.id}`
                      : run.source.kind === 'SUITE'
                        ? `/manage/suites?suite=${run.source.id}`
                        : undefined
                  }
                />,
              ],
              [
                '来源名称',
                run.source.name
                  ? `${run.source.name}${run.source.revision != null ? ` · r${run.source.revision}` : ''}`
                  : null,
              ],
              [
                '来源套件',
                run.source.suite_ids && run.source.suite_ids.length > 0 ? (
                  <span key="su" className="row" style={{ gap: 'var(--sp-2)', flexWrap: 'wrap' }}>
                    {run.source.suite_ids.map((sid) => (
                      <IdChip key={sid} value={sid} href={`/manage/suites?suite=${sid}`} />
                    ))}
                  </span>
                ) : null,
              ],
              ['失败策略', run.failure_policy ?? null],
              ['最大尝试次数', run.max_attempts ?? null],
              ['项数', run.summary.items],
              ['逐项状态', <StatusTally key="t" tally={run.summary.item_statuses} />],
              ['尝试总数', run.summary.attempts],
              ['步骤总数', run.summary.steps],
              ['证据数', run.summary.evidence],
              [
                'manifest_sha256',
                run.manifest_sha256 ? (
                  <code key="m" className="mono micro truncate" style={{ maxWidth: 260, display: 'inline-block' }}>
                    {run.manifest_sha256}
                  </code>
                ) : null,
              ],
              [
                '原因码',
                run.reason_code ? <code key="r" className="chip">{run.reason_code}</code> : null,
              ],
              ['创建时间', <Timestamp key="c" value={run.created_at} />],
              ['结束时间', <Timestamp key="f" value={run.finished_at} />],
            ]}
          />

          {!terminal ? (
            <div className="row" style={{ gap: 'var(--sp-2)' }}>
              <span className="spinner" aria-hidden />
              <span className="small muted">执行进行中，本页每 3 秒自动刷新一次。</span>
            </div>
          ) : null}

          <RunItems run={run} />

          <details>
            <summary className="small muted" style={{ cursor: 'pointer' }}>
              查看后端原始响应
            </summary>
            <div style={{ marginTop: 'var(--sp-3)' }}>
              <JsonBlock value={run} />
            </div>
          </details>
        </div>
      ) : (
        <EmptyState title="未找到计划执行" />
      )}
    </Card>
  </>
}

function PlanReport({ run }: { run: PlanRun }) {
  const { source, summary } = run
  const items = [...run.items].sort((a, b) => a.position - b.position)
  const mixed = new Set(items.map(item => item.kind)).size > 1
  return <section className="plan-report">
    <h2>{mixed ? '混合计划报告' : '执行报告'}</h2>
    <p className="muted truncate">{items.map(item => item.name ?? item.version_id).join('、')}</p>
    <div className="row">
      {source.name ?? source.id}
      <StatusBadge status={run.status} />
      {source.kind === 'PLAN' && <Link className="btn" to={`/manage/plans?plan=${source.id}`}>查看计划版本</Link>}
    </div>
    <div className="report-totals">
      <div>执行项<strong>{summary.items} 项</strong></div>
      <div>尝试<strong>{summary.attempts} 次</strong></div>
      <div>步骤<strong>{summary.steps} 步</strong></div>
      <div>证据<strong>{summary.evidence} 件</strong></div>
    </div>
    {items.length > 0 && <div className="table-scroll">
      <table className="table">
        <thead><tr><th>顺序</th><th>测试项</th><th>状态</th><th>尝试</th><th>步骤</th><th>证据</th></tr></thead>
        <tbody>{items.map(item => {
          const attempts = item.attempts ?? []
          return <tr key={item.position}>
            <td>{String(item.position).padStart(2, '0')}</td>
            <td>{item.name ?? item.version_id}</td>
            <td><StatusBadge status={item.status} /></td>
            <td>{attempts.length} 次</td>
            <td>{attempts.reduce((sum, a) => sum + (a.steps?.length ?? 0), 0)} 步</td>
            <td>{attempts.length === 0 ? '未运行' : attempts.map(a => a.run_id
              ? <Link key={a.attempt} to={`/exec/runs/${a.run_id}?project=${run.project_id}`}>
                  {attempts.length > 1 && `第 ${a.attempt} 次 · `}查看步骤与证据
                </Link> : <span key={a.attempt}>无运行记录</span>)}</td>
          </tr>
        })}</tbody>
      </table>
    </div>}
    <p className="muted">计划执行 {run.task_id} · 下方可按子任务查看逐次尝试。</p>
  </section>
}

/** 逐项状态计数（后端 `summary.item_statuses`）。 */
function StatusTally({ tally }: { tally: Record<string, number> }) {
  const entries = Object.entries(tally ?? {})
  if (entries.length === 0) return <span className="muted micro">—</span>
  return (
    <span className="row" style={{ gap: 'var(--sp-2)', flexWrap: 'wrap' }}>
      {entries.map(([status, count]) => (
        <span key={status} className="row" style={{ gap: 4 }}>
          <StatusBadge status={status} />
          <span className="tabular small">{count}</span>
        </span>
      ))}
    </span>
  )
}

function RunItems({ run }: { run: PlanRun }) {
  const items = [...(run.items ?? [])].sort((a, b) => a.position - b.position)
  const [open, setOpen] = useState<number | null>(null)

  if (items.length === 0) {
    return (
      <EmptyState
        title="还没有逐项结果"
        message="执行排队或刚开始时后端尚未写入逐项记录，稍后会自动出现。"
      />
    )
  }

  return (
    <div className="stack stack--tight">
      <strong className="small">
        逐项执行（{items.length}，按 position 顺序）
      </strong>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th style={{ width: 44 }}>#</th>
              <th>类型 / 名称</th>
              <th>版本与工件</th>
              <th>状态</th>
              <th style={{ textAlign: 'right' }}>尝试</th>
              <th>原因码</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {items.map((it) => (
              <RunItemRows
                key={it.position}
                item={it}
                expanded={open === it.position}
                onToggle={() => setOpen(open === it.position ? null : it.position)}
              />
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function RunItemRows({
  item,
  expanded,
  onToggle,
}: {
  item: PlanRunItem
  expanded: boolean
  onToggle: () => void
}) {
  const attempts = item.attempts ?? []

  return (
    <>
      <tr>
        <td className="tabular muted">{item.position}
          {item.stage && <div className="micro">阶段 {item.stage} · 第 {item.iteration} 轮 · 分支 {item.branch}
            {item.when === 'FAILURE' && ' · 补偿'}</div>}
        </td>
        <td>
          <span className="stack" style={{ gap: 2, minWidth: 0 }}>
            <span className="chip">{item.kind}</span>
            {item.name ? (
              <span className="small truncate" style={{ maxWidth: 200 }}>
                {item.name}
                {item.revision != null ? <span className="muted micro"> · r{item.revision}</span> : null}
              </span>
            ) : null}
          </span>
        </td>
        <td>
          <span className="stack" style={{ gap: 2, minWidth: 0 }}>
            <code className="mono micro truncate" style={{ maxWidth: 220, display: 'inline-block' }}>
              {item.version_id}
            </code>
            {item.artifact_id ? (
              <code className="mono micro muted truncate" style={{ maxWidth: 220, display: 'inline-block' }}>
                {item.artifact_id}
              </code>
            ) : null}
          </span>
        </td>
        <td>
          <StatusBadge status={item.status} />
        </td>
        <td style={{ textAlign: 'right' }} className="tabular small">
          {attempts.length}
        </td>
        <td>
          {item.reason_code ? (
            <code className="chip">{item.reason_code}</code>
          ) : (
            <span className="muted micro">—</span>
          )}
        </td>
        <td style={{ textAlign: 'right' }}>
          <span className="row" style={{ gap: 'var(--sp-2)', justifyContent: 'flex-end', flexWrap: 'wrap' }}>
            {item.task_id ? (
              <Link to={`/exec/tasks?task=${item.task_id}`} className="btn btn--sm btn--ghost">
                执行中心
              </Link>
            ) : null}
            <button
              type="button"
              className="btn btn--sm btn--ghost"
              disabled={attempts.length === 0}
              aria-expanded={expanded}
              onClick={onToggle}
            >
              {expanded ? '收起' : '尝试与证据'}
            </button>
          </span>
        </td>
      </tr>
      {expanded
        ? attempts.map((a) => (
            <tr key={`${item.position}-${a.attempt}`}>
              <td />
              <td colSpan={6}>
                <div className="stack stack--tight" style={{ padding: 'var(--sp-2) 0' }}>
                  <div className="row" style={{ gap: 'var(--sp-3)', flexWrap: 'wrap' }}>
                    <span className="chip">第 {a.attempt} 次尝试</span>
                    <StatusBadge status={a.status} />
                    {a.run_id ? (
                      <Link to={`/exec/runs/${a.run_id}`} className="small">
                        运行 {a.run_id}
                      </Link>
                    ) : null}
                    {a.exit_code !== null && a.exit_code !== undefined ? (
                      <span className="small muted">退出码 {a.exit_code}</span>
                    ) : null}
                    {a.evidence_status ? (
                      <span className="small muted">证据状态 {a.evidence_status}</span>
                    ) : null}
                    {a.evidence ? (
                      <span className="small muted">
                        证据 {a.evidence.kind} · <code className="micro">{a.evidence.sha256}</code>
                      </span>
                    ) : (
                      <span className="muted micro">无证据引用</span>
                    )}
                  </div>
                  {a.steps && a.steps.length > 0 ? (
                    <div className="table-wrap">
                      <table className="table">
                        <thead>
                          <tr>
                            <th style={{ width: 40 }}>#</th>
                            <th>步骤</th>
                            <th>状态</th>
                            <th style={{ textAlign: 'right' }}>HTTP</th>
                            <th style={{ textAlign: 'right' }}>断言</th>
                            <th style={{ textAlign: 'right' }}>耗时</th>
                          </tr>
                        </thead>
                        <tbody>
                          {a.steps.map((s) => (
                            <tr key={s.step_id}>
                              <td className="tabular muted">{s.ordinal}</td>
                              <td>
                                <span className="stack" style={{ gap: 0, minWidth: 0 }}>
                                  <span className="small">{s.key}</span>
                                  <code className="muted micro truncate">
                                    {s.method} {s.path}
                                  </code>
                                </span>
                              </td>
                              <td>
                                <StatusBadge status={s.status} />
                              </td>
                              <td style={{ textAlign: 'right' }} className="tabular small">
                                {s.http_status ?? '—'}
                                {s.expected_status !== null ? (
                                  <span className="muted micro"> / {s.expected_status}</span>
                                ) : null}
                              </td>
                              <td style={{ textAlign: 'right' }} className="tabular small">
                                {s.assertions_passed}/{s.assertions_total}
                              </td>
                              <td style={{ textAlign: 'right' }} className="tabular small">
                                {s.duration_ms} ms
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <span className="muted micro">该次尝试没有步骤记录。</span>
                  )}
                </div>
              </td>
            </tr>
          ))
        : null}
    </>
  )
}

/* ---------- 新建计划 ---------- */

function CreatePlanDrawer({
  open,
  onClose,
  projectId,
  pending,
  onSubmit,
}: {
  open: boolean
  onClose: () => void
  projectId: string
  pending: boolean
  onSubmit: (body: {
    name: string
    suite_ids: string[]
    failure_policy: 'STOP' | 'CONTINUE'
    max_attempts: number
  }) => void
}) {
  const [name, setName] = useState('')
  const [suiteIds, setSuiteIds] = useState<string[]>([])
  const [failurePolicy, setFailurePolicy] = useState<'STOP' | 'CONTINUE'>('STOP')
  const [maxAttempts, setMaxAttempts] = useState('1')

  const suiteQuery = useQuery({
    queryKey: ['suites', projectId, 1],
    queryFn: () => suiteApi.list(projectId, 1, 25),
    enabled: open,
  })

  const attemptsNum = Number(maxAttempts)
  const attemptsError =
    !Number.isInteger(attemptsNum) || attemptsNum < 1 ? '最大尝试次数必须是不小于 1 的整数' : null
  const ok = name.trim().length > 0 && suiteIds.length > 0 && !attemptsError

  const available = suiteQuery.data?.items ?? []

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="新建测试计划"
      subtitle="按执行顺序选择套件版本。同名创建会增加修订号。"
      width="min(680px, 100vw)"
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
                suite_ids: suiteIds,
                failure_policy: failurePolicy,
                max_attempts: attemptsNum,
              })
            }
          >
            {pending ? '提交中…' : '创建计划'}
          </button>
        </>
      }
    >
      <TextField
        label="计划名称"
        required
        value={name}
        onChange={setName}
        placeholder="例如 regression"
      />
      <SelectField
        label="失败策略"
        required
        value={failurePolicy}
        onChange={(v) => setFailurePolicy(v as 'STOP' | 'CONTINUE')}
        options={[
          { value: 'STOP', label: 'STOP：首个失败即停止，后续项记为 SKIPPED' },
          { value: 'CONTINUE', label: 'CONTINUE：失败后继续执行后续项' },
        ]}
      />
      <TextField
        label="最大尝试次数"
        required
        value={maxAttempts}
        onChange={setMaxAttempts}
        error={attemptsError}
        hint="每项失败后的总尝试上限，1 表示不重试。"
      />

      <div className="stack stack--tight" style={{ marginTop: 'var(--gap-form-group)' }}>
        <div className="row row--between">
          <strong className="small">套件版本（已选 {suiteIds.length}）</strong>
          <button type="button" className="btn btn--sm" onClick={() => void suiteQuery.refetch()}>
            <RefreshCw size={13} aria-hidden /> 刷新
          </button>
        </div>

        {suiteQuery.error ? (
          <ErrorState error={suiteQuery.error} onRetry={() => void suiteQuery.refetch()} />
        ) : suiteQuery.isPending ? (
          <SkeletonRows rows={4} />
        ) : available.length === 0 ? (
          <EmptyState
            title="该项目还没有套件"
            message="计划引用套件版本，先去测试套件页创建一个。"
            action={
              <Link to="/manage/suites" className="btn btn--sm btn--primary">
                前往测试套件
              </Link>
            }
          />
        ) : (
          <>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th style={{ width: 48 }} />
                    <th>套件</th>
                    <th>修订</th>
                    <th style={{ textAlign: 'right' }}>项数</th>
                  </tr>
                </thead>
                <tbody>
                  {available.map((s) => {
                    const idx = suiteIds.indexOf(s.id)
                    return (
                      <tr key={s.id}>
                        <td>
                          <input
                            type="checkbox"
                            checked={idx >= 0}
                            aria-label={`选择套件 ${s.name} r${s.revision}`}
                            onChange={(e) =>
                              setSuiteIds((prev) =>
                                e.target.checked
                                  ? [...prev, s.id]
                                  : prev.filter((x) => x !== s.id),
                              )
                            }
                          />
                        </td>
                        <td>
                          <span className="stack" style={{ gap: 0, minWidth: 0 }}>
                            <span className="small">
                              {idx >= 0 ? (
                                <span className="chip" style={{ marginRight: 'var(--sp-2)' }}>
                                  {idx + 1}
                                </span>
                              ) : null}
                              {s.name}
                            </span>
                            <code className="muted micro truncate">{s.id}</code>
                          </span>
                        </td>
                        <td className="tabular small">r{s.revision}</td>
                        <td style={{ textAlign: 'right' }} className="tabular small">
                          {s.items.length}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <span className="muted micro">
              执行顺序按勾选顺序确定，序号显示在名称前。取消勾选后重新勾选会排到末尾。
            </span>
          </>
        )}
      </div>
    </Drawer>
  )
}

/* ---------- 发起计划执行 ---------- */

type LaunchBody = Omit<Parameters<typeof planRunApi.create>[0], 'project_id'>

function LaunchRunModal({
  plan,
  projectId,
  onClose,
  pending,
  onSubmit,
}: {
  plan: TestPlan
  projectId: string
  onClose: () => void
  pending: boolean
  onSubmit: (body: LaunchBody, key: string) => void
}) {
  const { environmentId } = useUi()
  const envQuery = useEnvironmentsQuery(projectId)
  const [sourceKind, setSourceKind] = useState<'PLAN' | 'SUITE' | 'SINGLE'>('PLAN')
  const [suiteId, setSuiteId] = useState('')
  const [itemKind, setItemKind] = useState<SuiteItemKind>('API')
  const [itemVersionId, setItemVersionId] = useState('')
  const [itemEnvId, setItemEnvId] = useState(environmentId ?? '')
  const [bindings, setBindings] = useState<ApprovalBinding[]>([])
  const [key, setKey] = useState(() => newIdempotencyKey('planrun'))
  const now = useNow()

  // 预填来源：解析计划引用的套件，按套件顺序展开全部执行位置。
  const suitesQuery = useQuery({
    queryKey: ['plan-suites', plan.id, projectId],
    queryFn: async () => Promise.all(plan.suite_ids.map((id) => suiteApi.get(id, projectId))),
    enabled: plan.suite_ids.length > 0,
  })

  /**
   * 计划项按套件顺序展开，position 从 1 起，和 `GET /plan-runs/{id}` 的
   * `items[].position` 对齐。同一版本在多个套件里重复出现时保留每个执行位置。
   */
  const planSlots = useMemo<PlanSlot[]>(() => {
    const slots: PlanSlot[] = []
    for (const s of suitesQuery.data ?? []) {
      for (const it of s.items) {
        slots.push({
          position: slots.length + 1,
          suite_id: s.id,
          suite_name: s.name,
          suite_revision: s.revision,
          kind: it.kind,
          version_id: it.version_id,
          environment_id: it.environment_id,
          timeout_seconds: it.timeout_seconds ?? null,
        })
      }
    }
    return slots
  }, [suitesQuery.data])

  // 每个执行位置待绑定的已批准工件：ID 由用户填写，digest 由后端详情接口解析，不手工粘贴。
  const [slotBindings, setSlotBindings] = useState<Record<number, SlotBinding>>({})

  /** 解析工件：按 ID 前缀选预检或 Web 脚本详情接口，取回 digest 与审批状态。 */
  async function resolveSlot(slot: PlanSlot) {
    const id = (slotBindings[slot.position]?.artifact_id ?? '').trim()
    if (!id) return
    const request = { artifact_id: id, digest: '', resolving: true }
    setSlotBindings((prev) => ({ ...prev, [slot.position]: request }))
    function finish(result: Partial<SlotBinding>) {
      setSlotBindings((prev) => {
        if (prev[slot.position] !== request) return prev
        return { ...prev, [slot.position]: { artifact_id: id, digest: '', ...result } }
      })
    }
    try {
      const prefix = slot.kind === 'API' ? 'pre_' : slot.kind === 'POSTMAN' ? 'compat_' : 'web_'
      if (!id.startsWith(prefix)) {
        finish({ error: `此位置需要 ${prefix}… 工件。` })
        return
      }
      if (slot.kind === 'POSTMAN') {
        if (id !== slot.version_id) return finish({ error: '请选择套件冻结的集合版本。' })
        const row = await apiRequest<{ digest: string; state: string; inputs?: { environment_id: string; timeout: number } }>(
          '/compatibility-runs/' + encodeURIComponent(id), { query: { project_id: projectId } },
        )
        if (row.state !== 'PLAN_APPROVED' || row.inputs?.environment_id !== slot.environment_id) {
          return finish({ error: '集合缺少计划复用审批或环境不匹配。' })
        }
        return finish({ digest: row.digest, approval_status: 'APPROVED', artifact_status: row.state, collectionTimeout: row.inputs.timeout })
      }
      const artifact = await (slot.kind === 'API'
        ? preflightApi.get(id, projectId)
        : webScriptApi.get(id, projectId))
      const version = 'flow_id' in artifact ? artifact.flow_id : artifact.case_version_id
      if (version !== slot.version_id || artifact.environment_id !== slot.environment_id) {
        finish({ error: '工件与此位置的版本或环境不匹配。' })
        return
      }
      finish({
        digest: artifact.digest ?? '',
        approval_status: artifact.approval_status,
        artifact_status: artifact.status,
        expires_at: artifact.expires_at,
        error: artifact.digest ? undefined : '工件还没有 digest，请先生成并批准。',
      })
    } catch (e) {
      finish({ error: errorText(e) })
    }
  }

  const planBindings = planSlots.flatMap(({ position }) => {
    const binding = slotBindings[position]
    if (!binding?.digest || binding.approval_status !== 'APPROVED') return []
    if (binding.expires_at && Date.parse(binding.expires_at) <= now) return []
    return [{ artifact_id: binding.artifact_id, digest: binding.digest }]
  })
  const submissionBindings = sourceKind === 'PLAN' ? planBindings : bindings.map((binding) => ({
    artifact_id: binding.artifact_id.trim(),
    digest: binding.digest.trim(),
  }))
  const uniqueBindings = new Set(submissionBindings.map((binding) => binding.artifact_id))
  const sourceId = sourceKind === 'PLAN' ? plan.id : suiteId.trim()

  const singleOk =
    sourceKind !== 'SINGLE' ||
    (itemVersionId.trim().length > 0 && itemEnvId.length > 0)
  const sourceOk = sourceKind === 'SINGLE' || sourceId.trim().length > 0
  // 每条 digest 必须是 64 位十六进制（后端 ApprovalBinding 的 pattern）。
  const digestsOk = submissionBindings.every((b) => b.artifact_id && /^[0-9a-f]{64}$/.test(b.digest))
  const bindingsOk =
    submissionBindings.length > 0 && submissionBindings.length <= 24 && digestsOk &&
    uniqueBindings.size === submissionBindings.length &&
    (sourceKind !== 'SINGLE' || submissionBindings.length === 1)
  const slotsOk =
    sourceKind !== 'PLAN' || (suitesQuery.isSuccess && planSlots.length === planBindings.length)
  type Stage = NonNullable<LaunchBody['stages']>[number]
  const [grouped, setGrouped] = useState(false)
  const [settings, setSettings] = useState<Record<number, Stage>>({})
  const stages: (Stage & { start: number; max: number })[] = []
  if (sourceKind === 'PLAN' && grouped) {
    for (let i = 0; i < planSlots.length;) {
      let max = 0
      while (max < 4 && planSlots[i + max]?.kind === 'POSTMAN') max++
      const config = settings[i] ?? { width: 1, repeat: 1, when: 'ALWAYS' }
      stages.push({ ...config, start: i, max })
      i += config.width
    }
  }
  const total = stages.reduce((sum, stage) => sum + stage.width * stage.repeat, 0)
  const ok = total <= 24 && sourceOk && singleOk && bindingsOk && slotsOk && key.trim().length > 0

  return (
    <Modal
      open
      onClose={onClose}
      title="发起计划执行"
      subtitle="API 和 Web 审批提交后即占用，跳过的项也会占用。已批准复用的 Postman 集合可在后续计划中重复执行。"
      width="min(760px, 100%)"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={!ok || pending}
            title={
              ok
                ? undefined
                : submissionBindings.length === 0
                  ? '至少需要一条批准绑定'
                  : !slotsOk
                    ? '还有计划项没有解析到已批准工件'
                    : !digestsOk
                      ? 'digest 必须是 64 位十六进制'
                      : '请补齐来源，每个执行位置需要一条独立绑定'
            }
            onClick={() =>
              onSubmit(
                {
                  source_kind: sourceKind,
                  ...(sourceKind === 'SINGLE'
                    ? {
                        source_id: null,
                        item: {
                          kind: itemKind,
                          version_id: itemVersionId.trim(),
                          environment_id: itemEnvId,
                        },
                      }
                    : { source_id: sourceId, item: null }),
                  bindings: submissionBindings,
                  ...(stages.length ? { stages: stages.map(({ width, repeat, when }) => ({ width, repeat, when })) } : {}),
                },
                key.trim(),
              )
            }
          >
            {pending ? '提交中…' : '创建执行'}
          </button>
        </>
      }
    >
      <SelectField
        label="来源类型 source_kind"
        required
        value={sourceKind}
        onChange={(v) => {
          setSourceKind(v as 'PLAN' | 'SUITE' | 'SINGLE')
          setSlotBindings({})
          setBindings([])
          setKey(newIdempotencyKey('planrun'))
        }}
        options={[
          { value: 'PLAN', label: 'PLAN：执行整个计划' },
          { value: 'SUITE', label: 'SUITE：执行单个套件版本' },
          { value: 'SINGLE', label: 'SINGLE：执行单项' },
        ]}
      />

      {sourceKind === 'SINGLE' ? (
        <>
          <SelectField
            label="单项类型"
            required
            value={itemKind}
            onChange={(v) => {
              setItemKind(v as SuiteItemKind)
              setBindings([])
            }}
            options={[
              { value: 'API', label: 'API（业务流版本）' },
              { value: 'WEB', label: 'WEB（已审核用例版本）' },
              { value: 'POSTMAN', label: 'Postman（冻结集合）' },
            ]}
          />
          <TextField
            label="版本 ID"
            required
            mono
            value={itemVersionId}
            onChange={(v) => {
              setItemVersionId(v)
              setBindings([])
            }}
            placeholder={itemKind === 'API' ? 'flow_…' : itemKind === 'POSTMAN' ? 'compat_…' : 'casev_…'}
          />
          <SelectField
            label="运行环境"
            required
            value={itemEnvId}
            onChange={(v) => {
              setItemEnvId(v)
              setBindings([])
            }}
            placeholder="选择环境"
            options={(envQuery.data?.items ?? []).map((e) => ({
              value: e.id,
              label: `${e.name} · ${e.base_url}`,
            }))}
          />
        </>
      ) : (
        <TextField
          label={sourceKind === 'PLAN' ? '计划版本 ID' : '套件版本 ID'}
          required
          mono
          value={sourceId}
          disabled={sourceKind === 'PLAN'}
          onChange={(v) => {
            setSuiteId(v)
            setBindings([])
          }}
          hint={
            sourceKind === 'PLAN'
              ? `当前计划 ${plan.name} r${plan.revision}。`
              : '填写要执行的套件版本 ID。'
          }
        />
      )}

      {sourceKind === 'PLAN' ? (
        <div className="stack stack--tight" style={{ marginTop: 'var(--gap-form-group)' }}>
          <div className="row row--between" style={{ flexWrap: 'wrap', gap: 'var(--sp-2)' }}>
            <strong className="small">
              计划项与执行位置（{planBindings.length}/{planSlots.length} 已解析）
            </strong>
            <span className="small muted">按套件顺序，position 与执行报告一致</span>
          </div>
          <p className="small muted">
            Postman 项填写<Link to="/api/collections">已批准复用的集合 ID</Link>（compat_…）。其余计划项引用的是业务流版本 <code className="micro">flow_…</code> 或用例版本
            <code className="micro"> casev_…</code>，它们<strong>不是</strong>批准绑定的工件。
            每个位置需要填该版本已批准的预检 <code className="micro">pre_…</code> 或 Web 脚本
            <code className="micro"> web_…</code>，点「解析」由后端详情接口取回 digest 与审批状态，
            不用手工粘贴 digest。预检 ID 在
            <Link to="/api/flows"> 业务流与预检</Link>，脚本 ID 在
            <Link to="/web/scripts"> 脚本审核</Link>。
          </p>

          {suitesQuery.isPending && plan.suite_ids.length > 0 ? (
            <SkeletonRows rows={3} />
          ) : suitesQuery.error ? (
            <ErrorState error={suitesQuery.error} onRetry={() => void suitesQuery.refetch()} />
          ) : planSlots.length === 0 ? (
            <EmptyState title="没有读到计划项" message="计划引用的套件没有返回执行项。" />
          ) : (
            planSlots.map((slot) => (
              <PlanSlotRow
                key={slot.position}
                slot={slot}
                binding={slotBindings[slot.position]}
                envName={
                  (envQuery.data?.items ?? []).find((e) => e.id === slot.environment_id)?.name ??
                  null
                }
                onChangeId={(v) => setSlotBindings((prev) => ({
                  ...prev, [slot.position]: { artifact_id: v, digest: '' },
                }))}
                onResolve={() => void resolveSlot(slot)}
              />
            ))
          )}
        </div>
      ) : (
        <div className="stack stack--tight" style={{ marginTop: 'var(--gap-form-group)' }}>
          <div className="row row--between" style={{ flexWrap: 'wrap', gap: 'var(--sp-2)' }}>
            <strong className="small">
              批准绑定 bindings（{bindings.length}）
            </strong>
            <button
              type="button"
              className="btn btn--sm"
              disabled={bindings.length >= (sourceKind === 'SINGLE' ? 1 : 24)}
              onClick={() => setBindings((p) => [...p, { artifact_id: '', digest: '' }])}
            >
              <Plus size={13} aria-hidden /> 添加
            </button>
          </div>

          <p className="small muted">
            按执行顺序提交每个工件 ID 与已批准的 digest。
            digest 来自对应的审批页：API 预检在
            <Link to="/api/flows"> 业务流与预检</Link>，Web 脚本在
            <Link to="/web/scripts"> 脚本审核</Link>。
          </p>

          {bindings.length === 0 ? (
            <EmptyState
              title="还没有绑定"
              message="计划执行需要显式提交每个待执行工件的批准 digest，后端不会代为推断。"
            />
          ) : (
            bindings.map((b, i) => (
              <div className="row" style={{ gap: 'var(--sp-3)', alignItems: 'flex-end' }} key={i}>
                <div style={{ flex: '1 1 220px' }}>
                  <TextField
                    label={`工件 ID #${i + 1}`}
                    required
                    mono
                    value={b.artifact_id}
                    onChange={(v) =>
                      setBindings((prev) =>
                        prev.map((x, j) => (j === i ? { ...x, artifact_id: v } : x)),
                      )
                    }
                  />
                </div>
                <div style={{ flex: '1 1 220px' }}>
                  <TextField
                    label="已批准 digest"
                    required
                    mono
                    value={b.digest}
                    onChange={(v) =>
                      setBindings((prev) => prev.map((x, j) => (j === i ? { ...x, digest: v } : x)))
                    }
                  />
                </div>
                <button
                  type="button"
                  className="btn btn--sm btn--ghost"
                  aria-label={`删除绑定 ${i + 1}`}
                  onClick={() => setBindings((prev) => prev.filter((_, j) => j !== i))}
                >
                  <Trash2 size={13} aria-hidden />
                </button>
              </div>
            ))
          )}
        </div>
      )}

      {sourceKind === 'PLAN' && planSlots.length > 0 && <section className="stack">
        <label><input type="checkbox" checked={grouped} onChange={e => setGrouped(e.target.checked)} /> 分阶段执行</label>
        {grouped && <p className="small">每阶段等待全部分支结束。仅只读集合可并行或重复。补偿项需独立审批。展开后 {total} / 24 项。</p>}
        {stages.map(({ start, width, repeat, when, max }, index) => {
          const change = (patch: Partial<Stage>) => setSettings(prev => ({
            ...prev, [start]: { width, repeat, when, ...patch },
          }))
          return <div className="row" key={start}>
            <strong>阶段 {index + 1} · 从第 {start + 1} 项起</strong>
            {max > 1 && <label>并行数 <select className="input" value={width}
              onChange={e => change({ width: Number(e.target.value) })}>
              {Array.from({ length: max }, (_, i) => <option key={i}>{i + 1}</option>)}
            </select></label>}
            {max > 0 && when !== 'FAILURE' && <label>轮数 <select className="input" value={repeat}
              onChange={e => change({ repeat: Number(e.target.value) })}>
              {[1, 2, 3, 4, 5].map(n => <option key={n}>{n}</option>)}
            </select></label>}
            {start > 0 && <label>执行条件 <select className="input" value={when}
              onChange={e => change({ when: e.target.value as Stage['when'], repeat: 1 })}>
              <option value="ALWAYS">按计划失败策略</option>
              <option value="SUCCESS">此前均成功</option>
              {start === planSlots.length - 1 && <option value="FAILURE">此前失败时补偿</option>}
            </select></label>}
          </div>
        })}
      </section>}
      <div style={{ marginTop: 'var(--gap-form-group)' }}>
        <TextField
          label="幂等键 Idempotency-Key"
          required
          mono
          value={key}
          onChange={setKey}
          hint="同键同请求返回同一 task_id；同键异请求返回 409 IDEMPOTENCY_CONFLICT。"
        />
      </div>
    </Modal>
  )
}

/**
 * 一个计划执行位置的绑定行：展示套件顺序、类型、版本与环境，
 * 等待填入已批准的预检或 Web 脚本 ID，再由详情接口解析 digest 与审批状态。
 */
function PlanSlotRow({
  slot,
  binding,
  envName,
  onChangeId,
  onResolve,
}: {
  slot: PlanSlot
  binding: SlotBinding | undefined
  envName: string | null
  onChangeId: (value: string) => void
  onResolve: () => void
}) {
  const artifactId = binding?.artifact_id ?? ''
  const digest = binding?.digest ?? ''
  const expired = useExpired(binding?.expires_at)
  const approved = binding?.approval_status === 'APPROVED'
  const prefix = slot.kind === 'API' ? 'pre_' : slot.kind === 'POSTMAN' ? 'compat_' : 'web_'

  return (
    <div
      className="stack stack--tight"
      style={{
        padding: 'var(--sp-3)',
        border: '1px solid var(--border-default)',
        borderRadius: 'var(--radius-control)',
        background: 'var(--bg-inset)',
      }}
    >
      <div className="row" style={{ gap: 'var(--sp-3)', flexWrap: 'wrap' }}>
        <span className="chip tabular">#{slot.position}</span>
        <span className="chip">{slot.kind}</span>
        <code className="mono micro truncate" style={{ maxWidth: 240 }}>
          {slot.version_id}
        </code>
        <span className="small muted truncate" style={{ maxWidth: 220 }}>
          {slot.suite_name} r{slot.suite_revision}
        </span>
        <span className="small muted truncate" style={{ maxWidth: 220 }}>
          环境 {envName ?? slot.environment_id}
        </span>
        {slot.timeout_seconds != null ? (
          <span className="small muted">{slot.kind === 'POSTMAN' && !binding?.collectionTimeout ? '套件上限' : '超时'} {Math.min(slot.timeout_seconds, binding?.collectionTimeout ?? slot.timeout_seconds)}s</span>
        ) : null}
      </div>

      <div className="row" style={{ gap: 'var(--sp-3)', alignItems: 'flex-end' }}>
        <div style={{ flex: '1 1 260px', minWidth: 0 }}>
          <TextField
            label={`已批准工件 ID（${prefix}…）`}
            required
            mono
            value={artifactId}
            onChange={onChangeId}
            placeholder={`${prefix}…`}
          />
        </div>
        <button
          type="button"
          className="btn btn--sm"
          disabled={artifactId.trim().length === 0 || binding?.resolving}
          onClick={onResolve}
        >
          <Search size={13} aria-hidden /> {binding?.resolving ? '解析中…' : '解析'}
        </button>
      </div>

      {binding?.error ? (
        <p className="small" style={{ color: 'var(--status-danger)' }} role="alert">
          {binding.error}
        </p>
      ) : digest ? (
        <div className="row" style={{ gap: 'var(--sp-3)', flexWrap: 'wrap' }}>
          <span className="small muted">digest</span>
          <code className="mono micro truncate" style={{ maxWidth: 300 }}>
            {digest}
          </code>
          {binding?.artifact_status ? <StatusBadge status={binding.artifact_status} /> : null}
          {binding?.approval_status && slot.kind !== 'POSTMAN' ? (
            <span className="chip">审批 {binding.approval_status}</span>
          ) : null}
          {binding?.expires_at ? (
            <span className="small muted">
              有效期至 <Timestamp value={binding.expires_at} />
            </span>
          ) : null}
          {!approved || expired ? (
            <span className="small" style={{ color: 'var(--status-warning)' }}>
              {expired
                ? '批准已过有效期（30 分钟），提交会被后端拒绝，需要重新批准。'
                : '该工件当前不是 APPROVED，提交会被后端拒绝。'}
            </span>
          ) : null}
        </div>
      ) : (
        <p className="small muted">
          填入 ID 后点「解析」，由
          <code className="micro">
            {slot.kind === 'API' ? ' GET /preflight-runs/{id}' : slot.kind === 'POSTMAN' ? ' GET /compatibility-runs/{id}' : ' GET /web-scripts/{id}'}
          </code>
          取回 digest。
        </p>
      )}
    </div>
  )
}
