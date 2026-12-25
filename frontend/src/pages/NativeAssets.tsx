import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useAccessSession } from '../api/access'
import { buildPath, request } from '../api/client'
import { findModule } from '../app/modules'
import { Card, PageHeader } from '../components/Primitives'
import { ErrorState } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { JmeterEditor } from './JmeterEditor'
import { RequireProject } from './Shared'

type Kind = 'postman' | 'jmeter'
type Inputs = { source: string; environment: string; csv: string; index: number | null; timeout: number }
type Run = {
  run_id: string; state: string; digest: string; cleanup: string | null; cancel_requested: boolean
  read_only?: boolean
  evidence?: { attachments: Record<string, string> }; inputs: Inputs & { environment_id: string }
}
type Entry = { index?: number; name: string; status: string; reason?: string; dependencies_sha256?: string; groups?: unknown[]; threads?: number; loops?: number; ramp?: number; samples?: number }
const api = '/compatibility-runs'
const empty: Inputs = { source: '', environment: '', csv: '', index: null, timeout: 30 }

export function CollectionsPage() { return <Workspace kind="postman" /> }
export function JmeterPage() { return <Workspace kind="jmeter" /> }

function Workspace({ kind }: { kind: Kind }) {
  return <>
    <PageHeader module={findModule(kind === 'postman' ? 'api.collections' : 'ext.jmeter')!}
      actions={<Link to={'/help?topic=' + kind}>导入帮助</Link>} />
    <RequireProject needEnvironment>{({ projectId, environmentId }) =>
      <Editor key={projectId + environmentId + kind} project={projectId} env={environmentId!} kind={kind} />
    }</RequireProject>
  </>
}

