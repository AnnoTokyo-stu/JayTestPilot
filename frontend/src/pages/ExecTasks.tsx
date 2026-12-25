/*
 * 执行中心。
 * GET /tasks（支持 project_id / status / task_type 过滤与分页）、GET /tasks/{id}、
 * POST /tasks/{id}/approve、/cancel、/retry
 */

import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { Ban, RefreshCw, RotateCcw, ShieldCheck } from 'lucide-react'
import { tasks as taskApi } from '../api/services'
import type { Task } from '../api/types'
import { errorText } from '../api/client'
import { findModule } from '../app/modules'
import { useUi } from '../app/store'
import { DataTable, type Column } from '../components/DataTable'
import { Drawer, Modal } from '../components/Overlay'
import { TextAreaField, TextField } from '../components/Form'
import { Card, DefList, IdChip, PageHeader, Timestamp } from '../components/Primitives'
import { EmptyState, ErrorState, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/Toast'

const MODULE = findModule('exec.tasks')!

const STATUS_OPTIONS = [
  'PENDING_APPROVAL',
  'QUEUED',
  'RUNNING',
  'SUCCEEDED',
  'FAILED',
  'CANCELLED',
  'SKIPPED',
]

const TYPE_OPTIONS = ['api_business_flow_run', 'web_case_run', 'postman_plan_run', 'web_snapshot', 'plan_run']

export function ExecTasksPage() {
  const toast = useToast()
  const qc = useQueryClient()
  const { projectId } = useUi()
  const [params, setParams] = useSearchParams()
  const [status, setStatus] = useState('')
  const [taskType, setTaskType] = useState('')
  const [page, setPage] = useState(1)
  const [approveTarget, setApproveTarget] = useState<Task | null>(null)

  const onlyApproval = params.get('filter') === 'approval'
  const focusedId = params.get('task')

  const listQuery = useQuery({
    queryKey: ['tasks', 'list', projectId, status, taskType, page],
    queryFn: () =>
      taskApi.list({
        projectId: projectId ?? undefined,
        status: status || undefined,
        taskType: taskType || undefined,
        page,
        pageSize: 25,
      }),
  })

  const detailQuery = useQuery({
    queryKey: ['task', focusedId, projectId],
    queryFn: () => taskApi.get(focusedId!, projectId ?? undefined),
    enabled: Boolean(focusedId),
  })

  function invalidate() {
    void qc.invalidateQueries({ queryKey: ['tasks'] })
    void qc.invalidateQueries({ queryKey: ['task'] })
  }

  const approve = useMutation({
    mutationFn: (vars: {
      taskId: string
      projectId: string
      approver: string
      version: string
      note: string | null
    }) =>
      taskApi.approve(vars.taskId, vars.projectId, {
        approver: vars.approver,
        approved_execution_version: vars.version,
        note: vars.note,
      }),
    onSuccess: (t) => {
      toast.success(`任务已审批：${t.task_id}`)
      invalidate()
      setApproveTarget(null)
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const cancel = useMutation({
    mutationFn: (vars: { taskId: string; projectId: string }) =>
      taskApi.cancel(vars.taskId, vars.projectId),
    onSuccess: (t) => {
      toast.info(`已申请取消：${t.task_id}（状态 ${t.status}）`)
      invalidate()
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const retry = useMutation({
    mutationFn: (vars: { taskId: string; projectId: string }) =>
      taskApi.retry(vars.taskId, vars.projectId),
    onSuccess: (t) => {
      toast.success(`已重试：${t.task_id}（第 ${t.attempt_count} 次尝试）`)
      invalidate()
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const rawRows = listQuery.data?.items ?? []
  const rows = onlyApproval ? rawRows.filter((t) => t.requires_approval && !t.approval) : rawRows

  const columns: Column<Task>[] = [
    {
      key: 'status',
      header: '状态',
      sortable: true,
      text: (t) => t.status,
      render: (t) => (
        <span className="row" style={{ gap: 'var(--sp-1)', flexWrap: 'nowrap' }}>
          <StatusBadge status={t.status} title={t.reason_code ?? t.status} />
          {t.cancel_requested ? <span className="badge badge--warning">取消中</span> : null}
        </span>
      ),
    },
    {
      key: 'type',
      header: '类型',
      sortable: true,
      text: (t) => t.task_type,
      render: (t) => <span className="small nowrap">{t.task_type}</span>,
    },
    {
      key: 'task_id',
      header: '任务 ID',
      text: (t) => t.task_id,
      render: (t) => <IdChip value={t.task_id} />,
    },
    {
      key: 'approval',
      header: '审批',
      render: (t) =>
        !t.requires_approval ? (
          <span className="muted micro">不需要</span>
        ) : t.approval ? (
          <span className="stack" style={{ gap: 0 }}>
            <StatusBadge status="APPROVED" />
            <span className="muted micro">{t.approval.approver}</span>
          </span>
        ) : (
          <StatusBadge status="PENDING_APPROVAL" />
        ),
    },
    {
      key: 'attempts',
      header: '尝试',
      align: 'right',
      sortable: true,
      text: (t) => String(t.attempt_count),
      render: (t) => <span className="tabular small">{t.attempt_count}</span>,
    },
    {
      key: 'runs',
      header: '运行',
      render: (t) =>
        t.run_ids && t.run_ids.length > 0 ? (
          <span className="row" style={{ gap: 'var(--sp-1)' }}>
            {t.run_ids.map((r) => (
              <Link key={r} to={`/exec/runs/${r}`} className="chip" onClick={(e) => e.stopPropagation()}>
                {r.slice(0, 12)}…
              </Link>
            ))}
          </span>
        ) : (
          <span className="muted micro">无</span>
        ),
    },
    {
      key: 'env',
      header: '环境',
      optional: true,
      text: (t) => t.environment_id,
      render: (t) => (
        <span className="stack" style={{ gap: 0 }}>
          <code className="chip truncate" style={{ maxWidth: 160 }}>
            {t.environment_id}
          </code>
          {t.environment_version !== null ? (
            <span className="muted micro">快照 v{t.environment_version}</span>
          ) : null}
        </span>
      ),
    },
    {
      key: 'project',
      header: '项目',
      optional: true,
      text: (t) => t.project_id,
      render: (t) => (
        <code className="chip truncate" style={{ maxWidth: 150 }}>
          {t.project_id}
        </code>
      ),
    },
    {
      key: 'reason',
      header: '原因码',
      optional: true,
      text: (t) => t.reason_code ?? '',
      render: (t) => (t.reason_code ? <code className="chip">{t.reason_code}</code> : <span className="muted micro">—</span>),
    },
    {
      key: 'updated',
      header: '更新时间',
      sortable: true,
      text: (t) => t.updated_at,
      render: (t) => <Timestamp value={t.updated_at} />,
    },
  ]

  const focused = detailQuery.data

  return (
    <>
      <PageHeader
        module={MODULE}
        actions={
          <button type="button" className="btn btn--sm" onClick={() => void listQuery.refetch()}>
            <RefreshCw size={13} aria-hidden /> {listQuery.isFetching ? '刷新中…' : '刷新'}
          </button>
        }
      >
        {!projectId ? (
          <div className="muted small">
            未选择项目，显示全部项目的任务。审批、取消与重试需要项目上下文，操作前请先选择项目。
          </div>
        ) : null}
      </PageHeader>

      <Card padded={false}>
        <DataTable
          rows={rows}
          columns={columns}
          rowKey={(t) => t.task_id}
          loading={listQuery.isPending}
          error={listQuery.error}
          onRetry={() => void listQuery.refetch()}
          searchPlaceholder="按任务 ID、类型或原因码过滤"
          selectedKey={focusedId}
          onRowClick={(t) => setParams({ task: t.task_id })}
          filters={
            <>
              <select
                className="select"
                style={{ width: 'auto', minWidth: 150 }}
                value={status}
                aria-label="按状态过滤"
                onChange={(e) => {
                  setStatus(e.target.value)
                  setPage(1)
                }}
              >
                <option value="">全部状态</option>
                {STATUS_OPTIONS.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
              <select
                className="select"
                style={{ width: 'auto', minWidth: 170 }}
                value={taskType}
                aria-label="按类型过滤"
                onChange={(e) => {
                  setTaskType(e.target.value)
                  setPage(1)
                }}
              >
                <option value="">全部类型</option>
                {TYPE_OPTIONS.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
              {onlyApproval ? (
                <button type="button" className="btn btn--sm" onClick={() => setParams({})}>
                  清除「仅待审批」
                </button>
              ) : null}
            </>
          }
          emptyMessage={
            onlyApproval
              ? '当前页没有待审批任务。'
              : '当前范围内还没有任务。可从 API 业务流或 Web 脚本页发起执行。'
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
          footNote="状态与类型过滤由后端执行；文本检索在当前页内进行"
        />
      </Card>

      <Drawer
        open={Boolean(focusedId)}
        onClose={() => setParams({})}
        title="任务详情"
        subtitle={focused ? focused.task_type : undefined}
        footer={
          focused ? (
            <>
              {focused.requires_approval && !focused.approval ? (
                <button
                  type="button"
                  className="btn btn--sm btn--primary"
                  disabled={!projectId}
                  title={projectId ? undefined : '审批需要项目上下文'}
                  onClick={() => setApproveTarget(focused)}
                >
                  <ShieldCheck size={13} aria-hidden /> 审批
                </button>
              ) : null}
              <button
                type="button"
                className="btn btn--sm"
                disabled={
                  !projectId ||
                  cancel.isPending ||
                  ['SUCCEEDED', 'FAILED', 'CANCELLED', 'SKIPPED'].includes(
                    focused.status.toUpperCase(),
                  )
                }
                title={projectId ? '申请取消' : '取消需要项目上下文'}
                onClick={() =>
                  cancel.mutate({ taskId: focused.task_id, projectId: projectId! })
                }
              >
                <Ban size={13} aria-hidden /> 申请取消
              </button>
              <button
                type="button"
                className="btn btn--sm"
                disabled={!projectId || retry.isPending || focused.attempt_count >= 2}
                title="仅适用于已确认清理、未尝试启动的基础设施失败。最多两次尝试。"
                onClick={() => retry.mutate({ taskId: focused.task_id, projectId: projectId! })}
              >
                <RotateCcw size={13} aria-hidden /> 安全重试
              </button>
            </>
          ) : undefined
        }
      >
        {detailQuery.error ? (
          <ErrorState error={detailQuery.error} onRetry={() => void detailQuery.refetch()} />
        ) : detailQuery.isPending ? (
          <SkeletonRows rows={7} />
        ) : focused ? (
          <div className="stack">
            <DefList
              items={[
                ['任务 ID', <IdChip key="a" value={focused.task_id} />],
                ['状态', <StatusBadge key="s" status={focused.status} />],
                ['类型', focused.task_type],
                ['项目', <IdChip key="p" value={focused.project_id} />],
                ['环境', <IdChip key="e" value={focused.environment_id} />],
                ['环境快照', <IdChip key="es" value={focused.environment_snapshot_id} />],
                [
                  '环境版本',
                  focused.environment_version !== null ? `v${focused.environment_version}` : null,
                ],
                [
                  '幂等键',
                  <code key="i" className="mono micro">
                    {focused.idempotency_key}
                  </code>,
                ],
                ['需要审批', focused.requires_approval ? '是' : '否'],
                ['尝试次数', focused.attempt_count],
                [
                  '原因码',
                  focused.reason_code ? <code key="r" className="chip">{focused.reason_code}</code> : null,
                ],
                ['已请求取消', focused.cancel_requested ? '是' : '否'],
                ['创建时间', <Timestamp key="c" value={focused.created_at} />],
                ['更新时间', <Timestamp key="u" value={focused.updated_at} />],
              ]}
            />

            {focused.approval ? (
              <Card title="审批记录" hint="后端记录审批人与被批准的执行版本。">
                <DefList
                  items={[
                    ['审批人', focused.approval.approver],
                    [
                      '批准的执行版本',
                      <code key="v" className="mono micro">
                        {focused.approval.approved_execution_version}
                      </code>,
                    ],
                    ['批准时间', <Timestamp key="t" value={focused.approval.approved_at} />],
                    ['备注', focused.approval.note],
                  ]}
                />
              </Card>
            ) : null}

            <Card title="运行记录" hint="每次尝试单独记账，步骤与证据分别记录。">
              {focused.run_ids && focused.run_ids.length > 0 ? (
                <div className="stack stack--tight">
                  {focused.run_ids.map((r, i) => (
                    <div className="row row--between" key={r}>
                      <span className="row" style={{ gap: 'var(--sp-2)' }}>
                        <span className="muted micro">第 {i + 1} 次</span>
                        <code className="chip">{r}</code>
                      </span>
                      <Link to={`/exec/runs/${r}`} className="btn btn--sm">
                        查看步骤与证据
                      </Link>
                    </div>
                  ))}
                </div>
              ) : (
                <EmptyState
                  title="还没有运行记录"
                  message={
                    focused.requires_approval && !focused.approval
                      ? '该任务需要人工审批后才会执行。'
                      : '任务尚未进入执行阶段。'
                  }
                />
              )}
            </Card>

            {focused.task_type === 'plan_run' ? (
              <p className="small muted">
                计划执行的逐项结果在
                <Link to={`/manage/plans?run=${focused.task_id}`}> 测试计划页 </Link>
                查看（<code>GET /plan-runs/{'{task_id}'}</code>）。
              </p>
            ) : null}
          </div>
        ) : (
          <EmptyState title="未找到任务" />
        )}
      </Drawer>

      {approveTarget && projectId ? (
        <ApproveModal
          task={approveTarget}
          onClose={() => setApproveTarget(null)}
          pending={approve.isPending}
          onSubmit={(approver, version, note) =>
            approve.mutate({
              taskId: approveTarget.task_id,
              projectId,
              approver,
              version,
              note,
            })
          }
        />
      ) : null}
    </>
  )
}

function ApproveModal({
  task,
  onClose,
  pending,
  onSubmit,
}: {
  task: Task
  onClose: () => void
  pending: boolean
  onSubmit: (approver: string, version: string, note: string | null) => void
}) {
  const { operator } = useUi()
  const [approver, setApprover] = useState(operator)
  const [version, setVersion] = useState('')
  const [note, setNote] = useState('')

  const ok = approver.trim().length > 0 && version.trim().length > 0

  return (
    <Modal
      open
      onClose={onClose}
      title="审批任务"
      subtitle="后端会记录审批人与被批准的执行版本；执行前会重新校验有效授权。"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={!ok || pending}
            onClick={() => onSubmit(approver.trim(), version.trim(), note.trim() || null)}
          >
            {pending ? '提交中…' : '批准'}
          </button>
        </>
      }
    >
      <DefList
        items={[
          ['任务 ID', <code key="a" className="mono micro">{task.task_id}</code>],
          ['类型', task.task_type],
          ['状态', <StatusBadge key="s" status={task.status} />],
        ]}
      />
      <div style={{ marginTop: 'var(--gap-form-group)' }}>
        <TextField
          label="审批人 approver"
          required
          value={approver}
          onChange={setApprover}
          hint="审批记录将保留此标识。"
        />
        <TextField
          label="批准的执行版本 approved_execution_version"
          required
          mono
          value={version}
          onChange={setVersion}
          placeholder="预检或脚本的 digest"
          hint="必须与待执行资产的当前摘要一致，不一致时后端会拒绝。"
        />
        <TextAreaField label="备注" value={note} onChange={setNote} rows={3} />
      </div>
    </Modal>
  )
}
