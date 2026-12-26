import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useAccessSession } from '../api/access'
import { buildPath, request } from '../api/client'
import { findModule } from '../app/modules'
import { Card, DefList, PageHeader } from '../components/Primitives'
import { EmptyState, ErrorState, LoadingState } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { RequireProject } from './Shared'

type Run = {
  id: string; state: string; digest: string; cleanup: string | null; cancel_requested: boolean
  scenario: { engine?: string; script?: string[]; p99_ms?: number; min_rps?: number; vus: number; seconds: number; rate: number; expected_status: number; p95_ms: number; max_error_rate: number }
  node_count: number | null
  template_version: string
  result: { reason: string; alerts?: string[]; resources?: Reading[]; aggregate?: Aggregate; shards?: Shard[]; metrics?: {
    requests: number; requests_per_second: number; p95_ms: number | null; p99_ms?: number; error_rate: number | null
    checks: { passes?: number; fails?: number }; dropped_iterations: number
    thresholds: Record<string, Record<string, { ok: boolean }>>
  } } | null
}
type Aggregate = {
  requests: number; requests_per_second: number; error_rate: number | null
  dropped_iterations: number; max_node_p95_ms: number | null; complete: boolean
}
type Shard = {
  node_id: string; state: string; cleanup: string; rate: number; vus: number
  result: { reason: string; metrics?: { requests: number; p95_ms: number | null } }
}
const METRICS: Record<string, string> = {
  p99_ms: 'P99（毫秒）', max_node_p99_ms: '最高节点 P99（毫秒）',
  requests: '请求数', requests_per_second: '请求速率', error_rate: '错误率',
  dropped_iterations: '丢弃迭代', p95_ms: 'P95（毫秒）', max_node_p95_ms: '最高节点 P95（毫秒）',
}
const busy = (run: Run) => ['QUEUED', 'RUNNING'].includes(run.state)

export function PerformancePage() {
  return <>
    <PageHeader module={findModule('ext.perf')!} />
    <RequireProject>{({ projectId, environmentId }) =>
      <PerformanceBody key={projectId} projectId={projectId} environmentId={environmentId} />
    }</RequireProject>
  </>
}

