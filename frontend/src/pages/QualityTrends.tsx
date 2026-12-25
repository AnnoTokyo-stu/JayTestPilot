import { useId, useState, type CSSProperties, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDownRight, ArrowLeft, ArrowRight, CalendarDays, ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { qualityTrends } from '../api/services'
import type { QualityCounts, QualityCoverage, QualityFilters, QualityReport } from '../api/types'
import { findModule } from '../app/modules'
import { Field, SelectField } from '../components/Form'
import { PageHeader } from '../components/Primitives'
import { EmptyState, ErrorState, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { RequireProject } from './Shared'
import { COST_LABELS, costReading } from './ModelCalls'
import './quality-trends.css'

const MODULE = findModule('exec.trends')!
const CLOCK = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  hourCycle: 'h23',
})
const COMPACT_NUMBER = new Intl.NumberFormat('zh-CN', { notation: 'compact', maximumFractionDigits: 1 })
const TYPES = [{ value: 'all', label: '全部执行' }, { value: 'api', label: 'API' }, { value: 'web', label: 'Web' }]
const GRAINS = [{ value: 'day', label: '按天' }, { value: 'week', label: '按周' }]
const RUN_METRICS = [
  { value: 'pass_rate', label: '通过率' }, { value: 'total', label: '执行总数' },
  { value: 'passed', label: '成功数' }, { value: 'failed', label: '失败数' },
  { value: 'timeout', label: '超时数' }, { value: 'cancelled', label: '取消数' },
  { value: 'retries', label: '重试次数' },
  { value: 'inconsistent_groups', label: '结果不一致组数' },
] as const
const COVERAGE_METRICS = [
  { value: 'covered', label: '有批准用例' }, { value: 'script_ready', label: '有批准脚本' },
  { value: 'execution_passed', label: '最近执行通过' },
] as const
const REASONS: Record<string, string> = {
  UI_ASSERTION_FAILED: '页面断言失败', ASSERTION_FAILED: '业务断言失败',
  LOCATOR_STALE: '页面定位变化', UNSPECIFIED: '未记录原因码', TIMEOUT: '执行超时',
  RUNNER_PROCESS_FAILED: 'Runner 进程失败', RUNNER_TIMEOUT: 'Runner 超时',
}
const PAGE_SIZE = 6

function preset(): QualityFilters {
  const now = Date.now() + 8 * 3_600_000
  const day = (delta: number) => new Date(now - delta * 86_400_000).toISOString().slice(0, 10)
  return { start: day(29), end: day(0), grain: 'week', channel: 'all' }
}

function asRate(n: number | null) {
  return n === null ? '—' : Math.round(n * 1000) / 10 + '%'
}

function timeLabel(iso: string) {
  return CLOCK.format(new Date(iso))
}

function periodLabel(start: string, end: string) {
  return start === end ? start : start + ' 至 ' + end
}

export function QualityTrendsPage() {
  return <>
    <PageHeader module={MODULE} />
    <RequireProject>{({ projectId }) => <QualityBody key={projectId} projectId={projectId} />}</RequireProject>
  </>
}

