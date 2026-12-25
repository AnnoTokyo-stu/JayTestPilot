import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { skills } from '../api/services'
import type {
  SkillCheck, SkillDiagnosis, SkillDraft, SkillKind, SkillTemplate, SkillUse, SkillVersion, SkillVisibility,
} from '../api/types'
import { findModule } from '../app/modules'
import { CheckboxField, SelectField, TextAreaField, TextField } from '../components/Form'
import { Drawer, Modal } from '../components/Overlay'
import { Card, PageHeader } from '../components/Primitives'
import { EmptyState, ErrorState, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { RequireProject } from './Shared'

const MODULE = findModule('ai.skills')!
const TARGETS: Record<SkillUse['target_kind'], { label: string; route: string }> = {
  FLOW: { label: 'API 业务流版本', route: '/api/flows?flow=' },
  WEB_RUN: { label: '失败的 Web 运行', route: '/exec/runs/' },
  CASE: { label: '测试用例版本', route: '/design/cases?case=' },
  LOCATOR_CHECK: { label: '定位检查快照', route: '/web/snapshots?snapshot=' },
  PREFLIGHT: { label: 'API 预检', route: '/api/flows?preflight=' },
}
const TEMPLATE_TARGETS: Record<SkillKind, SkillUse['target_kind']> = {
  ORDER_CONSISTENCY: 'FLOW', WEB_DIAGNOSIS: 'WEB_RUN', TEST_DESIGN: 'CASE',
  LOCATOR_ANALYSIS: 'LOCATOR_CHECK', API_TESTING: 'PREFLIGHT',
}

export function SkillsPage() {
  return <>
    <PageHeader module={MODULE} />
    <RequireProject>{({ projectId }) => <Library key={projectId} projectId={projectId} />}</RequireProject>
  </>
}

function Pager({ page, more, setPage }: { page: number; more: boolean; setPage: (n: number) => void }) {
  return page > 1 || more ? <div className="row">
    <button type="button" className="btn btn--sm" onClick={() => setPage(page - 1)} disabled={page === 1}>上一页</button>
    <span className="muted small">第 {page} 页</span>
    <button type="button" className="btn btn--sm" onClick={() => setPage(page + 1)} disabled={!more}>下一页</button>
  </div> : null
}

function Library({ projectId }: { projectId: string }) {
  const [page, setPage] = useState(1)
  const [draft, setDraft] = useState<SkillVersion | 'NEW' | null>(null)
  const [params, setParams] = useSearchParams()
  const queryClient = useQueryClient()
  const versionId = params.get('version')
  const templates = useQuery({ queryKey: ['skill-templates'], queryFn: skills.templates })
  const versions = useQuery({
    queryKey: ['skills', projectId, 'versions', page],
    queryFn: () => skills.versions(projectId, page),
  })
  const selectVersion = (id: string) => setParams({ version: id })
  return <>
    <Card title="规则版本" actions={
      <button type="button" className="btn btn--primary" onClick={() => setDraft('NEW')}>新建规则</button>
    }>
      {versions.error ? <ErrorState error={versions.error} onRetry={() => void versions.refetch()} />
        : versions.isPending ? <SkeletonRows rows={3} />
        : !versions.data?.items.length ? <EmptyState title="还没有规则" message="选择一个模板创建项目规则。" />
        : <div className="table-wrap"><table className="table">
          <thead><tr><th>规则</th><th>版本</th><th>发布状态</th><th>验证</th><th>使用范围</th></tr></thead>
          <tbody>{versions.data.items.map((item) => <tr key={item.id}>
            <td><button type="button" className="btn btn--sm"
              onClick={() => selectVersion(item.id)}>{item.title}</button></td>
            <td>V{item.revision}</td>
            <td><StatusBadge status={item.status} /></td>
            <td><StatusBadge status={!item.validation ? 'PENDING' : item.validation.passed ? 'PASSED' : 'FAILED'} /></td>
            <td>{item.status === 'PUBLISHED' ? item.visibility === 'PUBLIC' ? '本地和 Harness' : '仅本地' : '—'}</td>
          </tr>)}</tbody>
        </table></div>}
      <Pager page={page} more={Boolean(versions.data?.has_more)} setPage={setPage} />
    </Card>
    <Drawer open={Boolean(versionId) && !draft} title="规则与使用记录" onClose={() => setParams({})}>
      {versionId && !draft && <Detail key={versionId} projectId={projectId} versionId={versionId}
        templates={templates.data?.items ?? []} onRevision={setDraft} />}
    </Drawer>
    <Modal open={Boolean(draft)} title={draft === 'NEW' ? '新建规则' : '创建新版本'} onClose={() => setDraft(null)}>
      {templates.error ? <ErrorState error={templates.error} onRetry={() => void templates.refetch()} />
        : draft && templates.data ? <DraftForm projectId={projectId} templates={templates.data.items}
          previous={draft === 'NEW' ? null : draft} onSuccess={(id) => {
            setDraft(null)
            setPage(1)
            selectVersion(id)
            void queryClient.invalidateQueries({ queryKey: ['skills', projectId] })
          }} /> : <SkeletonRows rows={3} />}
    </Modal>
  </>
}

function DraftForm({ projectId, templates, previous, onSuccess }: {
  projectId: string
  templates: SkillTemplate[]
  previous: SkillVersion | null
  onSuccess: (id: string) => void
}) {
  const initial = templates.find((item) => item.kind === previous?.kind) ?? templates[0]
  const [kind, setKind] = useState<SkillKind>(initial.kind)
  const [key, setKey] = useState(previous?.key ?? '')
  const [title, setTitle] = useState(previous?.title ?? initial.title)
  const [checks, setChecks] = useState(previous?.checks ?? initial.checks.map((check) => check.id))
  const [knowledgeId, setKnowledgeId] = useState(previous?.knowledge_id ?? '')
  const template = templates.find((item) => item.kind === kind)!
  const create = useMutation({
    mutationFn: (draft: SkillDraft) => skills.create(projectId, draft),
    onSuccess: (version) => onSuccess(version.id),
  })
  return <form className="stack" onSubmit={(event) => {
    event.preventDefault()
    create.mutate({ key: key.trim(), title: title.trim(), kind, checks, knowledge_id: knowledgeId.trim() || null })
  }}>
    <SelectField label="模板" value={kind} options={templates.map((item) => ({ value: item.kind, label: item.title }))}
      disabled={Boolean(previous)} onChange={(value) => {
        const next = templates.find((item) => item.kind === value)!
        setKind(next.kind)
        setTitle(next.title)
        setChecks(next.checks.map((check) => check.id))
      }} />
    <TextField label="规则标识" value={key} onChange={setKey} disabled={Boolean(previous)}
      hint="Harness 按标识查询。使用小写字母、数字或连字符。" placeholder="order-consistency" />
    <TextField label="规则名称" value={title} onChange={setTitle} />
    <fieldset className="skill-checklist"><legend>检查项</legend>
      {template.checks.map((check) => <CheckboxField key={check.id} label={check.label}
        checked={checks.includes(check.id)} onChange={(selected) =>
          setChecks(selected ? [...checks, check.id] : checks.filter((id) => id !== check.id))} />)}
    </fieldset>
    <TextField label="已发布知识条目 ID（可选）" value={knowledgeId} onChange={setKnowledgeId} placeholder="knw_…" />
    {create.error && <ErrorState error={create.error} />}
    <div><button className="btn btn--primary" disabled={create.isPending
      || !/^[a-z][a-z0-9-]{1,63}$/.test(key.trim()) || !title.trim() || !checks.length}>保存草稿</button></div>
  </form>
}

function CheckList({ checks }: { checks: SkillCheck[] }) {
  return <ul className="skill-results">{checks.map((check) => <li key={check.id} className="row">
    <StatusBadge status={check.passed ? 'PASSED' : 'FAILED'} /><span>{check.label}</span>
  </li>)}</ul>
}

function Detail({ projectId, versionId, templates, onRevision }: {
  projectId: string
  versionId: string
  templates: SkillTemplate[]
  onRevision: (version: SkillVersion) => void
}) {
  const [page, setPage] = useState(1)
  const [visibility, setVisibility] = useState<SkillVisibility>('LOCAL')
  const [publicConfirmed, setPublicConfirmed] = useState(false)
  const client = useQueryClient()
  const refresh = () => void client.invalidateQueries({ queryKey: ['skills', projectId] })
  const query = useQuery({
    queryKey: ['skills', projectId, 'detail', versionId, page],
    queryFn: () => skills.detail(projectId, versionId, page),
  })
  const validate = useMutation({ mutationFn: () => skills.validate(projectId, versionId), onSuccess: refresh })
  const review = useMutation({
    mutationFn: (action: 'PUBLISH' | 'WITHDRAW') =>
      skills.review(projectId, versionId, action, visibility, publicConfirmed),
    onSuccess: refresh,
  })
  if (query.error) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />
  if (!query.data) return <SkeletonRows rows={4} />
  const version = query.data
  const labels = templates.find((item) => item.kind === version.kind)?.checks ?? []
  const error = validate.error ?? review.error
  return <div className="stack">
    <div className="stack stack--tight">
      <strong>{version.title} · V{version.revision}</strong>
      <div className="row"><code>{version.key}</code><StatusBadge status={version.status} /></div>
      {version.knowledge_id && <Link to={'/ai/knowledge?source=' + version.knowledge_id}>查看引用资料版本</Link>}
      <ul className="skill-results">{version.checks.map((id) =>
        <li key={id}>{labels.find((check) => check.id === id)?.label ?? id}</li>)}</ul>
    </div>
    {error && <ErrorState error={error} />}
    <Card title="样本验证" actions={version.status === 'DRAFT' &&
      <button type="button" className="btn btn--sm" disabled={validate.isPending}
        onClick={() => validate.mutate()}>运行验证</button>}>
      {version.validation ? <div className="stack stack--tight">
        <div><StatusBadge status={version.validation.passed ? 'PASSED' : 'FAILED'} /></div>
        {version.validation.missing.length > 0 && <p role="alert">草稿缺少模板必需的检查项。</p>}
        {version.validation.cases.map((sample) => <details key={sample.name}>
          <summary>{sample.name} · {sample.passed ? '符合预期' : '与预期不符'}</summary>
          <p className="muted small">预期{sample.expected ? '通过' : '拦截'}，实际{sample.actual ? '通过' : '拦截'}</p>
          <CheckList checks={sample.checks} />
        </details>)}
      </div> : <p className="muted">运行样本验证后可以审核发布。</p>}
    </Card>
    {version.status === 'DRAFT' && version.validation?.passed && <Card title="审核发布">
      <form className="stack" onSubmit={(event) => { event.preventDefault(); review.mutate('PUBLISH') }}>
        <SelectField label="发布范围" value={visibility} onChange={(value) => {
          setVisibility(value as SkillVisibility)
          setPublicConfirmed(false)
        }} options={[
          { value: 'LOCAL', label: '仅本地' },
          { value: 'PUBLIC', label: '公开规则，可由 Harness 读取' },
        ]} />
        {visibility === 'PUBLIC' && <CheckboxField label="我已核对规则和引用资料，确认可以公开"
          checked={publicConfirmed} onChange={setPublicConfirmed} />}
        <div><button className="btn btn--primary"
          disabled={review.isPending || (visibility === 'PUBLIC' && !publicConfirmed)}>审核并发布</button></div>
      </form>
    </Card>}
    <div className="row">
      <button type="button" className="btn" onClick={() => onRevision(version)}>创建新版本</button>
      {version.status === 'PUBLISHED' && <button type="button" className="btn"
        disabled={review.isPending} onClick={() => review.mutate('WITHDRAW')}>撤回发布</button>}
    </div>
    {version.status === 'PUBLISHED' && <UseForm projectId={projectId} version={version} onSuccess={() => {
      setPage(1)
      refresh()
    }} />}
    <Card title="使用记录">
      {!version.usages.length ? <p className="muted">还没有使用记录。</p> : version.usages.map((use) =>
        <details key={use.id} className="skill-usage">
          <summary>{use.result.passed ? '检查通过' : '待补充'} · {TARGETS[use.target_kind].label}</summary>
          <p><Link to={TARGETS[use.target_kind].route + use.target_id}>
            {use.target_id}</Link></p>
          <CheckList checks={use.result.checks} />
          {use.result.evidence && <details><summary>绑定的证据</summary>
            <ul className="skill-results">{Object.entries(use.result.evidence).filter(([, value]) => value != null)
              .map(([key, value]) => <li key={key}>{key} <code className="soft-wrap">{String(value)}</code></li>)}</ul>
          </details>}
          {use.diagnosis && <dl>
            <dt>已观测事实</dt><dd>{use.diagnosis.observed_facts}</dd>
            <dt>待验证原因</dt><dd>{use.diagnosis.possible_causes}</dd>
          </dl>}
        </details>)}
      <Pager page={page} more={version.has_more} setPage={setPage} />
    </Card>
  </div>
}

function UseForm({ projectId, version, onSuccess }: {
  projectId: string
  version: SkillVersion
  onSuccess: () => void
}) {
  const web = version.kind === 'WEB_DIAGNOSIS'
  const [target, setTarget] = useState('')
  const [diagnosis, setDiagnosis] = useState<SkillDiagnosis>({
    failed_step: '', reason_code: '', evidence_sha256: null, observed_facts: '', possible_causes: '',
  })
  const update = (field: keyof SkillDiagnosis, value: string) =>
    setDiagnosis((current) => ({ ...current, [field]: value }))
  const record = useMutation({
    mutationFn: () => skills.use(projectId, version.id, target.trim(), web
      ? { ...diagnosis, evidence_sha256: diagnosis.evidence_sha256?.trim() || null } : null),
    onSuccess,
  })
  return <Card title="试用当前版本">
    <form className="stack" onSubmit={(event) => { event.preventDefault(); record.mutate() }}>
      <TextField label={TARGETS[TEMPLATE_TARGETS[version.kind]].label + ' ID'} value={target} onChange={setTarget} />
      {web && <>
        <TextField label="失败步骤" value={diagnosis.failed_step} onChange={(value) => update('failed_step', value)} />
        <TextField label="失败原因码" value={diagnosis.reason_code} onChange={(value) => update('reason_code', value)} />
        <TextField label="证据 SHA-256" value={diagnosis.evidence_sha256 ?? ''}
          onChange={(value) => update('evidence_sha256', value)} />
        <TextAreaField label="已观测事实" value={diagnosis.observed_facts} onChange={(value) => update('observed_facts', value)} />
        <TextAreaField label="待验证原因" value={diagnosis.possible_causes} onChange={(value) => update('possible_causes', value)} />
      </>}
      {record.error && <ErrorState error={record.error} />}
      {record.data && <p role="status">{record.data.result.passed ? '已保存通过的使用记录' : '已保存待补充的使用记录'}</p>}
      <div><button className="btn btn--primary" disabled={!target.trim() || record.isPending}>检查并保存记录</button></div>
    </form>
  </Card>
}
