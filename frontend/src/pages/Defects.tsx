import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { useAccessSession } from '../api/access'
import { buildPath, request } from '../api/client'
import { testRuns } from '../api/services'
import { findModule } from '../app/modules'
import { Card, PageHeader } from '../components/Primitives'
import { EmptyState, ErrorState, LoadingState } from '../components/States'
import { RequireProject } from './Shared'

type State = 'PENDING' | 'CONFIRMED' | 'EXCLUDED' | 'DUPLICATE'
type Defect = {
  id: string; run_id: string; title: string; step_id: string | null; state: State
  reason: string | null; review_note: string | null; issue_url: string | null; duplicate_of: string | null
  lifecycle: { status?: string; owner_id?: string; revision?: number; last_note?: string; verification_run_id?: string }
  external_issue: { id?: string; status?: string; version?: number }
}
type Match = Defect & { basis: string[] }
const STATES: Record<State, string> = {
  PENDING: '待审核', CONFIRMED: '已确认', EXCLUDED: '已排除', DUPLICATE: '重复',
}
const BASIS: Record<string, string> = {
  reason: '原因码', asset: '测试资产', step: '失败步骤', assertion: '预期响应', title: '标题',
}

export function DefectsPage() {
  const [params] = useSearchParams()
  const project = params.get('project')
  const run = params.get('run')
  return <>
    <PageHeader module={findModule('ext.defects')!} />
    {project ? <DefectList key={project + (run ?? '')} projectId={project} runId={run} />
      : <RequireProject>{({ projectId }) =>
        <DefectList key={projectId + (run ?? '')} projectId={projectId} runId={run} />
      }</RequireProject>}
  </>
}

function DefectList({ projectId, runId }: { projectId: string; runId: string | null }) {
  const [page, setPage] = useState(1)
  const [active, setActive] = useState<string>()
  const access = useAccessSession().data
  const role = access?.mode === 'enterprise' ? access.project_roles?.[projectId] : access?.role
  const canReview = role === 'admin' || role === 'reviewer'
  const record = useQuery({
    queryKey: ['defects', projectId, runId, page],
    queryFn: () => request<{ items: Defect[]; has_more: boolean }>('/defects', {
      query: { project_id: projectId, run_id: runId, page },
    }),
  })
  return <>
    {runId && (role === 'admin' || role === 'operator') &&
      <CreateDefect projectId={projectId} runId={runId} onCreated={setActive} />}
    <Card title="缺陷候选" actions={runId && <Link className="btn btn--sm"
      to={`/ext/defects?project=${projectId}`}>全部候选</Link>}>
      {record.error ? <ErrorState error={record.error} onRetry={() => void record.refetch()} />
        : !record.data ? <LoadingState />
          : !record.data.items.length ? <EmptyState title="暂无缺陷候选" />
            : <div className="stack">
              {record.data.items.map((item) => <section key={item.id} className="stack stack--tight">
                <div className="row row--between">
                  <button className="btn" type="button" aria-expanded={active === item.id}
                    onClick={() => setActive(active === item.id ? undefined : item.id)}>{item.title}</button>
                  <span>{STATES[item.state]}</span>
                </div>
                {active === item.id && <DefectDetails key={item.id} defect={item}
                  projectId={projectId} canReview={canReview}
                  canOperate={role === 'admin' || role === 'operator'} />}
              </section>)}
              {(page > 1 || record.data.has_more) && <div className="row">
                <button className="btn" type="button" disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</button>
                <button className="btn" type="button" disabled={!record.data.has_more} onClick={() => setPage(page + 1)}>下一页</button>
              </div>}
            </div>}
    </Card>
  </>
}

function CreateDefect({ projectId, runId, onCreated }: {
  projectId: string; runId: string; onCreated: (id: string) => void
}) {
  const cache = useQueryClient()
  const run = useQuery({ queryKey: ['test-run', runId, projectId], queryFn: () => testRuns.get(runId, projectId) })
  const create = useMutation({
    mutationFn: (data: FormData) => request<Defect>('/defects', {
      method: 'POST', body: { project_id: projectId, run_id: runId, title: data.get('title'),
        step_id: data.get('step') || null },
    }),
    onSuccess: (item) => {
      void cache.invalidateQueries({ queryKey: ['defects', projectId] })
      onCreated(item.id)
    },
  })
  const steps = run.data?.steps.filter((step) => step.status === 'FAILED') ?? []
  return <Card title="从运行创建缺陷候选">
    {run.error ? <ErrorState error={run.error} /> : !run.data ? <LoadingState />
      : !['FAILED', 'TIMEOUT'].includes(run.data.status) ? <EmptyState title="仅支持分流失败或超时运行" />
        : <form className="stack" onSubmit={(event) => {
          event.preventDefault()
          create.mutate(new FormData(event.currentTarget))
        }}>
          <label>标题 <input name="title" className="input" maxLength={200} required /></label>
          {steps.length > 0 && <label>失败步骤 <select name="step" className="input">
            {steps.map((step) => <option key={step.step_id} value={step.step_id}>{step.key}</option>)}
          </select></label>}
          <div><button className="btn btn--primary" type="submit" disabled={create.isPending}>创建候选</button></div>
          {create.error && <ErrorState error={create.error} />}
          {create.isSuccess && <p role="status">候选已保存。</p>}
        </form>}
  </Card>
}