function QualityBody({ projectId }: { projectId: string }) {
  const [filters, setFilters] = useState(preset)
  const [draft, setDraft] = useState(filters)
  const invalid = !draft.start || !draft.end || draft.start > draft.end
    || (Date.parse(draft.end) - Date.parse(draft.start)) / 86_400_000 > 365
  const query = useQuery({
    queryKey: ['quality-trends', projectId, filters], queryFn: () => qualityTrends.report(projectId, filters),
  })
  return <div className="quality-report">
    <form className="quality-filters" aria-label="质量报告筛选" onSubmit={(event) => {
      event.preventDefault()
      if (!invalid) setFilters(draft)
    }}>
      <Field label="开始日期">{(id) =>
        <input id={id} className="input" type="date" required value={draft.start} max={draft.end}
          onChange={(event) => setDraft({ ...draft, start: event.target.value })} />}</Field>
      <Field label="结束日期">{(id) =>
        <input id={id} className="input" type="date" required value={draft.end} min={draft.start}
          onChange={(event) => setDraft({ ...draft, end: event.target.value })} />}</Field>
      <SelectField label="汇总频率" value={draft.grain} options={GRAINS}
        onChange={(value) => setDraft({ ...draft, grain: value as QualityFilters['grain'] })} />
      <SelectField label="执行类型" value={draft.channel} options={TYPES}
        onChange={(value) => setDraft({ ...draft, channel: value as QualityFilters['channel'] })} />
      <button className="btn btn--primary quality-apply" type="submit" disabled={invalid}>应用筛选</button>
      {invalid && <p className="small" role="alert">请选择不超过 366 天的有效日期范围。</p>}
    </form>
    <p className="quality-range small muted"><CalendarDays size={15} aria-hidden />
      {periodLabel(filters.start, filters.end)} <span>UTC+08:00</span>
    </p>
    {query.error ? <ErrorState error={query.error} onRetry={() => void query.refetch()} />
      : query.data ? <div className="quality-sections" key={JSON.stringify(filters)}>
        <ExecutionSection report={query.data} />
        <FailureSection projectId={projectId} filters={filters} report={query.data} />
        <CoverageSection projectId={projectId} report={query.data} />
        <AgentSection report={query.data} />
        {query.data.model_cost && <CostSection cost={query.data.model_cost} />}
      </div> : <SkeletonRows rows={4} />}
  </div>
}

function Section({ title, intro, children, action }: {
  title: string; intro: string; children: ReactNode; action?: ReactNode
}) {
  const id = useId()
  return <section className="quality-section" aria-labelledby={id}>
    <header className="quality-section-head">
      <div><h2 id={id}>{title}</h2><p className="small muted">{intro}</p></div>
      {action}
    </header>
    {children}
  </section>
}

function Facts({ facts }: { facts: readonly (readonly [string, string | number])[] }) {
  return <dl className="quality-facts">{facts.map(([label, value]) => (
    <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
  ))}</dl>
}

type Point = { label: string; description: string; value: number | null }

