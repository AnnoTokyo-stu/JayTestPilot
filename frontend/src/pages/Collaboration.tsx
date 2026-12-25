import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { useAccessSession } from '../api/access'
import { request } from '../api/client'
import { findModule } from '../app/modules'
import { Card, PageHeader } from '../components/Primitives'
import { EmptyState, ErrorState, LoadingState } from '../components/States'
import { RequireProject } from './Shared'

type Metrics = { correct: number; total: number; p95_ms: number; tokens_per_case: number | null; evidence_consistent: number }
type Round = {
  id: string; model: string; source: 'fixture' | 'harness'; prompt_version: string; created_at: string
  baseline: Metrics; collaboration: Metrics; integrity: boolean; fallbacks: number
  gain_points: number; promotion: boolean
}
type Detail = Round & { rows: {
  key: string; repeat: number; evidence_sha256: string; expected: string
  baseline: { correct: boolean; status: string }; analysis: { status: string }; review: { status: string } | null
  collaboration: { correct: boolean; fallback: boolean; disagreement: boolean }
}[] }

export function CollaborationPage() {
  return <>
    <PageHeader module={findModule('ext.multiagent')!}
      actions={<Link to="/ai/evaluation" className="btn btn--sm">Agent 质量评测</Link>} />
    <RequireProject>{({ projectId }) => <Rounds key={projectId} projectId={projectId} />}</RequireProject>
  </>
}

function Rounds({ projectId }: { projectId: string }) {
  const query = { project_id: projectId }
  const role = useAccessSession().data?.role
  const cache = useQueryClient()
  const [id, select] = useState<string>()
  const path = '/collaboration-rounds'
  const list = useQuery({
    queryKey: ['collaboration-rounds', projectId],
    queryFn: () => request<{ items: Round[] }>(path, { query }),
  })
  const selected = id ?? list.data?.items[0]?.id
  const detail = useQuery({
    queryKey: ['collaboration-round', projectId, selected], enabled: Boolean(selected),
    queryFn: () => request<Detail>(path + '/' + selected, { query }),
  })
  const upload = useMutation({
    mutationFn: async (file: File) => {
      if (file.size > 256_000) throw new Error('评测文件超过 250 KB')
      return request<Round>(path, { method: 'POST', query, body: JSON.parse(await file.text()) })
    },
    onSuccess: (round) => {
      select(round.id)
      void cache.invalidateQueries({ queryKey: ['collaboration-rounds', projectId] })
    },
  })
  return <>
    {(role === 'admin' || role === 'operator') && <Card title="导入协作评测">
      <form className="stack" onSubmit={(event) => {
        event.preventDefault()
        const file = new FormData(event.currentTarget).get('report')
        if (file instanceof File && file.size) upload.mutate(file)
      }}>
        <label>选择 collaboration.json <input name="report" type="file" accept=".json,application/json" required /></label>
        <div><button type="submit" className="btn btn--primary" disabled={upload.isPending}>导入</button></div>
        {upload.error && <ErrorState error={upload.error} />}
      </form>
    </Card>}
    <Card title="对照记录">
      {list.error ? <ErrorState error={list.error} onRetry={() => void list.refetch()} />
        : !list.data ? <LoadingState />
          : !list.data.items.length ? <EmptyState title="暂无协作评测" /> : <div className="stack stack--tight">
            {list.data.items.map((round) => <button type="button" className="btn btn--sm" key={round.id}
              aria-pressed={selected === round.id} onClick={() => select(round.id)}>
              {round.model} · {round.source === 'fixture' ? '合成验证' : 'Harness'} · {new Date(round.created_at).toLocaleString('zh-CN')}
            </button>)}
          </div>}
    </Card>
    {selected && <Card title="单 Agent 与双角色">
      {detail.error ? <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />
        : !detail.data ? <LoadingState /> : <Comparison round={detail.data} />}
    </Card>}
  </>
}

function Comparison({ round }: { round: Detail }) {
  return <div className="stack">
    <p>{round.promotion ? '达到开放评审条件' : '保留单 Agent 默认流程'} · {round.fallbacks} 次回退
      {' · '}证据校验{round.integrity ? '通过' : '失败'}</p>
    <div className="table-wrap"><table className="table">
      <thead><tr><th>路径</th><th>答对</th><th>P95</th><th>Token/题</th><th>证据一致</th></tr></thead>
      <tbody>
        {([['单 Agent', round.baseline], ['双角色', round.collaboration]] as const).map(([label, data]) =>
          <tr key={label}><th scope="row">{label}</th><td>{data.correct}/{data.total}</td><td>{data.p95_ms} ms</td>
            <td>{data.tokens_per_case ?? '未采集'}</td><td>{data.evidence_consistent}/{data.total}</td></tr>)}
      </tbody>
    </table></div>
    <details>
      <summary>查看逐题证据与分歧</summary>
      <ul>{round.rows.map((row) => <li key={row.key + row.repeat}>
        <strong>{row.key} · 第 {row.repeat} 轮</strong>
        <p className="small">期望 {row.expected} · 单 Agent {row.baseline.correct ? '正确' : '失败'}
          {' · '}分析 {row.analysis.status} · 审核 {row.review?.status ?? '未进入'}
          {' · '}双角色 {row.collaboration.correct ? '正确' : '失败'}
          {row.collaboration.fallback && ' · 回退'}{row.collaboration.disagreement && ' · 有分歧'}</p>
        <code className="soft-wrap">{row.evidence_sha256}</code>
      </li>)}</ul>
    </details>
  </div>
}