function PerformanceBody({ projectId, environmentId }: { projectId: string; environmentId: string | null }) {
  const cache = useQueryClient()
  const [page, setPage] = useState(1)
  const [engine, setEngine] = useState('k6')
  const access = useAccessSession().data
  const role = access?.mode === 'enterprise' ? access.project_roles?.[projectId] : access?.role
  const canRun = role === 'admin' || role === 'operator'
  const canReview = role === 'admin' || role === 'reviewer'
  const project = { project_id: projectId }
  const api = '/performance-runs'
  const record = useQuery({
    queryKey: ['performance', projectId, page],
    queryFn: () => request<{ enabled: boolean; cluster_enabled: boolean; items: Run[]; has_more: boolean }>(api, {
      query: { ...project, page },
    }),
    refetchInterval: (query) => query.state.data?.items.some(busy) ? 1500 : false,
  })
  const refresh = () => { void cache.invalidateQueries({ queryKey: ['performance', projectId] }) }
  const create = useMutation({
    mutationFn: (fields: FormData) => {
      const nodeCount = Number(fields.get('node_count')) || null
      fields.delete('node_count')
      const script = String(fields.get('script') || '/openapi.json').split(',')
      fields.delete('script')
      return request<Run>(api, {
        method: 'POST',
        body: {
          ...project, environment_id: environmentId, node_count: nodeCount,
          scenario: { engine, script, ...Object.fromEntries([...fields.entries()].map(([key, value]) => [key, Number(value)])) },
        },
      })
    }, onSuccess: refresh,
  })
  const action = useMutation({
    mutationFn: ({ kind, run }: { kind: 'approve' | 'start' | 'cancel'; run: Run }) => request(
      `${api}/${run.id}/${kind}`, { method: 'POST', body: kind === 'approve'
        ? { ...project, digest: run.digest } : project },
    ), onSuccess: refresh,
  })
  return <>
    {record.data && !record.data.enabled && <Card title="性能测试未启用">
      <p>部署管理员可为隔离合成环境启用性能执行器。</p>
    </Card>}
    {record.data?.enabled && canRun && <Card title="新建性能场景">
      {environmentId ? <form className="stack" onSubmit={(event) => {
        event.preventDefault()
        create.mutate(new FormData(event.currentTarget))
      }}>
        <p className="small">默认请求当前合成环境的 GET /openapi.json。多节点共享此处填写的总请求速率与虚拟用户数。</p>
        <div className="row">
          <label>负载引擎 <select className="input" value={engine} onChange={e => setEngine(e.target.value)}>
            <option value="k6">k6</option><option value="generic">通用脚本</option>
            <option value="jmeter">JMeter</option><option value="locust">Locust</option>
          </select></label>
          {engine === 'generic' && <label>只读步骤 <select className="input" name="script">
            <option value="/openapi.json">接口定义</option>
            <option value="/items/alpha,/items/beta">依次查询 alpha 和 beta</option>
          </select></label>}
        </div>
        {record.data.cluster_enabled && <label>运行节点 <select className="input" name="node_count" defaultValue="">
          <option value="">默认 Worker</option><option value="1">1 个专用 Worker</option><option value="2">2 个专用 Worker</option>
        </select></label>}
        <div className="row">
          <label>虚拟用户 <input className="input" name="vus" type="number" min={1} max={5} defaultValue={2} required /></label>
          <label>运行秒数 <input className="input" name="seconds" type="number" min={2} max={60} defaultValue={10} required /></label>
          <label>每秒请求 <input className="input" name="rate" type="number" min={1} max={10} defaultValue={3} required /></label>
        </div>
        <div className="row">
          <label>P95 上限（毫秒） <input className="input" name="p95_ms" type="number"
            min={1} max={5000} defaultValue={500} required /></label>
          <label>P99 上限（毫秒） <input className="input" name="p99_ms" type="number"
            min={1} max={30000} defaultValue={5000} required /></label>
        </div>
        <div className="row">
          <label>最低请求速率 <input className="input" name="min_rps" type="number"
            min={0} max={10} step={0.1} defaultValue={0} required /></label>
          <label>错误率上限 <input className="input" name="max_error_rate" type="number"
            min={0} max={1} step={0.01} defaultValue={0.05} required /></label>
          <label>预期状态 <select name="expected_status" className="input" defaultValue="200">
            <option value="200">200</option><option value="404">404</option>
          </select></label>
        </div>
        <div><button className="btn btn--primary" type="submit" disabled={create.isPending}>保存并提交审批</button></div>
        {create.error && <ErrorState error={create.error} />}
        {create.isSuccess && <p role="status">场景已提交审批。</p>}
      </form> : <EmptyState title="请先选择隔离测试环境" />}
    </Card>}
    <Card title="性能运行">
      {action.error && <ErrorState error={action.error} />}
      {record.error ? <ErrorState error={record.error} onRetry={() => void record.refetch()} />
        : !record.data ? <LoadingState />
          : !record.data.items.length ? <EmptyState title="暂无性能运行" />
            : <div className="stack">
              {record.data.items.map((run) => <section className="stack stack--tight" key={run.id}>
                <div className="row">
                  <StatusBadge status={run.state} />
                  <code>{run.id}</code>
                  <span className="small">{run.scenario.engine ?? 'k6'} · {run.scenario.vus} 用户 · {run.scenario.seconds} 秒 · {run.scenario.rate} 请求/秒
                    {run.node_count && <> · {run.node_count} 个专用 Worker</>}</span>
                </div>
                <p className="small">预期 HTTP {run.scenario.expected_status} · P95 ≤ {run.scenario.p95_ms} ms
                  {' · '}错误率 ≤ {run.scenario.max_error_rate * 100}%</p>
                <p className="small">{run.scenario.script?.join(' → ') ?? '/openapi.json'}
                  {run.scenario.p99_ms && <> · P99 ≤ {run.scenario.p99_ms} ms · 最低 {run.scenario.min_rps} 请求/秒</>}</p>
                {run.result?.alerts?.length ? <p role="alert">超限项 · {run.result.alerts.join('、')}</p> : null}
                {run.result?.resources && <ResourceHistory rows={run.result.resources} />}
                {run.result && <p className="small">结论 <code>{run.result.reason}</code>
                  {run.cleanup && <> · 清理 <code>{run.cleanup}</code></>}</p>}
                {run.result?.metrics && <RunMetrics metrics={run.result.metrics} />}
                {run.result?.aggregate && <PartitionMetrics aggregate={run.result.aggregate} shards={run.result.shards ?? []} />}
                {run.state === 'SUCCEEDED' && <BaselineComparison api={api} projectId={projectId} runId={run.id} />}
                <div className="row">
                  {canReview && run.state === 'PENDING_REVIEW' && <button className="btn btn--sm" type="button"
                    disabled={action.isPending || !record.data.enabled} onClick={() => action.mutate({ kind: 'approve', run })}>批准</button>}
                  {canRun && run.state === 'APPROVED' && <button className="btn btn--primary btn--sm" type="button"
                    disabled={action.isPending || !record.data.enabled} onClick={() => action.mutate({ kind: 'start', run })}>执行</button>}
                  {canRun && busy(run) && <button className="btn btn--sm" type="button"
                    disabled={action.isPending || run.cancel_requested}
                    onClick={() => action.mutate({ kind: 'cancel', run })}>{run.cancel_requested ? '取消中' : '取消'}</button>}
                  {run.result && <a href={buildPath(`${api}/${run.id}/summary`, project)} download>下载结果摘要</a>}
                </div>
              </section>)}
              {(page > 1 || record.data.has_more) && <div className="row">
                <button className="btn" type="button" disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</button>
                <button className="btn" type="button" disabled={!record.data.has_more} onClick={() => setPage(page + 1)}>下一页</button>
              </div>}
            </div>}
    </Card>
  </>
}