function DefectDetails({ projectId, defect, canReview, canOperate }: {
  projectId: string; defect: Defect; canReview: boolean; canOperate: boolean
}) {
  const cache = useQueryClient()
  const path = '/defects/' + defect.id
  const runLink = `/exec/runs/${defect.run_id}?project=${projectId}`
  const query = { project_id: projectId }
  const [decision, setDecision] = useState<State>('CONFIRMED')
  const [target, setTarget] = useState('')
  const invalidate = () => { void cache.invalidateQueries({ queryKey: ['defects', projectId] }) }
  const matches = useQuery({
    queryKey: ['defect-matches', projectId, defect.id],
    queryFn: () => request<{ items: Match[] }>(path + '/similar', { query }),
  })
  const review = useMutation({
    mutationFn: (note: FormDataEntryValue | null) => request(path + '/review', { method: 'POST',
      body: { ...query, decision, note, duplicate_of: decision === 'DUPLICATE' ? target : null } }),
    onSuccess: invalidate,
  })
  const issue = useMutation({
    mutationFn: (url: FormDataEntryValue | null) => request(path + '/issue', {
      method: 'PUT', body: { ...query, url },
    }), onSuccess: invalidate,
  })
  function reviewSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    review.mutate(new FormData(event.currentTarget).get('note'))
  }
  return <div className="stack">
    <div className="row"><Link to={runLink}>原运行及证据</Link>
      {defect.reason && <code>{defect.reason}</code>}
      {defect.duplicate_of && <span>重复项 {defect.duplicate_of}</span>}
    </div>
    {defect.review_note && <p>{defect.review_note}</p>}
    {defect.state === 'CONFIRMED' &&
      <DefectWorkflow key={defect.lifecycle.revision ?? 0} defect={defect} projectId={projectId}
        canReview={canReview} canOperate={canOperate} onChange={invalidate} />}
    {matches.error ? <ErrorState error={matches.error} /> : matches.data &&
      <div><strong>相似候选</strong>{matches.data.items.length > 0 ? <ul>
        {matches.data.items.map((item) => <li key={item.id}>
          <Link to={`/exec/runs/${item.run_id}?project=${projectId}`}>{item.title}</Link>
          {' · '}{item.basis.map((basis) => BASIS[basis]).join('、')}
        </li>)}
      </ul> : <p className="small muted">暂无相似候选</p>}</div>}
    {canReview && defect.state === 'PENDING' && <form className="stack" onSubmit={reviewSubmit}>
      <label>审核决定 <select className="input" value={decision}
        onChange={(event) => { setDecision(event.target.value as State); setTarget('') }}>
        <option value="CONFIRMED">确认缺陷</option>
        <option value="EXCLUDED">排除</option>
        <option value="DUPLICATE">关联重复缺陷</option>
      </select></label>
      {decision === 'DUPLICATE' && <label>已确认缺陷 ID <input className="input" value={target}
        onChange={(event) => setTarget(event.target.value)} maxLength={32} required list="confirmed-defects" />
        <datalist id="confirmed-defects">{matches.data?.items.filter((item) => item.state === 'CONFIRMED')
          .map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}</datalist>
      </label>}
      <label>审核说明 <textarea name="note" className="input" required maxLength={1000} /></label>
      <div><button type="submit" className="btn btn--primary" disabled={review.isPending}>保存审核</button></div>
      {review.error && <ErrorState error={review.error} />}
    </form>}
    {defect.state === 'CONFIRMED' && <>
      <div className="row">
        <a href={buildPath(path + '/draft', query)} download>下载缺陷草稿</a>
        {defect.issue_url && <a href={defect.issue_url} target="_blank" rel="noreferrer">关联工单</a>}
      </div>
      {canReview && <form className="stack" onSubmit={(event) => {
        event.preventDefault()
        issue.mutate(new FormData(event.currentTarget).get('issue'))
      }}>
        <label>工单链接 <input type="url" name="issue" className="input" defaultValue={defect.issue_url ?? ''}
          key={defect.issue_url} required /></label>
        <div className="row">
          <button className="btn" type="submit" disabled={issue.isPending}>保存链接</button>
          {defect.issue_url && <button className="btn" type="button" disabled={issue.isPending}
            onClick={() => issue.mutate(null)}>解除关联</button>}
        </div>
        {issue.error && <ErrorState error={issue.error} />}
      </form>}
    </>}
  </div>
}