function Series({ title, points, percent = false, money = false, children }: {
  title: string; points: Point[]; percent?: boolean; money?: boolean; children: (index: number) => ReactNode
}) {
  const [page, setPage] = useState(Math.max(0, Math.ceil(points.length / PAGE_SIZE) - 1))
  const currentPage = Math.min(page, Math.max(0, Math.ceil(points.length / PAGE_SIZE) - 1))
  const visible = points.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE)
  const [chosen, setChosen] = useState<number | null>(null)
  const startIndex = currentPage * PAGE_SIZE
  const selected = chosen !== null && chosen >= startIndex && chosen < startIndex + visible.length
    ? chosen : startIndex + visible.length - 1
  const observedMax = Math.max(money ? .00000001 : 1, ...points.map((item) => item.value ?? 0))
  const unit = money ? 10 ** Math.floor(Math.log10(observedMax)) : 1
  const smallScale = money && observedMax < .01 ? unit : 1
  const top = percent ? 100 : Math.max(4, Math.ceil(observedMax / unit / 4) * 4) * unit
  const format = (value: number | null) => value === null ? '—'
    : money ? Number(value.toPrecision(4)).toString() : value + (percent ? '%' : '')
  const compact = (value: number | null) => {
    if (value !== null && smallScale !== 1) return Number((value / smallScale).toPrecision(2)).toString()
    if (value !== null && !percent && value >= 10_000) return COMPACT_NUMBER.format(value)
    return format(value)
  }
  return <figure className="quality-chart" data-quality-chart aria-label={title}>
    <figcaption>
      <strong>{title}</strong>
      {smallScale !== 1 && <span className="small muted">刻度 × 10<sup>{Math.round(Math.log10(smallScale))}</sup></span>}
      {points.length > PAGE_SIZE && <div className="quality-pager">
        <button type="button" className="btn btn--sm" aria-label={title + '上一组'} disabled={currentPage === 0}
          onClick={() => setPage(currentPage - 1)}><ArrowLeft size={14} aria-hidden /></button>
        <button type="button" className="btn btn--sm" aria-label={title + '下一组'}
          disabled={(currentPage + 1) * PAGE_SIZE >= points.length}
          onClick={() => setPage(currentPage + 1)}><ArrowRight size={14} aria-hidden /></button>
      </div>}
    </figcaption>
    <div className="quality-plot">
      <div className="quality-axis" aria-hidden="true">
        {[top, top * .75, top * .5, top * .25, 0].map((tick) => <span key={tick}>{compact(tick)}</span>)}
      </div>
      <ol className="quality-bars" style={{ '--quality-columns': visible.length } as CSSProperties}>
        {visible.map((point, index) => <li key={point.description}>
          <button type="button" className="quality-bar" aria-pressed={selected === startIndex + index}
            aria-label={point.description + '，' + (point.value === null ? '无数据' : format(point.value))}
            onClick={() => setChosen(startIndex + index)}>
            <span className="quality-bar-value" aria-hidden="true">{compact(point.value)}</span>
            <span className="quality-bar-slot" aria-hidden="true">
              {point.value !== null && <span className="quality-bar-mark" style={{
                height: point.value === 0 ? 2 : (point.value / top * 100) + '%',
              }} />}
            </span>
            <span className="quality-bar-label" aria-hidden="true">{point.label}</span>
          </button>
        </li>)}
      </ol>
    </div>
    <div className="quality-chart-reading" aria-live="polite">{children(selected)}</div>
  </figure>
}

function ExecutionSection({ report }: { report: QualityReport }) {
  const [metric, setMetric] = useState<(typeof RUN_METRICS)[number]['value']>('pass_rate')
  const label = RUN_METRICS.find((item) => item.value === metric)!.label
  const points = report.periods.map((period) => ({
    label: period.start.slice(5).replace('-', '/'),
    description: periodLabel(period.start, period.end),
    value: metric === 'inconsistent_groups' && period.repeat_groups === 0 ? null
      : period.total === 0 ? null : metric === 'pass_rate'
      ? period.pass_rate === null ? null : Math.round(period.pass_rate * 1000) / 10
      : period[metric],
  }))
  return <Section title="执行趋势" intro="每个任务按最终结果计一次。通过率以成功、失败和超时为分母，重试按额外尝试次数计。">
    <Facts facts={executionFacts(report.total)} />
    {report.total.total > 0 ? <>
      <div className="quality-metric"><SelectField label="执行图表指标" value={metric} options={[...RUN_METRICS]}
        onChange={(value) => setMetric(value as typeof metric)} /></div>
      <Series title={label + '趋势'} points={points} percent={metric === 'pass_rate'}>{(index) => {
        const period = report.periods[index]
        return <><strong>{points[index].description}</strong><span>{period.total === 0 ? '该时段无执行记录'
          : metric === 'inconsistent_groups'
            ? `可比较 ${period.repeat_groups} 组 · 结果不一致 ${period.inconsistent_groups} 组`
            : `成功 ${period.passed} · 失败 ${period.failed} · 超时 ${period.timeout} · 取消 ${period.cancelled} · 重试 ${period.retries}`}</span></>
      }}</Series>
    </> : <EmptyState title="这个范围内没有执行记录" message="可调整日期或执行类型，查看更多记录。" />}
  </Section>
}

function executionFacts(counts: QualityCounts) {
  return [['通过率', asRate(counts.pass_rate)], ['执行总数', counts.total], ['成功', counts.passed],
    ['失败', counts.failed], ['超时', counts.timeout], ['取消', counts.cancelled], ['重试', counts.retries]] as const
}

