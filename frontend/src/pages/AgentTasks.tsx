import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Plus, RefreshCw } from 'lucide-react'
import { tasks as taskApi } from '../api/services'
import type { Task } from '../api/types'
import { errorText, newIdempotencyKey } from '../api/client'
import { findModule } from '../app/modules'
import { useUi } from '../app/store'
import { useEnvironmentsQuery } from '../shell/ContextPickers'
import { DataTable, type Column } from '../components/DataTable'
import { Modal } from '../components/Overlay'
import { JsonField, SelectField, TextField, isValidJson, parseJsonOr } from '../components/Form'
import { Card, IdChip, PageHeader, Timestamp } from '../components/Primitives'
import { AgentWorkspace } from './AgentWorkspace'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/Toast'
import { RequireProject } from './Shared'

const MODULE = findModule('ai.agent')!

/**
 * 后端 TaskCreate 把 task_type 定义为自由字符串（无 enum），
 * 这里列出本机后端实际出现过的取值作为候选，不代表完整白名单。
 */
const OBSERVED_TASK_TYPES = [
  'api_business_flow_run',
  'web_case_run',
  'web_snapshot',
  'noop_probe',
]

export function AgentTasksPage() {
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
  const [page, setPage] = useState(1)
  const [createOpen, setCreateOpen] = useState(false)

  const query = useQuery({
    queryKey: ['tasks', projectId, page, 'agent'],
    queryFn: () => taskApi.list({ projectId, page, pageSize: 25 }),
  })

  const create = useMutation({
    mutationFn: (vars: {
      body: Parameters<typeof taskApi.create>[0]
      key: string
    }) => taskApi.create(vars.body, vars.key),
    onSuccess: ({ status, data }) => {
      toast.success(
        status === 202 ? `任务已创建：${data.task_id}` : `同一幂等键已存在任务：${data.task_id}`,
      )
      void qc.invalidateQueries({ queryKey: ['tasks'] })
      setCreateOpen(false)
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const columns: Column<Task>[] = [
    {
      key: 'status',
      header: '状态',
      sortable: true,
      text: (t) => t.status,
      render: (t) => <StatusBadge status={t.status} />,
    },
    {
      key: 'type',
      header: '任务类型',
      sortable: true,
      text: (t) => t.task_type,
      render: (t) => <span className="chip">{t.task_type}</span>,
    },
    {
      key: 'id',
      header: 'task_id',
      text: (t) => t.task_id,
      render: (t) => <IdChip value={t.task_id} href={`/exec/tasks?task=${t.task_id}`} />,
    },
    {
      key: 'env',
      header: '环境',
      optional: true,
      text: (t) => t.environment_id,
      render: (t) => (
        <code className="chip truncate" style={{ maxWidth: 150 }}>
          {t.environment_id}
        </code>
      ),
    },
    {
      key: 'reason',
      header: '原因码',
      optional: true,
      text: (t) => t.reason_code ?? '',
      render: (t) =>
        t.reason_code ? (
          <code className="chip">{t.reason_code}</code>
        ) : (
          <span className="muted micro">—</span>
        ),
    },
    {
      key: 'created',
      header: '创建时间',
      sortable: true,
      text: (t) => t.created_at,
      render: (t) => <Timestamp value={t.created_at} />,
    },
  ]

  return (
    <>
      <AgentWorkspace key={projectId} project={projectId} />

      <Card
        title="任务记录"
        hint="工作台与 DeepSeek Harness 共享任务记录。"
        actions={
          <>
            <button type="button" className="btn btn--sm" onClick={() => void query.refetch()}>
              <RefreshCw size={13} aria-hidden /> 刷新
            </button>
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setCreateOpen(true)}
            >
              <Plus size={13} aria-hidden /> 创建任务
            </button>
          </>
        }
        padded={false}
      >
        <DataTable
          rows={query.data?.items ?? []}
          columns={columns}
          rowKey={(t) => t.task_id}
          loading={query.isPending}
          error={query.error}
          onRetry={() => void query.refetch()}
          searchPlaceholder="按状态、类型或 task_id 过滤"
          emptyMessage="该项目还没有任务。可在此创建，或由 Agent 侧通过 MCP 创建。"
          pagination={
            query.data
              ? {
                  page: query.data.page,
                  pageSize: query.data.page_size,
                  total: query.data.total,
                  onPageChange: setPage,
                }
              : undefined
          }
        />
      </Card>

      <Card title="审批与下钻">
        <p className="small">
          任务的审批、取消、安全重试与步骤证据统一在
          <Link to="/exec/tasks"> 执行中心</Link>
          完成：Dashboard 发起的任务与 Agent 发起的任务走同一套审批口径，用同一 task_id 核对终态与证据。
        </p>
      </Card>

      <CreateTaskModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        projectId={projectId}
        pending={create.isPending}
        onSubmit={(body, key) => create.mutate({ body: { ...body, project_id: projectId }, key })}
      />
    </>
  )
}

function CreateTaskModal({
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
  onSubmit: (
    body: { environment_id: string; task_type: string; payload?: Record<string, unknown> },
    key: string,
  ) => void
}) {
  const { environmentId } = useUi()
  const envQuery = useEnvironmentsQuery(projectId)
  const [envId, setEnvId] = useState(environmentId ?? '')
  const [taskType, setTaskType] = useState(OBSERVED_TASK_TYPES[0])
  const [payload, setPayload] = useState('{}')
  const [key, setKey] = useState(() => newIdempotencyKey('task'))

  const payloadOk = isValidJson(payload, false)
  const ok = envId.length > 0 && taskType.length > 0 && payloadOk && key.trim().length > 0

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="创建任务"
      subtitle="与 Agent 侧 MCP 调用等价：相同的任务类型、环境与幂等键语义。"
      width="min(680px, 100%)"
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
              onSubmit(
                {
                  environment_id: envId,
                  task_type: taskType,
                  payload: parseJsonOr<Record<string, unknown>>(payload, {}),
                },
                key.trim(),
              )
            }
          >
            {pending ? '提交中…' : '创建任务'}
          </button>
        </>
      }
    >
      <SelectField
        label="运行环境"
        required
        value={envId}
        onChange={setEnvId}
        placeholder="选择环境"
        options={(envQuery.data?.items ?? []).map((e) => ({
          value: e.id,
          label: `${e.name} · ${e.base_url}`,
        }))}
      />
      <SelectField
        label="任务类型 task_type"
        required
        value={taskType}
        onChange={setTaskType}
        options={OBSERVED_TASK_TYPES.map((t) => ({ value: t, label: t }))}
        hint="选择任务类型，并填写对应的必填参数。"
      />
      <JsonField
        label="任务参数 payload"
        value={payload}
        onChange={setPayload}
        rows={8}
        hint="按任务类型填写。例如 web_snapshot 需要目标页面，api_business_flow_run 需要业务流版本。"
      />
      <TextField
        label="幂等键 Idempotency-Key"
        required
        mono
        value={key}
        onChange={setKey}
        hint="同键同请求返回同一 task_id；同键异请求返回 409 IDEMPOTENCY_CONFLICT。"
      />
    </Modal>
  )
}