function RunMetrics({ metrics }: { metrics: NonNullable<NonNullable<Run['result']>['metrics']> }) {
  return <>
    <DefList items={[
      ['请求', String(metrics.requests)],
      ['请求速率', metrics.requests_per_second.toFixed(1) + ' / 秒'],
      ['P95', metrics.p95_ms === null ? '—' : metrics.p95_ms.toFixed(1) + ' ms'],
      ['错误率', metrics.error_rate === null ? '—' : (metrics.error_rate * 100).toFixed(1) + '%'],
      ['P99', metrics.p99_ms == null ? '—' : metrics.p99_ms.toFixed(1) + ' ms'],
      ['断言', `${metrics.checks.passes ?? 0} 通过，${metrics.checks.fails ?? 0} 失败`],
      ['丢弃迭代', String(metrics.dropped_iterations)],
    ]} />
    <ul className="small">{Object.entries(metrics.thresholds).flatMap(([metric, values]) =>
      Object.entries(values).map(([rule, outcome]) =>
        <li key={metric + rule}><code>{metric} {rule}</code> · {outcome.ok ? '通过' : '失败'}</li>))}</ul>
  </>
}

function PartitionMetrics({ aggregate, shards }: { aggregate: Aggregate; shards: Shard[] }) {
  return <>
    {!aggregate.complete && <p className="small">部分节点未返回指标。</p>}
    <DefList items={[
      ['请求', String(aggregate.requests)],
      ['请求速率（各节点之和）', aggregate.requests_per_second.toFixed(1) + ' / 秒'],
      ['最高节点 P95', aggregate.max_node_p95_ms === null ? '—' : aggregate.max_node_p95_ms.toFixed(1) + ' ms'],
      ['错误率', aggregate.error_rate === null ? '—' : (aggregate.error_rate * 100).toFixed(1) + '%'],
      ['丢弃迭代', String(aggregate.dropped_iterations)],
    ]} />
    <ul className="small">{shards.map((shard) => <li key={shard.node_id}>
      <code>{shard.node_id}</code> · {shard.rate} 请求/秒 · {shard.vus} 用户 · {shard.result.reason} · 清理 {shard.cleanup}
    </li>)}</ul>
  </>
}