function FailureSection({ projectId, filters, report }: { projectId: string; filters: QualityFilters; report: QualityReport }) {
  const [reason, setReason] = useState('')
  const [page, setPage] = useState(1)
  const query = useQuery({
    queryKey: ['quality-failures', projectId, filters.start, filters.end, filters.channel, reason, page],
    queryFn: () => qualityTrends.failures(projectId, filters, reason, page), enabled: Boolean(reason),
  })
  const max = report.failure_groups[0]?.total ?? 1
  return <Section title="失败分布与稳定性" intro="按最终失败或超时的原因码汇总。稳定性比较同脚本版本、同环境版本的独立执行。">
    {report.failure_groups.length > 0 ? <figure className="quality-failure-chart" data-quality-chart aria-label="失败原因分布">
      <figcaption>失败原因分布</figcaption>
      <ul>{report.failure_groups.map((item) => (
        <li key={item.reason}>
          <button type="button" aria-pressed={reason === item.reason} onClick={() => { setReason(item.reason); setPage(1) }}>
            <span className="quality-reason-line"><span>{REASONS[item.reason] ?? item.reason}</span><strong>{item.total} 次</strong></span>
            <span className="quality-reason-track" aria-hidden="true"><span style={{ width: item.total / max * 100 + '%' }} /></span>
          </button>
        </li>
      ))}</ul>
    </figure> : <p className="quality-empty small">该范围没有失败或超时记录。</p>}
    {reason && <div className="quality-drill">
      <h3>{REASONS[reason] ?? reason} · 运行明细</h3>
      {query.error ? <ErrorState error={query.error} onRetry={() => void query.refetch()} /> : query.data
        ? <>
          <ul className="quality-lines">{query.data.items.map((item) => <li key={item.task_id}>
            <div><StatusBadge status={item.status} /><span>{timeLabel(item.finished_at)}</span>
              <span>{item.step ? '失败步骤 ' + item.step : '无失败步骤记录'}</span></div>
            <Link to={item.run_id ? '/exec/runs/' + item.run_id + '?project=' + encodeURIComponent(projectId) : '/exec/tasks?task=' + item.task_id}>
              {item.run_id ? '打开运行与证据' : '打开任务'}<ChevronRight size={14} aria-hidden />
            </Link>
          </li>)}</ul>
          {query.data.items.length === 0 && <p className="small muted">当前原因码无明细。</p>}
          {(page > 1 || query.data.has_more) && <div className="quality-pager">
            <button type="button" className="btn btn--sm" disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</button>
            <button type="button" className="btn btn--sm" disabled={!query.data.has_more} onClick={() => setPage(page + 1)}>下一页</button>
          </div>}
        </> : <SkeletonRows rows={2} />}
    </div>}
    <div className="quality-drill">
      <h3>重复执行</h3>
      <Facts facts={[['可比较的版本组', report.stability.comparable], ['结果不一致', report.stability.inconsistent]]} />
      {report.stability.examples.length > 0 && <ul className="quality-lines">{report.stability.examples.map((item) =>
        <li key={Object.values(item.examples)[0]}>
          <div><strong>{item.kind === 'web' ? 'Web' : 'API'} · {item.observations} 次执行</strong>
            <code className="soft-wrap">{item.version_id}</code><span>环境版本 {item.environment_version}</span></div>
          <div>{Object.entries(item.examples).map(([status, id]) =>
            <Link key={status} to={'/exec/runs/' + id}><StatusBadge status={status} /></Link>)}</div>
        </li>
      )}</ul>}
    </div>
  </Section>
}

function coverageFacts(coverage: QualityCoverage) {
  return [['已评审需求', coverage.reviewed], ...COVERAGE_METRICS.map(({ value, label }) =>
    [label, coverage.reviewed ? `${coverage[value]} / ${coverage.reviewed}` : '—'] as const)] as const
}

