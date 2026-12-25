import { useState, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { modelCalls } from '../api/services'
import type { ModelCall, ModelCostSummary } from '../api/types'
import { findModule } from '../app/modules'
import { Field, SelectField } from '../components/Form'
import { DefList, PageHeader } from '../components/Primitives'
import { ErrorState, SkeletonRows } from '../components/States'
import { RequireProject } from './Shared'

const MODULE = findModule('ai.models')!
export const COST_LABELS = { BILLED: '实际费用', ESTIMATE: '估算费用', FIXTURE: '测试账单' }

export function costReading(cost: ModelCostSummary | null) {
  if (!cost) return '未采集'
  return [`${cost.calls} 次调用`, cost.uncollected ? `${cost.uncollected} 次实际费用未采集` : '',
    ...cost.amounts.map((item) => `${COST_LABELS[item.kind]} ${item.amount} ${item.currency}`)].filter(Boolean).join(' · ')
}

export function ModelCallsPage() {
  return <><PageHeader module={MODULE} />
    <RequireProject>{({ projectId }) => <Calls key={projectId} projectId={projectId} />}</RequireProject>
  </>
}

function Calls({ projectId }: { projectId: string }) {
  const [page, setPage] = useState(1)
  const [payload, setPayload] = useState('')
  const queryClient = useQueryClient()
  const query = useQuery({ queryKey: ['model-calls', projectId, page], queryFn: () => modelCalls.list(projectId, page) })
  const add = useMutation({
    mutationFn: async () => modelCalls.import(projectId, JSON.parse(payload)),
    onSuccess: () => { setPayload(''); setPage(1); refreshCosts(queryClient, projectId) },
  })
  return <div className="stack">
    <details className="panel">
      <summary>导入模型用量</summary>
      <form className="stack" onSubmit={(event) => { event.preventDefault(); add.mutate() }}>
        <Field label="用量记录（JSON）">{(id) => <textarea id={id} className="input" rows={6} required
          value={payload} onChange={(event) => setPayload(event.target.value)} />}</Field>
        <div><button type="submit" className="btn btn--primary" disabled={add.isPending}>导入用量</button></div>
        {add.error && <ErrorState error={add.error} />}
        {add.isSuccess && <p role="status">用量记录已保存</p>}
      </form>
    </details>
    {query.error ? <ErrorState error={query.error} onRetry={() => void query.refetch()} /> : query.data
      ? <>
        {query.data.items.length === 0 && <p className="small muted">项目暂无模型用量记录。</p>}
        {query.data.items.map((call) => <CallCard key={call.id} call={call} projectId={projectId} />)}
        {(page > 1 || query.data.has_more) && <div className="row">
          <button type="button" className="btn btn--sm" disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</button>
          <button type="button" className="btn btn--sm" disabled={!query.data.has_more} onClick={() => setPage(page + 1)}>下一页</button>
        </div>}
      </> : <SkeletonRows rows={3} />}
  </div>
}

function refreshCosts(cache: ReturnType<typeof useQueryClient>, projectId: string) {
  for (const key of ['model-calls', 'quality-trends', 'evaluation-detail']) {
    void cache.invalidateQueries({ queryKey: [key, projectId] })
  }
}

function CallCard({ call, projectId }: { call: ModelCall; projectId: string }) {
  const { usage, estimate, bill } = call
  const receiptDetails: [ReactNode, ReactNode][] = []
  if (bill?.kind === 'FIXTURE') receiptDetails.push(['测试账单', `${bill.amount} ${bill.currency}`])
  if (bill) receiptDetails.push(['账单行号', <code className="soft-wrap">{bill.receipt_line}</code>])
  return <article className="panel stack">
    <h2 className="soft-wrap">{call.provider} · {call.model}</h2>
    <DefList items={[
      ['调用编号', <code className="soft-wrap">{call.reference}</code>],
      ['观测时间', new Date(call.observed_at).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' })],
      ['Token 用量', `未命中输入 ${usage.uncached_input} · 缓存读取 ${usage.cached_input} · 缓存写入 ${usage.cache_write} · 输出 ${usage.output}`],
      ['实际费用', bill?.kind === 'PROVIDER' ? `${bill.amount} ${bill.currency}` : '未采集'],
      ['估算费用', estimate ? `${estimate.amount} ${estimate.currency} · ${estimate.rate.source}` : '无价格记录'],
      ...receiptDetails,
    ]} />
    <div className="row">
      {call.task_id && <Link to={'/exec/tasks?task=' + call.task_id}>查看任务</Link>}
      {call.evaluation_id && <Link to={'/ai/evaluation?round=' + call.evaluation_id}>查看评测 · {call.sample_key}</Link>}
    </div>
    {bill?.kind !== 'PROVIDER' && <Receipt key={bill?.kind ?? 'open'} call={call} projectId={projectId} />}
  </article>
}

function Receipt({ call, projectId }: { call: ModelCall; projectId: string }) {
  const [kind, setKind] = useState('PROVIDER')
  const [confirmed, setConfirmed] = useState(false)
  const queryClient = useQueryClient()
  const save = useMutation({
    mutationFn: (data: FormData) => modelCalls.reconcile(projectId, call.id, {
      kind, confirmed, currency: data.get('currency'), amount: data.get('amount'),
      receipt_line: data.get('receipt_line'), evidence_sha256: data.get('evidence_sha256'),
    }),
    onSuccess: () => refreshCosts(queryClient, projectId),
  })
  return <details>
    <summary>核对账单</summary>
    <form className="stack" onSubmit={(event) => { event.preventDefault(); save.mutate(new FormData(event.currentTarget)) }}>
      <SelectField label="账单来源" value={kind} onChange={(value) => { setKind(value); setConfirmed(false) }}
        options={call.bill ? [{ value: 'PROVIDER', label: '服务方实际账单' }]
          : [{ value: 'PROVIDER', label: '服务方实际账单' }, { value: 'FIXTURE', label: '测试账单' }]} />
      <Field label="币种">{(id) => <input id={id} name="currency" className="input" pattern="[A-Z]{3}" required />}</Field>
      <Field label="金额">{(id) => <input id={id} name="amount" className="input" inputMode="decimal" required />}</Field>
      <Field label="账单行号">{(id) => <input id={id} name="receipt_line" className="input" required />}</Field>
      <Field label="账单证据 SHA-256">{(id) => <input id={id} name="evidence_sha256" className="input" pattern="[a-f0-9]{64}" required />}</Field>
      <label className="row"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
        已核对本次调用、币种与账单金额</label>
      <div><button type="submit" className="btn btn--primary" disabled={!confirmed || save.isPending}>保存核对结果</button></div>
      {save.error && <ErrorState error={save.error} />}
    </form>
  </details>
}