function Editor({ project, env, kind }: { project: string; env: string; kind: Kind }) {
  const collection = kind === 'postman'
  const [draft, setDraft] = useState(empty)
  const [directoryError, setDirectoryError] = useState('')
  const [selected, select] = useState('')
  const [task, setTask] = useState('')
  const cache = useQueryClient()
  const access = useAccessSession().data
  const role = access?.mode === 'enterprise' ? access.project_roles?.[project] : access?.role
  const operate = role === 'admin' || role === 'operator'
  const review = role === 'admin' || role === 'reviewer'
  const context = { project_id: project }
  const body = { ...context, ...draft, kind, environment_id: env }
  const history = useQuery({
    queryKey: ['native', project, kind],
    queryFn: () => request<Run[]>(api, { query: { ...context, kind } }),
    refetchInterval: query => query.state.data?.some(r => ['QUEUED', 'RUNNING'].includes(r.state)) ? 1200 : false,
  })
  const current = useQuery({
    queryKey: ['native', project, kind, selected],
    queryFn: () => request<Run>(api + '/' + selected, { query: context }),
    enabled: !!selected,
    refetchInterval: q => ['QUEUED', 'RUNNING'].includes(q.state.data?.state ?? '') ? 1000 : false,
  })
  const row = current.data
  const check = useMutation({
    mutationFn: () => request<{ entries: Entry[] }>(api + '/preflight', { method: 'POST', body }),
  })
  function change(fields: Partial<Inputs>) {
    check.reset()
    setDraft(previous => ({ ...previous, ...fields }))
  }
  const generate = useMutation({
    mutationFn: () => request<{ source: string }>(api + '/generate', {
      method: 'POST', body: { ...context, task_id: task, source: draft.source, confirm_model_call: true },
    }),
    onSuccess: data => change({ source: data.source, index: null }),
  })
  const action = useMutation({
    mutationFn: (name: 'import' | 'approve' | 'approvePlan' | 'start' | 'cancel') => request<Run>(
      api + (name === 'import' ? '/import' : '/' + selected + '/' + (name === 'approvePlan' ? 'approve' : name)),
      { method: 'POST', body: name === 'import' ? body : name === 'approve' || name === 'approvePlan' ? { ...context, digest: row?.digest, for_plan: name === 'approvePlan' } : context },
    ),
    onSuccess: result => {
      select(result.run_id)
      void cache.invalidateQueries({ queryKey: ['native', project, kind] })
    },
  })
  function file(label: string, field: 'source' | 'csv' | 'environment', accept: string) {
    return <label>{label}<input className="input" type="file" accept={accept} onChange={async event => {
      const input = event.currentTarget.files?.[0]
      if (input) change({ [field]: await input.text() })
    }} /></label>
  }
  const ready = check.data?.entries.every(item => item.status === 'READY' ||
    (item.status === 'CONFIG_REQUIRED' && draft.index !== null && item.index !== undefined && item.index !== draft.index))
  return <div className="stack native-form">
    {operate && <Card title={collection ? '集合与环境' : '导入测试计划'}>
      <fieldset className="stack" style={{ border: 0, padding: 0, minWidth: 0 }}
        disabled={action.isPending || check.isPending || generate.isPending}>
        <div className="row">
          {file(collection ? '集合 v2.1' : 'JMX 文件', 'source', collection ? '.json' : '.jmx')}
          {collection && <label>集合 v3 目录<input type="file" className="input" multiple
            ref={input => { input?.setAttribute('webkitdirectory', '') }}
            onChange={async event => {
              const files = Array.from(event.currentTarget.files ?? [])
              if (!files.length) return
              setDirectoryError('')
              change({ source: '' })
              const paths = files.map(f => f.webkitRelativePath.split('/').slice(1).join('/'))
              if (files.length > 100 || files.reduce((n, f) => n + f.size, 0) > 250000 ||
                paths.some(path => !path.endsWith('.request.yaml') && !path.endsWith('.resources/definition.yaml'))) {
                setDirectoryError('请选择仅含请求和目录定义的集合，最多 100 个文件、250000 字节。')
                return
              }
              try {
                const entries = await Promise.all(files.map(async (file, i) => [paths[i], await file.text()]))
                change({ source: JSON.stringify({ v3_files: Object.fromEntries(entries) }) })
              } catch {
                setDirectoryError('无法读取目录，请检查文件是否可用。')
              }
            }} /></label>}
          {directoryError && <span role="alert">{directoryError}</span>}
          {collection && file('环境 JSON', 'environment', '.json')}
          {file('迭代数据', 'csv', '.csv')}
        </div>
        {collection && <>
          <p className="small">支持 v2.1 JSON 和 v3 文件包。按目录顺序给请求编号。POST 仅允许单次审批运行，不能复用到计划。</p>
          <label>请求与脚本<textarea className="input" rows={10} value={draft.source}
            onChange={e => change({ source: e.target.value })} /></label>
          <label>环境变量<textarea className="input" rows={3} value={draft.environment}
            onChange={e => change({ environment: e.target.value })} /></label>
          {access?.mode === 'enterprise' && <details><summary>AI 生成用例与断言草稿</summary>
            <p>使用当前集合或 OpenAPI JSON，向项目模型提交请求方法和脱敏路径，生成步骤顺序、跨步取值和状态码断言。生成前请确认已去除敏感信息。</p>
            <input className="input" placeholder="关联任务编号" value={task} onChange={e => setTask(e.target.value)} />
            <button className="btn" disabled={!task || !draft.source} onClick={() => generate.mutate()}>确认调用模型并生成草稿</button>
          </details>}
        </>}
        {!collection && draft.source && <JmeterEditor source={draft.source} change={source => change({ source })} />}
        <label>CSV 数据<textarea className="input" rows={3} value={draft.csv}
          onChange={e => change({ csv: e.target.value })} /></label>
        <div className="row">
          {collection && <label>单请求序号（留空运行全部）<input className="input" type="number" min={1} max={50}
            value={draft.index === null ? '' : draft.index + 1}
            onChange={e => change({ index: e.target.value ? Number(e.target.value) - 1 : null })} /></label>}
          <label>超时（秒）<input className="input" type="number" min={1} max={60}
            value={draft.timeout} onChange={e => change({ timeout: Number(e.target.value) })} /></label>
          <button className="btn" disabled={!draft.source} onClick={() => check.mutate()}>兼容预检</button>
          <button className="btn btn--primary" disabled={!ready} onClick={() => action.mutate('import')}>冻结并提交审批</button>
        </div>
        {check.data?.entries.map((item, i) => <div key={i}>
          {item.name} · {item.status === 'READY' ? '可运行' : item.status === 'CONFIG_REQUIRED' ? '需补配置' : '暂不支持'}
          {item.reason && ' · ' + item.reason}
          {item.threads && ' · ' + item.groups?.length + ' 组，共 ' + item.threads + ' 线程，预计 ' + item.samples + ' 个样本'}
          {item.dependencies_sha256 && <div>依赖摘要 <code style={{ overflowWrap: 'anywhere' }}>{item.dependencies_sha256}</code></div>}
        </div>)}
      </fieldset>
    </Card>}
    <Card title="版本与运行记录">
      <div className="stack">
        <select className="input" aria-label="运行记录" value={selected} onChange={e => select(e.target.value)}>
          <option value="">选择运行记录</option>
          {history.data?.map(item => <option key={item.run_id} value={item.run_id}>{item.state} · {item.run_id}</option>)}
        </select>
        {row && <>
          <div className="row"><StatusBadge status={row.state} /><code style={{ overflowWrap: 'anywhere' }}>{row.run_id}</code>
            {row.cleanup && <span>清理 · {row.cleanup}</span>}
          </div>
          <details><summary>冻结输入与审批摘要</summary>
            <p style={{ overflowWrap: 'anywhere' }}>{row.digest}</p>
            <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{JSON.stringify(row.inputs, null, 2)}</pre>
          </details>
          <div className="row">
            {operate && <button className="btn" onClick={() => {
              const { source, csv, environment, index, timeout } = row.inputs
              change({ source, csv, environment, index, timeout })
            }}>载入为新版本</button>}
            {review && row.state === 'PENDING_REVIEW' && <button className="btn" disabled={action.isPending}
              onClick={() => action.mutate('approve')}>批准此版本</button>}
            {review && collection && row.state === 'PENDING_REVIEW' && row.inputs.index === null && row.read_only &&
              <button className="btn" disabled={action.isPending}
                onClick={() => action.mutate('approvePlan')}>批准计划复用</button>}
            {row.state === 'PLAN_APPROVED' && <>
              <span>计划可重复执行。套件版本和审批工件均填 <code>{row.run_id}</code></span>
              {operate && <button className="btn" disabled={action.isPending}
                onClick={() => action.mutate('cancel')}>撤销后续复用</button>}
            </>}
            {operate && row.state === 'APPROVED' && <button className="btn btn--primary" disabled={action.isPending}
              onClick={() => action.mutate('start')}>启动运行</button>}
            {operate && ['QUEUED', 'RUNNING'].includes(row.state) && <button className="btn"
              disabled={action.isPending || row.cancel_requested} onClick={() => action.mutate('cancel')}>取消运行</button>}
            {Object.keys(row.evidence?.attachments ?? {}).map(key =>
              <a key={key} download href={buildPath(api + '/' + selected + '/attachments/' + key, context)}>
                下载{key === 'report' ? '报告' : key === 'log' ? '日志' : 'JTL'}
              </a>)}
          </div>
          {row.state === 'FAILED' && <Link to="/help?topic=failure">排查失败与查看证据</Link>}
          {row.evidence && <Summary run={row.run_id} project={project} />}
        </>}
      </div>
    </Card>
    {[history.error, current.error, action.error, check.error, generate.error].map((error, i) =>
      error && <ErrorState key={i} error={error} />)}
  </div>
}

