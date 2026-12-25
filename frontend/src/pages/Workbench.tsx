/* 工作台：项目、环境与任务的真实汇总。按当前项目上下文过滤。 */

import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { RefreshCw } from 'lucide-react'
import type { Task } from '../api/types'
import { tasks as taskApi } from '../api/services'
import { findModule, STATUS_LABEL } from '../app/modules'
import { useUi } from '../app/store'
import { useEnvironmentsQuery, useProjectsQuery } from '../shell/ContextPickers'
import { Bars, Card, Kpi } from '../components/Primitives'
import { EmptyState, ErrorState, GapNotice, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'

const MODULE = findModule('workbench.overview')!

const TYPES: Record<string, string> = {
  web_case_run: 'Web 用例', api_business_flow_run: 'API 业务流', web_snapshot: '页面快照',
  postman_plan_run: 'Postman 集合', plan_run: '测试计划',
}

function taskLink(task: Task) {
  return `/exec/tasks?task=${task.task_id}`
}

function latestRun(task: Task) {
  const id = task.run_ids?.at(-1)
  return id ? `/exec/runs/${id}?project=${task.project_id}` : null
}

const TERMINAL = new Set(['SUCCEEDED', 'FAILED', 'CANCELLED', 'SKIPPED'])

export function WorkbenchPage() {
  const { projectId } = useUi()
  const projectsQuery = useProjectsQuery()
  const envQuery = useEnvironmentsQuery(projectId)

  const tasksQuery = useQuery({
    queryKey: ['tasks', 'workbench', projectId],
    queryFn: () => taskApi.list({ projectId: projectId ?? undefined, pageSize: 100 }),
    staleTime: 15_000,
  })

  const items = tasksQuery.data?.items ?? []
  const total = tasksQuery.data?.total ?? 0

  const byStatus = items.reduce<Record<string, number>>((acc, t) => {
    const k = t.status.toUpperCase()
    acc[k] = (acc[k] ?? 0) + 1
    return acc
  }, {})

  const byType = items.reduce<Record<string, number>>((acc, t) => {
    acc[t.task_type] = (acc[t.task_type] ?? 0) + 1
    return acc
  }, {})

  const finished = items.filter((t) => TERMINAL.has(t.status.toUpperCase()))
  const succeeded = byStatus.SUCCEEDED ?? 0
  const passRate = finished.length > 0 ? Math.round((succeeded / finished.length) * 100) : null

  const pendingApproval = items.filter((t) => t.requires_approval && !t.approval).length
  const inFlight = items.filter((t) => ['RUNNING', 'QUEUED'].includes(t.status.toUpperCase())).length

  const currentProject = projectsQuery.data?.items.find((p) => p.id === projectId)
  const recent = [...items]
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))

  const failure = recent.find(t => t.status === 'FAILED')
  const scope = currentProject?.name ?? projectId ?? '全部项目'
  const metric = (count: number) => tasksQuery.data ? count : '—'
  const refresh = () => {
    void tasksQuery.refetch()
    void projectsQuery.refetch()
    if (projectId) void envQuery.refetch()
  }

  const statusTones: Record<string, string> = {
    SUCCEEDED: 'success',
    FAILED: 'danger',
    CANCELLED: 'warning',
    SKIPPED: 'neutral',
    RUNNING: 'info',
    QUEUED: 'info',
  }

  return (
    <>
      <header className="overview-head">
        <div>
          <h1>{MODULE.title}</h1>
          <p className="muted small truncate" title={scope}>
            {scope} · {total > items.length ? `状态统计限最近 ${items.length} 条` : '当前任务概况'}
          </p>
        </div>
        <button type="button" className="btn btn--icon" aria-label="刷新" title="刷新" onClick={refresh}>
          <RefreshCw size={15} aria-hidden />
        </button>
        <Link className="btn btn--primary" to="/exec/tasks">进入执行中心</Link>
      </header>
      <div className="overview-stats">
        <div>{projectId ? '本项目任务' : '任务总数'}<strong>{metric(total)}</strong></div>
        <Link to="/exec/tasks?filter=approval">待审核<strong>{metric(pendingApproval)}</strong></Link>
        <div>执行中<strong>{metric(inFlight)}</strong></div>
        <div>已结束<strong>{metric(finished.length)}</strong></div>
      </div>
      <div className="overview-body">
        <section className="recent-tasks">
          <div className="row row--between">
            <h2>最近任务</h2>
            <Link to="/exec/tasks">全部任务</Link>
          </div>
          {tasksQuery.error ? <ErrorState error={tasksQuery.error} onRetry={refresh} />
            : tasksQuery.isPending ? <SkeletonRows />
            : !recent.length ? <EmptyState title="暂无任务" message="当前范围内还没有任务记录。"
                action={<Link to="/api/flows">前往 API 业务流</Link>} />
            : <div className="recent-list">
                <div className="recent-labels muted micro" aria-hidden>
                  <span>任务</span><span>类型</span><span>状态</span><span>更新时间</span><span>操作</span>
                </div>
                {recent.slice(0, 4).map(t => {
                  const run = latestRun(t)
                  return <div className="recent-row" key={t.task_id}>
                    <Link className="truncate" title={t.task_id} to={taskLink(t)}>{t.task_id}</Link>
                    <span className="muted truncate" title={t.task_type}>{TYPES[t.task_type] ?? t.task_type}</span>
                    <StatusBadge status={t.status} title={t.reason_code ?? t.status} />
                    <time className="muted" dateTime={t.updated_at} title={new Date(t.updated_at).toLocaleString()}>
                      {new Date(t.updated_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                    </time>
                    <Link to={run ?? taskLink(t)}>{run ? t.status === 'FAILED' ? '查看证据' : '查看运行' : '查看任务'}</Link>
                  </div>
                })}
              </div>}
        </section>
        <Link className="overview-mobile btn btn--primary" to="/exec/tasks">进入执行中心</Link>
        {failure && <section className="last-failure">
          <div className="row row--between"><h2>最近失败</h2><StatusBadge status={failure.status} /></div>
          <h3 className="truncate" title={failure.task_id}>{failure.task_id}</h3>
          <p className="muted">{TYPES[failure.task_type] ?? failure.task_type}</p>
          <code>{failure.reason_code ?? '未返回原因码'}</code>
          <Link className="btn" to={latestRun(failure) ?? taskLink(failure)}>
            {latestRun(failure) ? '查看失败证据' : '查看失败任务'}
          </Link>
        </section>}
      </div>
      <nav className="test-links" aria-label="测试入口">
        {['api.collections', 'web.scripts', 'ext.app', 'ext.mini', 'ext.perf', 'ext.jmeter', 'ai.evaluation']
          .map(id => findModule(id)!).map(item => (
            <Link key={item.id} to={item.route}>
              <strong>{item.title}</strong>
              <span className="small muted">{STATUS_LABEL[item.status]}</span>
            </Link>
          ))}
      </nav>

      {projectsQuery.isError && (
        <ErrorState error={projectsQuery.error} onRetry={() => void projectsQuery.refetch()} />
      )}
      {projectId && envQuery.isError && (
        <ErrorState error={envQuery.error} onRetry={() => void envQuery.refetch()} />
      )}
      <div className="grid grid--kpi">
        <Kpi
          label="项目总数"
          value={projectsQuery.data?.total ?? '—'}
          note={
            projectsQuery.data
              ? `可选项目 ${projectsQuery.data.items.length} 个`
              : projectsQuery.isError ? '项目读取失败' : '正在读取项目'
          }
        />
        <Kpi
          label={projectId ? '本项目环境' : '环境'}
          value={projectId ? (envQuery.data?.total ?? '—') : '需选项目'}
          note={
            projectId
              ? !envQuery.data ? (envQuery.isError ? '环境读取失败' : '正在读取环境')
                : `${envQuery.data.items.filter((e) => e.allow_dynamic_actions).length ?? 0} 个允许写操作`
              : '环境按项目查询'
          }
        />
        <Kpi
          label="终态通过率"
          value={passRate === null ? '—' : `${passRate}%`}
          note={
            finished.length > 0
              ? `${succeeded} / ${finished.length} 个终态任务成功`
              : '已加载范围内还没有终态任务'
          }
        />
      </div>

      <div className="grid grid--half">
        <Card title="任务状态分布" hint={`基于已加载的 ${items.length} 条任务。`}>
          {tasksQuery.error ? (
            <ErrorState error={tasksQuery.error} onRetry={() => void tasksQuery.refetch()} />
          ) : tasksQuery.isPending ? (
            <SkeletonRows rows={4} />
          ) : items.length === 0 ? (
            <EmptyState title="暂无任务" message="当前范围内还没有任务记录。" />
          ) : (
            <Bars
              rows={Object.entries(byStatus)
                .sort((a, b) => b[1] - a[1])
                .map(([k, v]) => ({
                  label: k,
                  value: v,
                  total: items.length,
                  tone: statusTones[k] ?? 'neutral',
                }))}
            />
          )}
        </Card>

        <Card title="任务类型分布" hint="API 业务流、Web 用例、页面快照与计划执行。">
          {tasksQuery.isPending ? (
            <SkeletonRows rows={3} />
          ) : items.length === 0 ? (
            <EmptyState title="暂无任务" />
          ) : (
            <Bars
              rows={Object.entries(byType)
                .sort((a, b) => b[1] - a[1])
                .map(([k, v]) => ({ label: k, value: v, total: items.length, tone: 'accent' }))}
            />
          )}
        </Card>
      </div>

      <GapNotice items={MODULE.restGaps ?? []} />
    </>
  )
}