function CoverageSection({ projectId, report }: { projectId: string; report: QualityReport }) {
  const [metric, setMetric] = useState<(typeof COVERAGE_METRICS)[number]['value']>('covered')
  const [snapshotId, setSnapshotId] = useState('')
  const cache = useQueryClient()
  const capture = useMutation({
    mutationFn: () => qualityTrends.capture(projectId),
    onSuccess: (item) => {
      setSnapshotId(item.id)
      void cache.invalidateQueries({ queryKey: ['quality-trends', projectId] })
    },
  })
  const snapshot = useQuery({
    queryKey: ['quality-snapshot', projectId, snapshotId], enabled: Boolean(snapshotId),
    queryFn: () => qualityTrends.snapshot(projectId, snapshotId),
  })
  const label = COVERAGE_METRICS.find((item) => item.value === metric)!.label
  const points = report.periods.map((period) => {
    const data = period.coverage?.summary
    return {
      label: period.start.slice(5).replace('-', '/'), description: periodLabel(period.start, period.end),
      value: data?.reviewed ? Math.round(data[metric] / data.reviewed * 1000) / 10 : null,
    }
  })
  const choices = report.coverage.snapshots.map((item, i) => ({
    value: item.id, label: timeLabel(item.created_at) + ' · ' + (report.coverage.snapshots.length - i),
  }))
  if (snapshotId && !choices.some((item) => item.value === snapshotId)) {
    choices.push({ value: snapshotId, label: '刚保存的快照' })
  }
  return <Section title="需求与自动化覆盖" intro="当前覆盖以已评审需求为分母。图表使用各时段最后一份实测快照。"
    action={<button className="btn btn--sm" type="button" disabled={capture.isPending} onClick={() => capture.mutate()}>
      {capture.isPending ? '保存中' : '保存覆盖快照'}
    </button>}>
    <Facts facts={coverageFacts(report.coverage.current)} />
    {capture.isSuccess && <p className="small" role="status">覆盖快照已保存 · {timeLabel(capture.data.created_at)}</p>}
    {capture.error && <ErrorState error={capture.error} />}
    {report.coverage.snapshots.length > 0
      ? <>
        <div className="quality-metric"><SelectField label="覆盖图表指标" value={metric} options={[...COVERAGE_METRICS]}
          onChange={(value) => setMetric(value as typeof metric)} /></div>
        <Series title={label + '覆盖趋势'} points={points} percent>{(index) => {
          const item = report.periods[index].coverage
          return <><strong>{points[index].description}</strong>
            {item ? <button type="button" className="btn btn--sm" onClick={() => setSnapshotId(item.id)}>查看该期快照</button>
              : <span>该时段没有覆盖快照</span>}</>
        }}</Series>
      </> : <p className="quality-empty small">选定日期内还没有快照。可保存当前覆盖，作为后续比较的依据。</p>}
    {choices.length > 0 && <div className="quality-drill">
      <div className="quality-metric"><SelectField label="覆盖快照" value={snapshotId}
        options={[{ value: '', label: '选择快照' }, ...choices]} onChange={setSnapshotId} /></div>
      {snapshot.error && <ErrorState error={snapshot.error} />}
      {snapshotId && snapshot.isPending && <SkeletonRows rows={2} />}
      {snapshot.data && <><Facts facts={coverageFacts(snapshot.data.summary)} />
        {snapshot.data.requirements.length === 0 ? <p className="small muted">该快照尚无需求。</p>
          : <ul className="quality-lines">{snapshot.data.requirements.map((row) => <li key={row.requirement_id}>
            <div><strong>{row.document_source} · V{row.document_revision}</strong><span>{row.source_location}</span>
              <span>{row.review_status === 'REVIEWED' ? [
                row.covered ? '有批准用例' : '待覆盖', row.script_ready ? '有批准脚本' : null,
                row.execution_passed ? '最近通过' : null,
              ].filter(Boolean).join(' · ') : '待评审'}</span></div>
            <Link to={'/design/requirements?requirement=' + row.requirement_id}>打开需求<ChevronRight size={14} aria-hidden /></Link>
          </li>)}</ul>}
      </>}
    </div>}
  </Section>
}

