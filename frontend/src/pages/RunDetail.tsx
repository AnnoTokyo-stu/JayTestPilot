/*
 * 运行详情与证据。
 * GET /test-runs/{id}、GET /test-runs/{id}/evidence/{evidence_id}、
 * GET /test-runs/{id}/attachments/{attachment_id}
 *
 * Web 运行还会带回 PRD 溯源链：document → requirement → case_version →
 * page_snapshot → script_sha256 → run → steps → evidence。
 */

import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft, Download, RefreshCw } from 'lucide-react'
import { testRuns } from '../api/services'
import type { AttachmentRef, RunStep, TestRun } from '../api/types'
import { findModule } from '../app/modules'
import { useUi } from '../app/store'
import { Drawer } from '../components/Overlay'
import { LocatorRepairDetails } from './WebLocator'
import {
  Bars,
  Card,
  DefList,
  IdChip,
  JsonBlock,
  Timestamp,
} from '../components/Primitives'
import { EmptyState, ErrorState, LoadingState, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { RequireProject } from './Shared'

const MODULE = findModule('exec.run')!

export function RunDetailPage() {
  const { runId } = useParams<{ runId: string }>()
  const [params] = useSearchParams()
  const project = params.get('project')

  return (
    <>
      <header className="overview-head">
        <div><h1>{MODULE.title}</h1><p className="small muted truncate" title={runId}>执行中心 / {runId}</p></div>
        <Link to="/exec/tasks" className="btn"><ArrowLeft size={13} aria-hidden /> 返回执行中心</Link>
      </header>
      {!runId ? (
        <Card>
          <EmptyState title="缺少运行 ID" />
        </Card>
      ) : project ? <Body runId={runId} projectId={project} /> : (
        <RequireProject>
          {({ projectId }) => <Body runId={runId} projectId={projectId} />}
        </RequireProject>
      )}
    </>
  )
}

function Body({ runId, projectId }: { runId: string; projectId: string }) {
  const [params, setParams] = useSearchParams()
  const [expandedRun, setExpandedRun] = useState<string>()
  const evidenceId = params.get('evidence')
  const attachmentId = params.get('attachment')
  function setPreview(key: 'evidence' | 'attachment', value?: string) {
    const next = new URLSearchParams(params)
    next.delete('evidence')
    next.delete('attachment')
    if (value) next.set(key, value)
    setParams(next)
  }

  const runQuery = useQuery({
    queryKey: ['test-run', runId, projectId],
    queryFn: () => testRuns.get(runId, projectId),
    // 执行中的运行需要刷新才能看到新步骤；不做自动轮询，由用户决定。
  })

  const evidenceQuery = useQuery({
    queryKey: ['evidence', runId, evidenceId, projectId],
    queryFn: () => testRuns.evidence(runId, evidenceId!, projectId),
    enabled: Boolean(evidenceId),
  })

  if (runQuery.error) {
    return (
      <Card>
        <ErrorState error={runQuery.error} onRetry={() => void runQuery.refetch()} />
      </Card>
    )
  }

  if (runQuery.isPending) {
    return (
      <Card>
        <LoadingState label="正在查询运行详情…" />
      </Card>
    )
  }

  const run = runQuery.data
  if (!run) {
    return (
      <Card>
        <EmptyState title="未找到运行记录" message={`运行 ${runId} 在该项目下不存在。`} />
      </Card>
    )
  }

  const passed = run.steps.filter((s) => s.status.toUpperCase() === 'PASSED').length
  const failed = run.steps.filter((s) => s.status.toUpperCase() === 'FAILED').length
  const other = run.steps.length - passed - failed
  const assertTotal = run.steps.reduce((a, s) => a + s.assertions_total, 0)
  const assertPassed = run.steps.reduce((a, s) => a + s.assertions_passed, 0)
  const durationMs = run.steps.reduce((a, s) => a + s.duration_ms, 0)

  const isWebRun = Boolean(run.case_version_id || run.page_snapshot_id)
  const compact = run.steps.length > 0 && run.attachments?.some(
    item => item.kind === 'SCREENSHOT' || item.kind === 'PLAYWRIGHT_TRACE',
  )
  const showDetails = !compact || expandedRun === run.run_id
  const selectedAttachment = run.attachments?.find((item) => item.id === attachmentId)

  return (
    <>
      {run.steps.length > 0 && <StepOverview key={runId} run={run} project={projectId}
        preview={id => setPreview('attachment', id)} />}
      <Card
        title={`运行 ${run.run_id}`}
        hint={`第 ${run.attempt} 次尝试 · 任务 ${run.task_id}`}
        actions={
          <div className="row">
            {compact && <button type="button" className="btn btn--sm" aria-expanded={showDetails}
              aria-controls="run-details run-breakdown" onClick={() => setExpandedRun(showDetails ? undefined : run.run_id)}>
              {showDetails ? '收起运行明细' : '展开运行明细'}
            </button>}
            {['FAILED', 'TIMEOUT'].includes(run.status) && <Link className="btn btn--sm"
              to={`/ext/defects?project=${projectId}&run=${runId}`}>分流缺陷</Link>}
            <button type="button" className="btn btn--sm" onClick={() => void runQuery.refetch()}>
              <RefreshCw size={13} aria-hidden /> {runQuery.isFetching ? '刷新中…' : '刷新'}
            </button>
          </div>
        }
      >
        {compact && !showDetails && <p className="small muted">
          共 {run.steps.length} 步 · 断言通过 {assertPassed} / {assertTotal} · {durationMs} ms · 展开查看快照、步骤级断言与证据摘要
        </p>}
        <div id="run-details" hidden={!showDetails}>
        <div className="grid grid--kpi" style={{ marginBottom: 'var(--gap-grid)' }}>
          <div>
            <div className="kpi__label">运行状态</div>
            <div style={{ marginTop: 'var(--sp-2)' }}>
              <StatusBadge status={run.status} title={run.reason_code ?? run.status} />
            </div>
            <div className="kpi__note">
              退出码 {run.exit_code ?? '—'}
              {run.reason_code ? ` · ${run.reason_code}` : ''}
            </div>
          </div>
          <div>
            <div className="kpi__label">步骤</div>
            <div className="kpi__value">{run.steps.length}</div>
            <div className="kpi__note">
              {passed} 通过 · {failed} 失败{other > 0 ? ` · ${other} 其它` : ''}
            </div>
          </div>
          <div>
            <div className="kpi__label">断言</div>
            <div className="kpi__value">
              {assertPassed}/{assertTotal}
            </div>
            <div className="kpi__note">
              {assertTotal === 0 ? '该运行未声明断言' : '通过数 / 总数'}
            </div>
          </div>
          <div>
            <div className="kpi__label">步骤总耗时</div>
            <div className="kpi__value">{durationMs}</div>
            <div className="kpi__note">毫秒（各步骤之和）</div>
          </div>
        </div>

        <DefList
          items={[
            ['运行 ID', <IdChip key="a" value={run.run_id} />],
            [
              '所属任务',
              <IdChip key="t" value={run.task_id} href={`/exec/tasks?task=${run.task_id}`} />,
            ],
            ['尝试', `第 ${run.attempt} 次`],
            [
              '预检',
              run.preflight_id ? (
                <IdChip key="p" value={run.preflight_id} href={`/api/flows?preflight=${run.preflight_id}`} />
              ) : (
                <span key="p" className="muted">
                  非 API 预检路径（Web 运行走脚本审批）
                </span>
              ),
            ],
            ['环境快照', <IdChip key="e" value={run.environment_snapshot_id} />],
            [
              '批准摘要',
              <code key="d" className="mono micro">
                {run.approval_digest}
              </code>,
            ],
            ['证据完整性', <StatusBadge key="ev" status={run.evidence_status} />],
            ['资源清理', <StatusBadge key="cl" status={run.cleanup_status} />],
            ['副作用', <StatusBadge key="se" status={run.side_effects} />],
            ['开始时间', <Timestamp key="s" value={run.started_at} />],
            ['结束时间', <Timestamp key="f" value={run.finished_at} />],
          ]}
        />
        </div>
      </Card>

      <div id="run-breakdown" hidden={!showDetails}>
      {run.steps.length > 0 ? (
        <Card title="步骤结果分布">
          <Bars
            rows={[
              { label: '通过', value: passed, total: run.steps.length, tone: 'success' },
              { label: '失败', value: failed, total: run.steps.length, tone: 'danger' },
              ...(other > 0
                ? [{ label: '其它', value: other, total: run.steps.length, tone: 'neutral' }]
                : []),
            ]}
          />
        </Card>
      ) : null}

      <Card
        title="步骤级断言"
        hint="每步记录目标操作、期望与实际状态、断言计数与耗时。"
        padded={false}
      >
        {run.steps.length === 0 ? (
          <EmptyState
            title="没有步骤记录"
            message="运行未进入步骤执行阶段，或步骤证据写入失败。可查看运行状态与原因码。"
          />
        ) : (
          <div className="table-scroll">
            <table className="table">
              <thead>
                <tr>
                  <th style={{ width: 48 }}>#</th>
                  <th>步骤键</th>
                  <th>方法</th>
                  <th>路径</th>
                  <th>状态</th>
                  <th style={{ textAlign: 'right' }}>期望</th>
                  <th style={{ textAlign: 'right' }}>实际</th>
                  <th style={{ textAlign: 'right' }}>断言</th>
                  <th style={{ textAlign: 'right' }}>耗时</th>
                  <th>原因码</th>
                </tr>
              </thead>
              <tbody>
                {run.steps.map((s) => (
                  <StepRow key={s.step_id} step={s} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <div className="grid grid--half">
        <Card
          title="证据摘要"
          hint="受控 JSON 摘要，不包含凭据原文。"
          actions={
            run.evidence ? (
              <button
                type="button"
                className="btn btn--sm btn--primary"
                onClick={() => setPreview('evidence', run.evidence!.id)}
              >
                读取摘要
              </button>
            ) : undefined
          }
        >
          {run.evidence ? (
            <DefList
              items={[
                ['证据 ID', <IdChip key="a" value={run.evidence.id} />],
                ['类型', <span key="k" className="chip">{run.evidence.kind}</span>],
                [
                  'SHA-256',
                  <code key="h" className="mono micro">
                    {run.evidence.sha256}
                  </code>,
                ],
              ]}
            />
          ) : (
            <EmptyState title="无证据引用" message="该运行没有返回证据摘要引用。" />
          )}
        </Card>

        <Card
          title="附件"
          hint="失败截图与受控 Trace。Trace 保留操作与时间线，省略凭据、DOM、网络正文与参数。"
        >
          {run.attachments && run.attachments.length > 0 ? (
            <div className="stack">
              {run.attachments.map((a) => (
                <div className="row row--between" style={{ flexWrap: 'wrap' }} key={a.id}>
                  <span className="stack" style={{ gap: 0, minWidth: 0 }}>
                    <span className="small">{attachmentTitle(a)}</span>
                    <code className="chip truncate" style={{ maxWidth: 220 }}>
                      {a.id}
                    </code>
                  </span>
                  <div className="row" style={{ flexWrap: 'wrap' }}>
                    {['SCREENSHOT', 'PLAYWRIGHT_TRACE'].includes(a.kind) && (
                      <button type="button" className="btn btn--sm" onClick={() => setPreview('attachment', a.id)}>
                        {a.kind === 'SCREENSHOT' ? '查看截图' : '查看时间线'}
                      </button>
                    )}
                    <a className="btn btn--sm" href={testRuns.attachmentPath(run.run_id, a.id, projectId)} download>
                      <Download size={13} aria-hidden /> 下载
                    </a>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState
              title="无附件"
              message={
                run.status.toUpperCase() === 'SUCCEEDED'
                  ? '运行成功，没有失败截图或 Trace。'
                  : '该运行没有附件记录。'
              }
            />
          )}
        </Card>
      </div>

      </div>
      {run.reason_code === 'LOCATOR_STALE' && run.web_artifact_id && (
        <Card title="定位证据已失效">
          <p role="status">页面已变化，Runner 已停止。请从脚本重新检查定位并审核。</p>
          <Link to={'/web/scripts?script=' + run.web_artifact_id}>打开脚本的定位检查</Link>
        </Card>
      )}
      {run.locator_repair && <LocatorRepairDetails repair={run.locator_repair} />}
      {isWebRun ? (
        <Card
          title="PRD 溯源链"
          hint="从需求指定位置追到用例版本、快照、脚本摘要与本次运行。"
        >
          <DefList
            items={[
              [
                '来源文档',
                run.document_id ? (
                  <IdChip key="d" value={run.document_id} href={`/design/documents?document=${run.document_id}`} />
                ) : null,
              ],
              ['原文位置', run.source_location ? <code key="l" className="chip">{run.source_location}</code> : null],
              [
                '需求',
                run.requirement_id ? <IdChip key="r" value={run.requirement_id} /> : null,
              ],
              [
                '用例版本',
                run.case_version_id ? (
                  <IdChip key="c" value={run.case_version_id} href={`/design/cases?case=${run.case_version_id}`} />
                ) : null,
              ],
              ['用例修订', run.case_revision !== undefined ? `r${run.case_revision}` : null],
              [
                'Page Snapshot',
                run.page_snapshot_id ? (
                  <IdChip key="s" value={run.page_snapshot_id} href={`/web/snapshots?snapshot=${run.page_snapshot_id}`} />
                ) : null,
              ],
              [
                'Web 脚本资产',
                run.web_artifact_id ? (
                  <IdChip key="w" value={run.web_artifact_id} href={`/web/scripts?script=${run.web_artifact_id}`} />
                ) : null,
              ],
              [
                '脚本 SHA-256',
                run.script_sha256 ? (
                  <code key="h" className="mono micro">
                    {run.script_sha256}
                  </code>
                ) : null,
              ],
            ]}
          />
        </Card>
      ) : null}

      <Drawer
        open={Boolean(evidenceId)}
        onClose={() => setPreview('evidence')}
        title="证据摘要"
        subtitle={evidenceId ?? undefined}
      >
        {evidenceQuery.error ? (
          <ErrorState error={evidenceQuery.error} onRetry={() => void evidenceQuery.refetch()} />
        ) : evidenceQuery.isPending ? (
          <SkeletonRows rows={8} />
        ) : (
          <JsonBlock value={evidenceQuery.data} label="受控 JSON 摘要" />
        )}
      </Drawer>
      <Drawer open={Boolean(attachmentId)} title={selectedAttachment ? attachmentTitle(selectedAttachment) : '附件'}
        onClose={() => setPreview('attachment')} subtitle={selectedAttachment?.id}>
        {selectedAttachment ? (
          <AttachmentPreview key={selectedAttachment.id} attachment={selectedAttachment} runId={runId} projectId={projectId} />
        ) : <EmptyState title="该运行没有此附件" />}
      </Drawer>
    </>
  )
}

function StepOverview({ run, project, preview }: {
  run: TestRun
  project: string
  preview: (id: string) => void
}) {
  const [selected, select] = useState<string>()
  const step = run.steps.find(s => s.step_id === selected)
    ?? run.steps.find(s => s.status === 'FAILED') ?? run.steps[0]
  const screen = run.attachments?.find(a => a.kind === 'SCREENSHOT')
  const trace = run.attachments?.find(a => a.kind === 'PLAYWRIGHT_TRACE')
  return <>
    <section className="run-summary">
      <div className="row">
        <StatusBadge status={run.status} />
        {run.reason_code && <code>{run.reason_code}</code>}
        <span className="muted">第 {run.attempt} 次尝试</span>
      </div>
      <div className="row">清理 <StatusBadge status={run.cleanup_status} />
        证据 <StatusBadge status={run.evidence_status} /></div>
    </section>
    <div className="step-overview">
      <section className="step-index">
        <h2>执行步骤</h2>
        {run.steps.map(s => <button type="button" key={s.step_id}
          aria-pressed={step === s} onClick={() => select(s.step_id)}>
          <span className="muted">{String(s.ordinal).padStart(2, '0')}</span>
          <span>{s.key}</span><StatusBadge status={s.status} />
          <span className="muted">{s.duration_ms / 1000} s</span>
        </button>)}
      </section>
      <section className="step-focus" aria-live="polite">
        <h2>第 {step.ordinal} 步 · {step.key}</h2>
        <div className="row">
          <div>步骤状态<br /><StatusBadge status={step.status} /></div>
          <div>断言通过<strong>{step.assertions_total ? `${step.assertions_passed} / ${step.assertions_total}` : '—'}</strong></div>
        </div>
        {step.reason_code && <code>{step.reason_code}</code>}
        <h3>运行附件</h3>
        <div className="row">
          {screen && <button type="button" className="btn btn--primary" onClick={() => preview(screen.id)}>查看失败截图</button>}
          {trace && <a className="btn" href={testRuns.attachmentPath(run.run_id, trace.id, project)} download>下载受控 Trace</a>}
          {!screen && !trace && <span className="muted">本次运行未附截图或 Trace</span>}
        </div>
        <p className="muted">附件属于本次运行，切换步骤只更新步骤摘要。</p>
      </section>
    </div>
  </>
}

function attachmentTitle(item: AttachmentRef): string {
  if (item.kind === 'SCREENSHOT') return '失败截图'
  if (item.kind === 'PLAYWRIGHT_TRACE') return 'Playwright Trace'
  return item.kind
}

function AttachmentPreview({ attachment, runId, projectId }: {
  attachment: AttachmentRef; runId: string; projectId: string;
}) {
  const [imageFailed, setImageFailed] = useState(false)
  const path = testRuns.attachmentPath(runId, attachment.id, projectId)
  const trace = useQuery({
    queryKey: ['run-trace', runId, projectId, attachment.id],
    queryFn: () => testRuns.timeline(runId, attachment.id, projectId),
    enabled: attachment.kind === 'PLAYWRIGHT_TRACE',
  })
  return <div className="stack">
    <div><a className="btn btn--sm" href={path} download><Download size={13} aria-hidden /> 下载原件</a></div>
    {attachment.sha256 && <DefList items={[['SHA-256', <code className="soft-wrap">{attachment.sha256}</code>]]} />}
    {attachment.kind === 'SCREENSHOT' && (imageFailed ? <EmptyState title="截图暂时无法加载" /> :
      <img src={path} alt="运行失败时的页面截图" onError={() => setImageFailed(true)}
        style={{ display: 'block', maxWidth: '100%', height: 'auto' }} />)}
    {attachment.kind === 'PLAYWRIGHT_TRACE' && (
      trace.isError ? <ErrorState error={trace.error} onRetry={() => void trace.refetch()} /> :
      !trace.data ? <LoadingState label="正在读取受控 Trace…" /> :
      !trace.data.events.length ? <EmptyState title="此 Trace 没有可预览操作" /> :
      <>
        <p className="small muted">相对首个操作的时间（毫秒） · 显示 {trace.data.events.length}/{trace.data.total} 项</p>
        <div className="table-scroll"><table className="table" aria-label="Trace 操作时间线">
          <thead><tr><th>操作</th><th>起点</th><th>耗时</th></tr></thead>
          <tbody>{trace.data.events.map((event, index) => (
            <tr key={index}><td className="mono small soft-wrap">{event.operation}</td>
              <td className="tabular">{event.offset_ms}</td>
              <td className="tabular">{event.duration_ms ?? '—'}</td></tr>
          ))}</tbody>
        </table></div>
      </>
    )}
  </div>
}

function StepRow({ step }: { step: RunStep }) {
  const { theme } = useUi()
  const [open, setOpen] = useState(false)
  const mismatch =
    step.expected_status !== null &&
    step.http_status !== null &&
    step.expected_status !== step.http_status

  return (
    <>
      <tr
        onClick={() => setOpen((v) => !v)}
        tabIndex={0}
        role="button"
        aria-expanded={open}
        style={{ cursor: 'pointer' }}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            setOpen((v) => !v)
          }
        }}
      >
        <td className="tabular muted">{step.ordinal}</td>
        <td>
          <strong className="small">{step.key}</strong>
        </td>
        <td>
          <span className="chip">{step.method}</span>
        </td>
        <td>
          <code className="small mono truncate" style={{ maxWidth: 220, display: 'block' }}>
            {step.path}
          </code>
        </td>
        <td>
          <StatusBadge status={step.status} title={step.reason_code ?? step.status} />
        </td>
        <td style={{ textAlign: 'right' }} className="tabular small">
          {step.expected_status ?? '—'}
        </td>
        <td
          style={{
            textAlign: 'right',
            color: mismatch ? 'var(--status-danger)' : undefined,
            fontWeight: mismatch ? 'var(--fw-semibold)' : undefined,
          }}
          className="tabular small"
        >
          {step.http_status ?? '—'}
        </td>
        <td style={{ textAlign: 'right' }} className="tabular small">
          {step.assertions_total === 0 ? (
            <span className="muted">—</span>
          ) : (
            `${step.assertions_passed}/${step.assertions_total}`
          )}
        </td>
        <td style={{ textAlign: 'right' }} className="tabular small">
          {step.duration_ms} ms
        </td>
        <td>
          {step.reason_code ? (
            <code className="chip">{step.reason_code}</code>
          ) : (
            <span className="muted micro">—</span>
          )}
        </td>
      </tr>
      {open ? (
        <tr>
          <td colSpan={10} style={{ background: theme === 'light' ? 'var(--bg-inset)' : 'var(--bg-elevated)' }}>
            <DefList
              items={[
                ['步骤 ID', <IdChip key="a" value={step.step_id} />],
                ['序号', step.ordinal],
                ['步骤键', step.key],
                ['方法与路径', `${step.method} ${step.path}`],
                ['状态', <StatusBadge key="s" status={step.status} />],
                [
                  '期望 / 实际 HTTP',
                  step.expected_status === null && step.http_status === null
                    ? 'UI 步骤不记录 HTTP 状态'
                    : `${step.expected_status ?? '—'} / ${step.http_status ?? '—'}`,
                ],
                ['断言', `${step.assertions_passed} / ${step.assertions_total}`],
                ['耗时', `${step.duration_ms} ms`],
                ['原因码', step.reason_code],
              ]}
            />
          </td>
        </tr>
      ) : null}
    </>
  )
}

export type { TestRun }
