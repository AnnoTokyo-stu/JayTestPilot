import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { request, errorText } from '../api/client'
import { preflights, tasks, testRuns } from '../api/services'
import { Card, Timestamp } from '../components/Primitives'

type Asset = { kind: string; id: string; label: string; parent: string | null; created_at: string }

function search(project: string, q: string) {
  return request<Asset[]>('/agent/assets', { query: { project_id: project, q } })
}

export function AgentWorkspace({ project }: { project: string }) {
  const key = 'jtp.agent.' + project
  const [input, setInput] = useState('')
  const [keyword, setKeyword] = useState('')
  const [checkpoint, setCheckpoint] = useState(() => sessionStorage.getItem(key) || '')
  const [paused, setPaused] = useState(Boolean(checkpoint))
  const [turns, setTurns] = useState<string[]>([])
  const assets = useQuery({
    queryKey: ['agent-assets', project, keyword],
    queryFn: () => search(project, keyword),
  })
  function answer(reply: string) {
    setTurns(old => [...old.slice(-2), reply])
  }
  function open(id: string) {
    sessionStorage.setItem(key, id)
    setCheckpoint(id)
    setPaused(false)
    answer('继续 · 审批与执行记录以服务端为准。')
  }
  function pause() {
    setPaused(true)
    answer('暂停 · 已暂停工作台操作。已提交的任务继续运行。')
  }
  function lookup(q: string) {
    setKeyword(q)
    if (keyword === q) void assets.refetch()
    answer('查找 ' + (q || '最近资产') + ' · 每类显示最近十条匹配。选择预检可恢复审批。')
  }
  function submit() {
    const command = input.trim()
    setInput('')
    if (checkpoint && command === '暂停') return pause()
    if (checkpoint && ['继续', '恢复'].includes(command)) return open(checkpoint)
    lookup(command.replace(/^(查找|检索)\s+/, ''))
  }
  return <Card title="Agent 对话" hint="本地指令模式 · 可输入查找、暂停、继续。审批与执行需要单独确认。">
    <div aria-live="polite">{turns.map((line, index) => <p key={index}>{line}</p>)}</div>
    <form className="row" onSubmit={e => { e.preventDefault(); submit() }}>
      <input className="input" style={{ flex: 1 }} aria-label="Agent 指令" maxLength={120}
        placeholder="查找 资产名称、任务 ID 或快照 ID" value={input} onChange={e => setInput(e.target.value)} />
      <button className="btn btn--primary">发送</button>
    </form>
    {checkpoint && (paused
      ? <button className="btn" onClick={() => open(checkpoint)}>继续预检 {checkpoint}</button>
      : <Review key={checkpoint} project={project} id={checkpoint} pause={pause} />)}
    {assets.error && <p role="alert">{errorText(assets.error)}</p>}
    {assets.data?.length === 0 && <p>未找到匹配资产</p>}
    <div style={{ maxHeight: 255, overflow: 'auto' }}>
      {assets.data?.map(a => <p key={a.kind + a.id}>
        <span className="chip">{a.kind}</span> {a.label} <code>{a.id}</code> <Timestamp value={a.created_at} />{' '}
        {a.kind === '预检' && <button className="btn btn--sm" onClick={() => open(a.id)}>恢复预检</button>}
        {a.kind === '运行' && <Link to={'/exec/runs/' + a.id}>报告与证据</Link>}
        {a.kind === '任务' && <Link to={'/exec/tasks?task=' + a.id}>任务详情</Link>}
        {a.kind === '任务' && a.parent && <button className="btn btn--sm" onClick={() => open(a.parent!)}>关联预检</button>}
        {a.kind === '环境快照' && <button className="btn btn--sm" onClick={() => lookup(a.id)}>查看关联记录</button>}
      </p>)}
    </div>
  </Card>
}

function Review({ project, id, pause }: { project: string; id: string; pause: () => void }) {
  const qc = useQueryClient()
  const state = useQuery({
    queryKey: ['agent-review', project, id],
    queryFn: async () => {
      const report = await preflights.get(id, project)
      const related = (await search(project, id)).find(a => a.kind === '任务' && a.parent === id)
      const task = related && await tasks.get(related.id, project)
      return { report, task }
    },
    refetchInterval: 5000,
  })
  const report = state.data?.report
  const task = state.data?.task
  useEffect(() => {
    if (!task?.task_id) return
    void qc.invalidateQueries({ queryKey: ['tasks', project] })
    void qc.invalidateQueries({ queryKey: ['agent-assets', project] })
  }, [qc, project, task?.task_id, task?.status])

  const pending = report?.approval_status === 'PENDING_REVIEW'
  const script = useQuery({
    queryKey: ['agent-script', project, id, report?.digest],
    queryFn: () => preflights.script(id, project),
    enabled: pending,
  })
  const action = useMutation({
    mutationFn: async (decision: 'APPROVE' | 'REJECT' | 'RUN') => {
      if (!report?.digest) throw new Error('缺少预检摘要')
      const digest = report.digest
      if (decision === 'RUN') {
        await testRuns.create({ project_id: project, preflight_id: id, digest }, 'agent-' + id)
      } else {
        await preflights.review(id, project, { decision, digest })
      }
    },
    onSettled: async () => {
      await Promise.all([state.refetch(), qc.invalidateQueries({ queryKey: ['tasks'] }),
        qc.invalidateQueries({ queryKey: ['agent-assets'] })])
    },
  })
  const error = action.error || state.error || script.error
  const busy = action.isPending || state.isFetching || Boolean(state.error)
  return <section>
    <p>1 · 预检 {id} {report?.status} {!action.isPending && <button className="btn" onClick={pause}>暂停</button>}</p>
    {report && <p>环境 {report.environment_id} · 快照 {report.environment_snapshot_id}</p>}
    <p>2 · 审批 {report?.approval_status}</p>
    {pending && script.data && <>
      <details><summary>核对脚本与摘要</summary><code>{report?.digest}</code>
        <pre style={{ maxHeight: 220, overflow: 'auto' }}>{script.data}</pre></details>
      <button className="btn" disabled={busy} onClick={() => action.mutate('REJECT')}>拒绝</button>
      <button className="btn" disabled={busy} onClick={() => action.mutate('APPROVE')}>批准预检</button>
    </>}
    <p>3 · 执行 {task && <Link to={'/exec/tasks?task=' + task.task_id}>{task.task_id} · {task.status}</Link>}
      {!task && report?.approval_status === 'APPROVED' &&
        <button className="btn" disabled={busy} onClick={() => action.mutate('RUN')}>提交执行</button>}</p>
    {task?.run_ids?.map(run => <Link key={run} to={'/exec/runs/' + run}>报告与证据 {run}</Link>)}
    {error && <p role="alert">{errorText(error)}</p>}
  </section>
}
