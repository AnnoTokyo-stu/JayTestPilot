/*
 * 通知入口与 Agent 任务入口。
 * 后端没有通知推送接口，也没有 Agent 会话接口（无 /agent-* 路由）。
 * 因此这两个抽屉都从同一真实来源派生：`GET /tasks`。
 *   - 通知：需要人工处理的任务（待审批、失败、取消请求中）。
 *   - Agent 任务：Agent 与本机操作者共用的同一任务流水线。
 * 两处都显式说明来源与受限范围，不做轮询假装实时推送。
 */

import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { RefreshCw } from 'lucide-react'
import { tasks as taskApi } from '../api/services'
import type { Task } from '../api/types'
import { useUi } from '../app/store'
import { Drawer } from '../components/Overlay'
import { EmptyState, ErrorState, GapNotice, LoadingState } from '../components/States'
import { IdChip, Timestamp } from '../components/Primitives'
import { StatusBadge } from '../components/StatusBadge'

/** 需要人工处理的任务状态。 */
const ATTENTION = new Set(['PENDING_APPROVAL', 'PENDING_REVIEW', 'FAILED', 'BLOCKED'])

export function useAttentionTasks() {
  const { projectId } = useUi()
  const query = useQuery({
    queryKey: ['tasks', 'attention', projectId],
    queryFn: () => taskApi.list({ projectId: projectId ?? undefined, pageSize: 100 }),
    staleTime: 15_000,
  })
  const items = (query.data?.items ?? []).filter(
    (t) => ATTENTION.has(t.status.toUpperCase()) || t.cancel_requested === true,
  )
  return { ...query, attention: items }
}

function TaskRow({ task }: { task: Task }) {
  return (
    <li
      className="card"
      style={{ listStyle: 'none', padding: 'var(--sp-3) var(--sp-4)', boxShadow: 'none' }}
    >
      <div className="row row--between" style={{ gap: 'var(--sp-3)' }}>
        <div className="stack stack--tight" style={{ minWidth: 0, gap: 'var(--sp-1)' }}>
          <div className="row" style={{ gap: 'var(--sp-2)' }}>
            <StatusBadge status={task.status} />
            <span className="small">{task.task_type}</span>
          </div>
          <IdChip value={task.task_id} href={`/exec/tasks?task=${task.task_id}`} />
          <div className="muted micro row" style={{ gap: 'var(--sp-2)' }}>
            <Timestamp value={task.updated_at} />
            {task.reason_code ? <code className="chip">{task.reason_code}</code> : null}
            {task.cancel_requested ? <span className="badge badge--warning">已请求取消</span> : null}
            {task.requires_approval && !task.approval ? (
              <span className="badge badge--warning">需审批</span>
            ) : null}
          </div>
        </div>
      </div>
    </li>
  )
}

export function NotificationsDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { projectId } = useUi()
  const { attention, isPending, error, refetch, isFetching } = useAttentionTasks()

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="通知中心"
      subtitle={
        projectId ? '当前项目内需要人工处理的任务' : '全部项目中需要人工处理的任务'
      }
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={() => void refetch()}>
            <RefreshCw size={13} aria-hidden /> {isFetching ? '刷新中…' : '刷新'}
          </button>
          <Link to="/exec/tasks" className="btn btn--sm btn--primary" onClick={onClose}>
            打开执行中心
          </Link>
        </>
      }
    >
      <div className="stack">
        <GapNotice
          items={[
            '点击刷新查看最新任务。',
            '只统计状态为待审批、待审核、失败、被阻止，或已请求取消的任务。',
          ]}
          title="数据来源"
        />

        {error ? (
          <ErrorState error={error} onRetry={() => void refetch()} />
        ) : isPending ? (
          <LoadingState />
        ) : attention.length === 0 ? (
          <EmptyState
            title="没有待处理项"
            message="当前范围内没有待审批、失败或请求取消的任务。"
          />
        ) : (
          <ul className="stack stack--tight" style={{ margin: 0, padding: 0 }}>
            {attention.map((t) => (
              <TaskRow key={t.task_id} task={t} />
            ))}
          </ul>
        )}
      </div>
    </Drawer>
  )
}

export function AgentDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { projectId } = useUi()
  const { data, isPending, error, refetch, isFetching } = useQuery({
    queryKey: ['tasks', 'recent', projectId],
    queryFn: () => taskApi.list({ projectId: projectId ?? undefined, pageSize: 15 }),
    staleTime: 15_000,
    enabled: open,
  })

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="Agent 任务"
      subtitle="查看工作台和 DeepSeek Harness 发起的任务"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={() => void refetch()}>
            <RefreshCw size={13} aria-hidden /> {isFetching ? '刷新中…' : '刷新'}
          </button>
          <Link to="/ai/agent" className="btn btn--sm btn--primary" onClick={onClose}>
            打开 Agent 任务页
          </Link>
        </>
      }
    >
      <div className="stack">
        <GapNotice
          items={[
            '请在 DeepSeek Harness 中与智能体对话。',
            '可通过相同的任务 ID 核对执行结果。',
          ]}
          title="可用范围"
        />

        {error ? (
          <ErrorState error={error} onRetry={() => void refetch()} />
        ) : isPending ? (
          <LoadingState />
        ) : (data?.items.length ?? 0) === 0 ? (
          <EmptyState title="暂无任务" message="当前范围内还没有任务记录。" />
        ) : (
          <ul className="stack stack--tight" style={{ margin: 0, padding: 0 }}>
            {data!.items.map((t) => (
              <TaskRow key={t.task_id} task={t} />
            ))}
          </ul>
        )}
      </div>
    </Drawer>
  )
}
