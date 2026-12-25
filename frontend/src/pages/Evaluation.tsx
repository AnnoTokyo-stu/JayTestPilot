import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { evaluation } from '../api/services'
import type { EvaluationDetail, EvaluationSummary, EvaluationValue } from '../api/types'
import { costReading } from './ModelCalls'
import { findModule } from '../app/modules'
import { useUi } from '../app/store'
import { SelectField } from '../components/Form'
import { Modal } from '../components/Overlay'
import { Card, DefList, PageHeader, Timestamp } from '../components/Primitives'
import { EmptyState, ErrorState, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { RequireProject } from './Shared'

const MODULE = findModule('ai.evaluation')!
const METRICS = {
  task: '样本通过', first_attempt: '业务各首轮通过', stability: '三轮结果一致',
  locator: '控件身份正确', unique: '定位唯一', ir: 'Test IR 校验',
  script: '脚本收集与执行', evidence: '规定证据完整', diagnosis: '诊断事实一致',
}
const CHANGES = { NEW: '新增评测项', REGRESSED: '退步', IMPROVED: '改善', UNCHANGED: '结论相同' }

export function EvaluationPage() {
  return <>
    <PageHeader module={MODULE} actions={<Link className="btn btn--sm" to="/ext/multi-agent">协作对照评测</Link>} />
    <RequireProject>{({ projectId }) => <Rounds key={projectId} projectId={projectId} />}</RequireProject>
  </>
}

function Rounds({ projectId }: { projectId: string }) {
  const [params, setParams] = useSearchParams()
  const [page, setPage] = useState(1)
  const [importOpen, setImportOpen] = useState(false)
  const client = useQueryClient()
  const list = useQuery({
    queryKey: ['evaluation-rounds', projectId, page], queryFn: () => evaluation.list(projectId, page),
  })
  const selected = params.get('round') ?? list.data?.items[0]?.id
  const base = params.get('baseline')
  const result = useQuery({
    queryKey: ['evaluation-detail', projectId, selected, base],
    queryFn: () => evaluation.detail(projectId, selected!, base),
    enabled: Boolean(selected),
  })
  const items = list.data?.items ?? []
  const choices = items.filter((item) => item.id !== selected).map((item) => ({
    value: item.id, label: [item.session, item.dataset, item.prompt_version].filter(Boolean).join(' · '),
  }))
  if (base && !choices.some((item) => item.value === base)) choices.push({
    value: base, label: result.data?.comparison?.baseline.session ?? base,
  })
  return <>
    <Card title="评测记录" actions={<button className="btn btn--primary" type="button"
      onClick={() => setImportOpen(true)}>导入评测</button>}>
      {list.error ? <ErrorState error={list.error} onRetry={() => void list.refetch()} />
        : list.isPending ? <SkeletonRows rows={2} />
        : !items.length ? <EmptyState title="还没有评测记录" message="导入本地评测命令生成的 evaluation.json。" />
        : <div className="table-wrap"><table className="table evaluation-history">
          <thead><tr><th>评测</th><th>题库</th><th>通过</th><th className="evaluation-time-column">导入时间</th></tr></thead>
          <tbody>{items.map((item) => <tr key={item.id}>
            <td><button type="button" className="btn btn--sm" aria-pressed={selected === item.id}
              onClick={() => setParams({ round: item.id })}>{item.session}</button>
              {item.prompt_version && <div className="muted small">{item.prompt_version}</div>}
              <div className="muted small evaluation-time-inline"><Timestamp value={item.created_at} /></div></td>
            <td>{item.dataset}</td>
            <td>{item.task.passed}/{item.task.total}{item.gate_failed ? ' · 安全校验失败' : ''}</td>
            <td className="evaluation-time-column"><Timestamp value={item.created_at} /></td>
          </tr>)}</tbody>
        </table></div>}
      {(page > 1 || list.data?.has_more) && <div className="row">
        <button type="button" className="btn btn--sm" disabled={page === 1}
          onClick={() => setPage(page - 1)}>上一页</button>
        <button type="button" className="btn btn--sm" disabled={!list.data?.has_more}
          onClick={() => setPage(page + 1)}>下一页</button>
      </div>}
    </Card>
    {selected && <Card title="本轮与历史基线"><div className="stack">
      <SelectField label="选择基线" value={base ?? ''} options={[{ value: '', label: '不比较' }, ...choices]}
        onChange={(value) => setParams(value ? { round: selected, baseline: value } : { round: selected })} />
      {result.error ? <ErrorState error={result.error} />
        : result.data ? <RoundResult projectId={projectId} result={result.data} /> : <SkeletonRows rows={3} />}
    </div></Card>}
    <Modal open={importOpen} title="导入评测结果" onClose={() => setImportOpen(false)}>
      {importOpen && <ImportForm projectId={projectId} onSuccess={(item) => {
        setImportOpen(false)
        setPage(1)
        setParams({ round: item.id })
        void client.invalidateQueries({ queryKey: ['evaluation-rounds', projectId] })
      }} />}
    </Modal>
  </>
}

function ImportForm({ projectId, onSuccess }: { projectId: string; onSuccess: (item: EvaluationSummary) => void }) {
  const [file, setFile] = useState<File | null>(null)
  const mutation = useMutation({
    mutationFn: async (input: File) => {
      if (input.size > 256 * 1024) throw new Error('评测文件超过 256 KiB')
      const body: unknown = JSON.parse(await input.text())
      return evaluation.import(projectId, body)
    },
    onSuccess,
  })
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (file) mutation.mutate(file)
  }
  return <form className="stack" onSubmit={submit}>
    <label>评测 JSON <input type="file" accept=".json,application/json" required
      onChange={(event) => { mutation.reset(); setFile(event.target.files?.[0] ?? null) }} /></label>
    {mutation.error && <ErrorState error={mutation.error} />}
    <div><button type="submit" className="btn btn--primary" disabled={!file || mutation.isPending}>
      {mutation.isPending ? '正在判分' : '导入并判分'}
    </button></div>
  </form>
}