function Summary({ run, project }: { run: string; project: string }) {
  type Report = {
    reason?: string; samples?: number; failed?: number; p95_ms?: number; error_rate?: number; requests_per_second?: number
    steps?: { request: number; iteration: number; status: number; elapsed: number; assertions: { name: string; passed: boolean }[] }[]
  }
  const report = useQuery({
    queryKey: ['native-report', project, run],
    queryFn: () => request<Report>(api + '/' + run + '/attachments/report', { query: { project_id: project } }),
  })
  if (report.error) return <ErrorState error={report.error} />
  const data = report.data
  if (!data || !data.samples) return <span>{data?.reason}</span>
  return <div className="stack stack--tight">
    <strong>{data.samples} 个样本 · {data.failed} 次失败</strong>
    {data.p95_ms !== undefined && <span>吞吐量 {data.requests_per_second} 次/秒 · P95 {data.p95_ms} ms · 错误率 {((data.error_rate ?? 0) * 100).toFixed(2)}%</span>}
    {data.steps?.map((step, index) => <div key={index} className="row">
      <span>迭代 {step.iteration + 1} · 请求 {step.request + 1}</span>
      <code>HTTP {step.status} · {step.elapsed} ms</code>
      {step.assertions.map((a, i) => <span key={i}>{a.name} · {a.passed ? '通过' : '失败'}</span>)}
    </div>)}
  </div>
}