const LIFECYCLE = { OPEN: '待处理', IN_PROGRESS: '处理中', RESOLVED: '待复验', CLOSED: '已关闭' }

function DefectWorkflow({ defect, projectId, canReview, canOperate, onChange }: {
  defect: Defect; projectId: string; canReview: boolean; canOperate: boolean; onChange: () => void
}) {
  const state = (defect.lifecycle.status ?? 'OPEN') as keyof typeof LIFECYCLE
  const path = '/defects/' + defect.id
  const revision = defect.lifecycle.revision ?? 0
  const write = useMutation({
    mutationFn: (input: { suffix: string; method?: 'POST' | 'PUT'; fields?: Record<string, unknown> }) =>
      request(path + input.suffix, {
        method: input.method ?? 'POST', body: { project_id: projectId, ...input.fields },
      }),
    onSuccess: onChange,
  })
  return <div className="stack">
    <p><strong>处理状态</strong> {LIFECYCLE[state]}
      {defect.lifecycle.owner_id && <> · 负责人 <code>{defect.lifecycle.owner_id}</code></>}</p>
    {defect.lifecycle.last_note && <p>{defect.lifecycle.last_note}</p>}
    {defect.lifecycle.verification_run_id && <Link
      to={`/exec/runs/${defect.lifecycle.verification_run_id}?project=${projectId}`}>关闭证据</Link>}
    {canOperate && state !== 'CLOSED' && <form className="stack" onSubmit={(event) => {
      event.preventDefault()
      const fields = new FormData(event.currentTarget)
      write.mutate({ suffix: '/lifecycle', method: 'PUT',
        fields: { revision, status: fields.get('status'), owner_id: fields.get('owner') || null, note: fields.get('note') } })
    }}>
      <label>更新状态 <select className="input" name="status" defaultValue={state}>
        {([state, ...(state === 'OPEN' ? ['IN_PROGRESS'] : state === 'IN_PROGRESS' ? ['RESOLVED', 'OPEN'] : ['IN_PROGRESS'])] as (keyof typeof LIFECYCLE)[])
          .map((status) => <option value={status} key={status}>{LIFECYCLE[status]}</option>)}
      </select></label>
      <label>负责人账号 ID <input className="input" name="owner" maxLength={32} defaultValue={defect.lifecycle.owner_id ?? ''} /></label>
      <label>处理记录 <input className="input" name="note" required maxLength={1000} /></label>
      <div><button className="btn" disabled={write.isPending}>保存处理记录</button></div>
    </form>}
    {canReview && state === 'RESOLVED' && <form className="stack" onSubmit={(event) => {
      event.preventDefault()
      const fields = new FormData(event.currentTarget)
      write.mutate({ suffix: '/close', fields: { revision, verification_run_id: fields.get('run'), note: fields.get('note') } })
    }}>
      <label>通过的复验运行 ID <input className="input" name="run" required maxLength={32} /></label>
      <label>关闭说明 <input className="input" name="note" required maxLength={1000} /></label>
      <div><button className="btn" disabled={write.isPending}>确认关闭</button></div>
    </form>}
    {defect.external_issue.id && <p>外部工单 <code>{defect.external_issue.id}</code> · {defect.external_issue.status}</p>}
    {canReview && (defect.external_issue.id
      ? <div><button className="btn" disabled={write.isPending} onClick={() => write.mutate({ suffix: '/sync' })}>同步工单状态</button></div>
      : !defect.issue_url && <form className="stack" onSubmit={(event) => {
        event.preventDefault()
        write.mutate({ suffix: '/publish', fields: { confirm_external: true } })
      }}>
        <label><input type="checkbox" required /> 同意向已配置的外部工单系统发送标题</label>
        <div><button className="btn" disabled={write.isPending}>发布工单</button></div>
      </form>)}
    {write.error && <ErrorState error={write.error} />}
  </div>
}
