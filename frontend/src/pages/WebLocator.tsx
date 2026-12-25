import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { snapshots, testRuns, webScripts } from '../api/services'
import type { Locator, LocatorCandidate, LocatorRepair, LocatorTarget, PageSnapshot, WebScript } from '../api/types'
import { SelectField, TextField } from '../components/Form'
import { Card, DefList, IdChip } from '../components/Primitives'
import { ErrorState } from '../components/States'

const NAMES = { submit: '登录提交按钮', email: '登录邮箱输入框', password: '登录密码输入框',
  login_link: '密码找回链接', add: '商品卡片加购按钮' } as const
const CANDIDATES = ['role', 'testid', 'id'] as const
const LABELS = { role: '角色与名称', testid: '测试标识', id: '元素 ID' } as const
const TERMINAL = ['SUCCEEDED', 'FAILED', 'TIMEOUT', 'CANCELLED']

function format(binding: Locator) {
  return binding.strategy === 'role' ? binding.value + ' · ' + binding.name : binding.value
}

function TargetPreview({ snapshot }: { snapshot: PageSnapshot }) {
  const [highlight, setHighlight] = useState(false)
  const id = snapshot.run_ids?.at(-1)
  const preview = snapshot.locator_result?.preview
  const run = useQuery({
    queryKey: ['locator-preview', snapshot.project_id, id],
    queryFn: () => testRuns.get(id!, snapshot.project_id),
    enabled: Boolean(preview && id),
  })
  const image = run.data?.attachments?.find(item => item.kind === 'SCREENSHOT')
  if (!preview || !id) return null
  const [x, y, width, height] = preview.box
  return <div className="stack stack--tight">
    <div className="small">{[...preview.ancestors, preview.role].join(' / ')}</div>
    {image ? <>
      <div className="small">点选框内控件查看高亮。这里是检查时的截图，操作不会发送到目标页面。</div>
      <div style={{ position: 'relative', maxWidth: 760 }}>
        <img alt="定位检查截图" src={testRuns.attachmentPath(id, image.id, snapshot.project_id)}
          style={{ display: 'block', width: '100%' }} />
        <button type="button" aria-label="高亮目标控件" aria-pressed={highlight}
          onClick={() => setHighlight(value => !value)} style={{
            position: 'absolute', left: x / 12 + '%', top: y / 7.8 + '%',
            width: width / 12 + '%', height: height / 7.8 + '%', padding: 0, cursor: 'pointer',
            background: highlight ? '#fbbf2455' : 'transparent',
            border: highlight ? '3px solid #ed7200' : '2px dashed #1164d8',
            boxShadow: highlight ? '0 0 0 3px white' : undefined,
          }} />
      </div>
    </> : <span className="small">{run.isFetching ? '正在加载截图' : '本次检查没有可用截图'}</span>}
  </div>
}

export function LocatorCheckSummary({ snapshot }: { snapshot: PageSnapshot }) {
  const check = snapshot.locator_check
  const result = snapshot.locator_result
  if (!check) return null
  const status = result?.status
  const old = check.baseline_control
  const current = result?.control
  return <div className="stack stack--tight">
    <DefList items={[
      ['控件', NAMES[check.target]],
      ['原脚本', <IdChip key="original" value={check.source_script_id}
        href={'/web/scripts?script=' + check.source_script_id} />],
      ['基线快照', <IdChip key="baseline" value={check.baseline_id}
        href={'/web/snapshots?snapshot=' + check.baseline_id} />],
      ['原定位', <code key="old" className="soft-wrap">{format(check.previous_locator)}</code>],
      ...(check.configuration ? [
        ['检查范围', <code className="soft-wrap" key="scope">{check.configuration.scope ?? '商品卡片'}</code>],
        ['目标锚点', <code className="soft-wrap" key="anchor">{check.configuration.anchor}</code>],
      ] as [string, React.ReactNode][] : []),
      ['原控件', old ? [old.id, old.label || old.text].filter(Boolean).join(' · ') : '基线未记录该控件'],
      ['新控件', current ? [current.id, current.label || current.text].filter(Boolean).join(' · ') : '—'],
      ['旧定位在新页面', result ? (String(result.previous.count ?? '—') + ' 个匹配'
        + (result.previous.verified ? '，命中原控件' : '，未通过身份校验')) : '—'],
      ['新页面目标', result ? '范围 ' + result.scope_count + ' 个，范围内控件 ' + result.control_count + ' 个' : '—'],
      ['运行证据', snapshot.run_ids?.[0] ? <Link key="run" to={'/exec/runs/' + snapshot.run_ids[0]}>查看截图与步骤</Link> : null],
    ]} />
    {old && current && <ul aria-label="快照差异">
      {(['id', 'testid', 'label', 'text', 'type', 'tag', 'semantic'] as const).map(key =>
        old[key] !== current[key] && <li key={key}>{key} · {old[key] || '空'} → {current[key] || '空'}</li>)}
    </ul>}
    <TargetPreview key={snapshot.id} snapshot={snapshot} />
    <a download={snapshot.id + '.json'} href={'data:application/json;charset=utf-8,' +
      encodeURIComponent(JSON.stringify({ id: snapshot.id, digest: snapshot.digest, check, result }, null, 2))}>
      下载检查快照
    </a>
    <p role="status">
      {status === 'HEALTHY' ? '原定位有效' : status === 'REPAIRABLE' ? '定位或控件特征已变化，已验证可用候选'
        : status === 'BLOCKED' ? '需要人工处理，当前证据不足以安全修复'
        : TERMINAL.includes(snapshot.status) ? '本次检查未取得可用证据' : '正在采集和验证定位'}
    </p>
    {snapshot.reason_code && <p className="small muted">{snapshot.reason_code}</p>}
    {result && CANDIDATES.some((key) => result.candidates[key]) && (
      <ul className="skill-results" aria-label="候选验证">
        {CANDIDATES.map((key) => {
          const candidate = result.candidates[key]
          return candidate && <li key={key}>
            {LABELS[key]} <code className="soft-wrap">{format(candidate.binding)}</code>
            {' · '}{candidate.count ?? '—'} 个匹配 · {candidate.verified ? '命中目标' : '未通过校验'}
          </li>
        })}
      </ul>
    )}
  </div>
}

