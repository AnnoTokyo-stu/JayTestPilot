import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useAccessSession } from '../api/access'
import { buildPath, request } from '../api/client'
import { findModule } from '../app/modules'
import { Card, PageHeader } from '../components/Primitives'
import { ErrorState } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { RequireProject } from './Shared'

type Kind = 'ANDROID' | 'TCP'
type PilotRun = {
  id: string; digest: string; state: string; cancel_requested: boolean
  scenario: { kind: Kind; expected_count: number; timeout_seconds: number }
  result: { screenshot_sha256?: string; observed_count?: number; reason: string; cleanup: string } | null
}
const api = '/synthetic-pilots'

export function AndroidPage() { return <PilotPage kind="ANDROID" /> }
export function TcpPage() { return <PilotPage kind="TCP" /> }

function PilotPage({ kind }: { kind: Kind }) {
  const access = useAccessSession()
  return <>
    <PageHeader module={findModule(kind === 'ANDROID' ? 'ext.app' : 'ext.protocols')!} />
    <Card title="运行条件">
      <p>需要启用合成测试的企业部署、环境 http://sut-a:8001 和
        {kind === 'ANDROID' ? '专用 Android 模拟器' : 'TCP 回环服务'}。由另一位审核人批准后，执行节点自动领取任务。</p>
      {access.data && access.data.mode !== 'enterprise' && <p className="muted">当前部署未启用企业模式。</p>}
      {access.error && <ErrorState error={access.error} />}
    </Card>
    {access.data?.mode === 'enterprise' && <RequireProject>{({ projectId, environmentId }) =>
      <Pilot key={kind + projectId} kind={kind} project={projectId} env={environmentId}
        role={access.data?.project_roles?.[projectId]} />
    }</RequireProject>}
  </>
}

function Pilot({ kind, project, env, role }: { kind: Kind; project: string; env: string | null; role?: string }) {
  const [id, setId] = useState('')
  const [lookup, setLookup] = useState('')
  const context = { project_id: project }
  const operate = role === 'admin' || role === 'operator'
  const record = useQuery({
    queryKey: ['pilot', project, id],
    enabled: !!id,
    queryFn: () => request<PilotRun>(api + '/' + id, { query: context }),
    refetchInterval: q => q.state.data && !q.state.data.result ? 2500 : false,
  })
  const row = record.data
  const action = useMutation({
    mutationFn: (name: 'create' | 'approve' | 'cancel') =>
      request<PilotRun>(name === 'create' ? api : api + '/' + id + '/' + name, {
        method: 'POST',
        body: name === 'create' ? { ...context, environment_id: env, scenario: { kind } }
          : name === 'approve' ? { ...context, digest: row?.digest } : context,
      }),
    onSuccess: data => {
      setLookup(data.id)
      setId(data.id)
      if (data.id === id) void record.refetch()
    },
  })
  return <Card title="计数验证">
    <div className="stack">
      <div className="row">
        {operate && <button className="btn btn--primary" disabled={!env || action.isPending}
          onClick={() => action.mutate('create')}>提交计数场景</button>}
        <input className="input" aria-label="运行编号" placeholder="pilot_…" value={lookup}
          onChange={event => setLookup(event.target.value.trim())} />
        <button className="btn" disabled={!/^pilot_[a-f0-9]{24}$/.test(lookup)}
          onClick={() => lookup === id ? void record.refetch() : setId(lookup)}>查询运行</button>
      </div>
      {record.error && <ErrorState error={record.error} />}
      {action.error && <ErrorState error={action.error} />}
      {row && (row.scenario.kind !== kind ? <p>该编号属于其他测试类型。</p> : <>
        <div className="row"><StatusBadge status={row.state} /><code>{row.id}</code></div>
        <p>预期计数 {row.scenario.expected_count} · 超时 {row.scenario.timeout_seconds} 秒</p>
        <code style={{ overflowWrap: 'anywhere' }}>{row.digest}</code>
        <div className="row">
          {row.state === 'PENDING_REVIEW' && (role === 'reviewer' || role === 'admin') &&
            <button className="btn" disabled={action.isPending} onClick={() => action.mutate('approve')}>批准此版本</button>}
          {operate && !row.result && <button className="btn" disabled={action.isPending || row.cancel_requested}
            onClick={() => action.mutate('cancel')}>取消运行</button>}
        </div>
        {row.result && <p>实际计数 {row.result.observed_count ?? '未采集'} · {row.result.reason} · 清理 {row.result.cleanup}</p>}
        {row.result?.screenshot_sha256 && <a download href={buildPath(api + '/' + id + '/screenshot', context)}>下载截图</a>}
      </>)}
    </div>
  </Card>
}