function observed(value: EvaluationValue) {
  return value === null ? '未采集' : value === true ? '是' : value === false ? '否' : String(value)
}

function RoundResult({ projectId, result }: { projectId: string; result: EvaluationDetail }) {
  const setProject = useUi((state) => state.setProject)
  const { comparison } = result
  const rows = [...result.rows].sort((a, b) => Number(a.passed) - Number(b.passed))
  const regressed = Object.values(comparison?.changes ?? {}).filter((change) => change === 'REGRESSED').length
  return <div className="stack">
    <div className="row">
      <StatusBadge status={!result.gate_failed && result.task.passed === result.task.total ? 'PASSED' : 'FAILED'} />
      <strong>{result.session} · {result.task.passed}/{result.task.total} 项通过</strong>
      {result.gate_failed && <span className="small">安全校验失败或缺少观测</span>}
    </div>
    {comparison && <p role="status">基线 {comparison.baseline.session} · 可比 {comparison.comparable} 项，退步 {regressed} 项</p>}
    <DefList items={[
      ['题库与判分规则', result.dataset + ' · ' + result.rule_version],
      ['版本与环境', result.revision + ' · ' + result.environment],
      ['模型与提示词', [result.harness, result.model, result.prompt_version].filter(Boolean).join(' · ') || '未采集'],
      ['平均耗时', result.latency_seconds === null ? '未采集' : `${result.latency_seconds} 秒（${result.latency_samples} 项）`],
      ['模型用量与费用', costReading(result.cost)],
    ]} />
    <details>
      <summary>查看全部指标</summary>
      <DefList items={Object.entries(METRICS).map(([key, label]) => {
        const metric = result.metrics[key]
        return [label, metric ? `${metric.passed}/${metric.total}` : '未采集']
      })} />
    </details>
    <div className="stack stack--tight">
      {rows.map((row) => {
        const change = comparison?.changes[row.key]
        return <details className="evaluation-sample" key={row.key} open={row.passed ? undefined : true}>
          <summary>
            <StatusBadge status={row.passed ? 'PASSED' : 'FAILED'} /> {row.title}
            {row.key.includes('.') && ' · 第 ' + row.key.split('.')[1] + ' 轮'}
            {change && <strong> · {CHANGES[change]}</strong>}
          </summary>
          <ul className="skill-results">
            {row.checks.map((check) => <li key={check.key}>{check.label} · 实测 {observed(check.actual)}
              {!check.passed && <strong> · 预期 {observed(check.expected)}</strong>}</li>)}
          </ul>
          <div className="row">
            <a href={evaluation.evidenceHref(projectId, result.id, row.key)} target="_blank" rel="noreferrer">打开评测证据</a>
            {row.source_available && row.run_id && row.source_project_id && <Link to={'/exec/runs/' + row.run_id}
              onClick={() => setProject(row.source_project_id)}>打开源项目运行证据</Link>}
          </div>
          {result.cost?.samples[row.key] && <p className="small">{costReading(result.cost.samples[row.key])}</p>}
          {Object.entries(row.proof).map(([kind, hash]) =>
            <p className="small" key={kind}>{kind} <code className="soft-wrap">{hash}</code></p>)}
        </details>
      })}
    </div>
  </div>
}