export function LocatorRepairDetails({ repair }: { repair: LocatorRepair }) {
  return <Card title="定位修改">
    <DefList items={[
      ['控件', NAMES[repair.target]],
      ['原定位', <code key="before" className="soft-wrap">{format(repair.previous_locator)}</code>],
      ['新定位', <code key="after" className="soft-wrap">{format(repair.new_locator)}</code>],
      ['原脚本', <IdChip key="origin" value={repair.source_script_id}
        href={'/web/scripts?script=' + repair.source_script_id} />],
      ['基线快照', <IdChip key="before-snapshot" value={repair.baseline_id}
        href={'/web/snapshots?snapshot=' + repair.baseline_id} />],
      ['校验快照', <IdChip key="after-snapshot" value={repair.check_id}
        href={'/web/snapshots?snapshot=' + repair.check_id} />],
    ]} />
  </Card>
}

export function WebLocatorPanel({ projectId, script, onRepair }: {
  projectId: string
  script: WebScript
  onRepair: (id: string) => void
}) {
  const [target, setTarget] = useState<LocatorTarget>('submit')
  const [baseline, setBaseline] = useState('')
  const [scope, setScope] = useState('')
  const [anchor, setAnchor] = useState('')
  const [checkId, setCheckId] = useState<string | null>(null)
  const [candidate, setCandidate] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  function resetCheck() {
    setCheckId(null)
    setCandidate('')
    setConfirmed(false)
  }
  const check = useQuery({
    queryKey: ['locator-check', projectId, checkId],
    queryFn: () => snapshots.get(checkId!, projectId),
    enabled: Boolean(checkId),
    refetchInterval: (query) => TERMINAL.includes(query.state.data?.status ?? '') ? false : 1000,
  })
  const collect = useMutation({
    mutationFn: () => webScripts.checkLocator(script.id, projectId, target, baseline.trim(), scope.trim(), anchor.trim()),
    onSuccess: (snapshot) => {
      resetCheck()
      setCheckId(snapshot.id)
    },
  })
  const repair = useMutation({
    mutationFn: (name: LocatorCandidate) => webScripts.repairLocator(script.id, projectId, checkId!, name),
    onSuccess: (artifact) => onRepair(artifact.id),
  })
  const options = (['submit', 'email', 'password', 'login_link'] as LocatorTarget[])
    .map((value) => ({ value, label: NAMES[value] }))
  if (script.ir?.scenario === 'CART') options.push({ value: 'add', label: NAMES.add })
  const result = check.data?.locator_result
  const choices = CANDIDATES.flatMap((name) =>
    result?.candidates[name]?.verified ? [{ value: name, label: LABELS[name] }] : [])
  const selected = choices.some(item => item.value === candidate) ? candidate : ''
  const pending = collect.isPending || Boolean(checkId && !check.error && !TERMINAL.includes(check.data?.status ?? ''))
  const error = collect.error ?? check.error ?? repair.error
  return <Card title="定位检查与修复">
    <div className="stack">
      <SelectField label="检查控件" value={target} options={options} disabled={pending}
        onChange={(value) => {
          resetCheck(); setTarget(value as LocatorTarget); setBaseline(''); setScope(''); setAnchor('')
        }} />
      <TextField label="基线检查 ID（可选）" value={baseline} onChange={value => { resetCheck(); setBaseline(value) }} disabled={pending}
        hint="可引用页面改版前的已通过检查。" />
      <details><summary>设置控件范围和稳定锚点</summary>
        <div className="stack stack--tight">
          <TextField label="范围 CSS（可选）" value={scope} onChange={value => { resetCheck(); setScope(value) }} disabled={pending} />
          <TextField label="稳定锚点 CSS（可选）" value={anchor} onChange={value => { resetCheck(); setAnchor(value) }} disabled={pending}
            hint="先在原页面核对锚点并保存通过的基线。改版后可调整范围，锚点沿用基线。" />
        </div>
      </details>
      <div><button type="button" className="btn btn--primary" onClick={() => collect.mutate()} disabled={pending}>
        {pending ? '检查中' : '检查定位'}
      </button></div>
      {error && <ErrorState error={error} />}
      {check.data && <>
        <LocatorCheckSummary snapshot={check.data} />
        <div className="row">
          <Link to={'/web/snapshots?snapshot=' + check.data.id}>打开检查快照</Link>
          {result?.status === 'HEALTHY' && <button type="button" className="btn btn--sm"
            onClick={() => setBaseline(check.data!.id)}>使用本次检查作为基线</button>}
        </div>
      </>}
      {result?.status === 'REPAIRABLE' && <>
        <SelectField label="选择通过校验的候选" value={selected} options={[{ value: '', label: '请核对后选择' }, ...choices]}
          onChange={value => { setCandidate(value); setConfirmed(false) }} />
        {selected && <label><input type="checkbox" checked={confirmed}
          onChange={event => setConfirmed(event.target.checked)} /> 我已核对目标控件与唯一匹配候选</label>}
        <div><button className="btn btn--primary" type="button" disabled={repair.isPending || !selected || !confirmed || pending}
          onClick={() => repair.mutate(selected as LocatorCandidate)}>生成待审修复脚本</button></div>
      </>}
    </div>
  </Card>
}