function BaselineComparison({ api, projectId, runId }: { api: string; projectId: string; runId: string }) {
  const compare = useMutation({
    mutationFn: (baselineId: string) => request<{ metrics: Record<string, { baseline: number; current: number; delta: number }> }>(
      api + '/' + runId + '/comparison', { query: { project_id: projectId, baseline_id: baselineId } },
    ),
  })
  return <details>
    <summary>与基线比较</summary>
    <form className="row" onSubmit={(event) => {
      event.preventDefault()
      compare.mutate(String(new FormData(event.currentTarget).get('baseline') ?? '').trim())
    }}>
      <label>基线运行 ID <input className="input" name="baseline" maxLength={32} required /></label>
      <button className="btn btn--sm" type="submit" disabled={compare.isPending}>比较</button>
    </form>
    {compare.error && <ErrorState error={compare.error} />}
    {compare.data && <DefList items={Object.entries(compare.data.metrics).map(([name, result]) =>
      [METRICS[name] ?? name, result.baseline.toFixed(2) + ' → ' + result.current.toFixed(2)
        + '（变化 ' + result.delta.toFixed(2) + '）'])} />}
  </details>
}

type Reading = {
  elapsed_ms: number; db_ping_ms?: number; active_tasks?: number; queued_runs?: number
  runner_cpu_ns?: number; runner_memory_bytes?: number
}

function ResourceHistory({ rows }: { rows: Reading[] }) {
  const memory = rows.filter(row => row.runner_memory_bytes != null)
  const peak = Math.max(1, ...memory.map(row => row.runner_memory_bytes ?? 0))
  const end = Math.max(1, ...rows.map(row => row.elapsed_ms))
  return <details>
    <summary>资源采样（{rows.length}）</summary>
    {memory.length > 1 && <figure>
      <figcaption>执行器内存 · 峰值 {(peak / 1048576).toFixed(1)} MiB · {(end / 1000).toFixed(1)} 秒</figcaption>
      <svg viewBox="0 0 480 80" width="100%" height="100" role="img" aria-label="执行器内存曲线">
        <polyline fill="none" stroke="currentColor" strokeWidth="2" points={memory.map(row =>
          [row.elapsed_ms * 480 / end, 78 - 76 * (row.runner_memory_bytes ?? 0) / peak].join(',')).join(' ')} />
      </svg>
    </figure>}
    <div style={{ maxHeight: 240, overflow: 'auto' }}><table>
      <thead><tr>{['时间 ms', '排队', '运行任务', '数据库 ms', 'CPU 累计 ms', '内存 MiB'].map(label =>
        <th key={label}>{label}</th>)}</tr></thead>
      <tbody>{rows.map(row => <tr key={row.elapsed_ms}>
        <td>{row.elapsed_ms}</td><td>{row.queued_runs ?? '—'}</td><td>{row.active_tasks ?? '—'}</td>
        <td>{row.db_ping_ms ?? '—'}</td><td>{row.runner_cpu_ns == null ? '—' : (row.runner_cpu_ns / 1e6).toFixed(1)}</td>
        <td>{row.runner_memory_bytes == null ? '—' : (row.runner_memory_bytes / 1048576).toFixed(1)}</td>
      </tr>)}</tbody>
    </table></div>
  </details>
}
