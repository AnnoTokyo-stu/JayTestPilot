import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useAccessSession } from '../api/access'
import { request, errorText } from '../api/client'
import type { DocumentOut } from '../api/types'
import { StatusBadge } from '../components/StatusBadge'

interface Outcome {
  batch_id: string
  results: { version_id: string; ok: boolean; status?: string; message?: string }[]
}

export function DocumentReview({ doc }: { doc: DocumentOut }) {
  const cache = useQueryClient()
  const access = useAccessSession().data
  const role = access?.mode === 'enterprise' ? access.project_roles?.[doc.project_id] : access?.role
  const reviewer = role === 'admin' || role === 'reviewer'
  const [chosen, choose] = useState<string[]>([])
  const [notes, setNotes] = useState<Record<string, string>>({})
  const query = { project_id: doc.project_id }
  const cases = (doc.requirements ?? []).flatMap(r => r.cases ?? [])
  const latest = cases.filter(c => !cases.some(v => v.case_id === c.case_id && v.revision > c.revision))
  const batch = useMutation({
    mutationFn: (decision: 'APPROVED' | 'REJECTED') => request<Outcome>('/case-batches/review', {
      method: 'POST', query, body: { items: chosen.map(version_id => ({
        version_id, decision, confirmation: notes[version_id]?.trim() || null,
      })) },
    }),
    onSuccess: data => {
      choose(data.results.filter(r => !r.ok).map(r => r.version_id))
      for (const name of ['document', 'coverage', 'case']) void cache.invalidateQueries({ queryKey: [name] })
    },
  })
  const draft = useMutation({
    mutationFn: (id: string) => request<{ source: string; csv: string; version_id: string }>(
      '/test-case-versions/' + id + '/collection-draft', { query }),
  })
  if (!latest.length) return null
  return <section className="stack">
    <strong>用例审核 · 当前版本</strong>
    {doc.format === 'png' && <details open>
      <summary>扫描结果 · 核对原图后逐项确认</summary>
      {doc.segments?.map(s => <p key={s.location}>{s.text} · {s.location} · 置信度 {s.confidence}</p>)}
    </details>}
    {latest.map(c => <div key={c.id} className="stack">
      <label>{reviewer && c.review_status === 'DRAFT' && <input type="checkbox"
        disabled={batch.isPending || (chosen.length >= 50 && !chosen.includes(c.id))}
        checked={chosen.includes(c.id)} onChange={event => choose(event.target.checked
          ? [...chosen, c.id] : chosen.filter(id => id !== c.id))} />}
        {c.title} · r{c.revision} <StatusBadge status={c.review_status} />
      </label>
      <div className="small">{c.steps.join(' → ')} · 预期 {c.expected ?? '待补充'} · {c.source_location}</div>
      {chosen.includes(c.id) && <label>确认记录
        <input className="input" value={notes[c.id] ?? ''}
          onChange={e => setNotes({ ...notes, [c.id]: e.target.value })} />
      </label>}
      {c.scenario === 'HTTP_READ' && c.review_status === 'APPROVED' &&
        <button className="btn" onClick={() => draft.mutate(c.id)}>查看只读集合草稿</button>}
    </div>)}
    {reviewer && <div className="row">
      <button className="btn" disabled={!chosen.length || batch.isPending}
        onClick={() => batch.mutate('APPROVED')}>批准所选（{chosen.length}）</button>
      <button className="btn" disabled={!chosen.length || batch.isPending}
        onClick={() => batch.mutate('REJECTED')}>驳回所选</button>
    </div>}
    {batch.data && <div role="status">批次 {batch.data.batch_id}
      {batch.data.results.map(r => <p key={r.version_id}>{r.version_id} · {r.status ?? r.message}</p>)}
    </div>}
    {draft.data && <div>用例 {draft.data.version_id} · 请到 Postman 集合导入并审批
      <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{draft.data.source}</pre>
      <pre>{draft.data.csv}</pre>
    </div>}
    {(batch.error || draft.error) && <p role="alert">{errorText(batch.error ?? draft.error)}</p>}
  </section>
}