function AgentSection({ report }: { report: QualityReport }) {
  const [metric, setMetric] = useState('regressed')
  const points = report.evaluations.map((item, index) => ({
    label: '#' + (index + 1), description: `第 ${index + 1} 轮 · ${item.prompt_version ?? item.session}`,
    value: metric === 'regressed' ? item.regressed
      : item.comparable ? Math.round(item.passed / item.comparable * 1000) / 10 : null,
  }))
  return <Section title="Agent 质量变化" intro="按导入时间查看评测，使用同环境、同判分规则的首轮评测作基线，仅比较双方都有的题。">
    {points.length > 0 ? <>
      <div className="quality-metric"><SelectField label="Agent 图表指标" value={metric} onChange={setMetric}
        options={[{ value: 'regressed', label: '退步项数' }, { value: 'pass_rate', label: '可比题通过率' }]} /></div>
      <Series title={metric === 'regressed' ? 'Agent 退步项数' : 'Agent 可比题通过率'} points={points}
        percent={metric === 'pass_rate'}>{(index) => {
          const item = report.evaluations[index]
          const query = new URLSearchParams({ round: item.id })
          if (item.baseline_id) query.set('baseline', item.baseline_id)
          return <><strong>{points[index].description}</strong>
            <span>{timeLabel(item.created_at)} · 可比题通过 {item.passed}/{item.comparable} · 退步 {item.regressed} 项
              {item.gate_failed ? ' · 安全门槛未通过' : ''}</span>
            <Link to={'/ai/evaluation?' + query}>查看评测明细<ArrowDownRight size={14} aria-hidden /></Link>
          </>
        }}</Series>
    </> : <p className="quality-empty small">选定日期内没有已导入的 Agent 评测。</p>}
    {!report.model_cost && <p className="small muted">模型费用 · 未采集</p>}
  </Section>
}

function CostSection({ cost }: { cost: NonNullable<QualityReport['model_cost']> }) {
  const [selected, setSelected] = useState(0)
  const amount = cost.amounts[selected]
  const matches = (period: typeof cost.periods[number]) => period.amounts.find((item) =>
    item.kind === amount?.kind && item.currency === amount.currency)
  const title = amount ? `${COST_LABELS[amount.kind]}趋势（${amount.currency}）` : '模型调用次数'
  const points = cost.periods.map((period) => ({
    label: period.start.slice(5).replace('-', '/'), description: periodLabel(period.start, period.end),
    value: amount ? Number(matches(period)?.amount ?? NaN) : period.calls,
  })).map((point) => ({ ...point, value: Number.isNaN(point.value) ? null : point.value }))
  return <Section title="模型用量与费用" intro="按调用发生时间汇总。执行类型筛选仅用于运行数据。"
    action={<Link to="/ai/models">查看调用明细</Link>}>
    <p className="small">{costReading(cost)}</p>
    {cost.amounts.length > 1 && <div className="quality-metric"><SelectField label="费用口径" value={String(selected)}
      options={cost.amounts.map((item, i) => ({ value: String(i), label: `${COST_LABELS[item.kind]} · ${item.currency}` }))}
      onChange={(value) => setSelected(Number(value))} /></div>}
    <Series key={title} title={title} points={points} money={Boolean(amount)}>{(index) => {
      const item = matches(cost.periods[index])
      return <><strong>{points[index].description}</strong>
        <span>{amount ? (item ? `${item.amount} ${item.currency} · ${item.calls} 次调用` : '该时段未采集')
          : `${cost.periods[index].calls} 次调用 · ${cost.periods[index].uncollected} 次实际费用未采集`}</span></>
    }}</Series>
  </Section>
}
