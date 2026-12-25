/*
 * Web 脚本审核与执行。
 * POST /web-scripts、GET /web-scripts/{id}、GET /web-scripts/{id}/script、
 * POST /web-scripts/{id}/review、POST /web-scripts/{id}/runs
 *
 * 审核有效期 30 分钟；脚本再生成、用例修订或环境变化后需要重新审核。
 * 执行需要已批准的 digest 与 Idempotency-Key 请求头。
 */

import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { AlertTriangle, Play, Plus, RefreshCw, ShieldCheck } from 'lucide-react'
import { webScripts } from '../api/services'
import type { WebScript } from '../api/types'
import { errorText, newIdempotencyKey } from '../api/client'
import { useExpired } from '../app/clock'
import { findModule } from '../app/modules'
import { useRecentIds } from '../app/recent'
import { Modal } from '../components/Overlay'
import { CheckboxField, TextAreaField, TextField } from '../components/Form'
import { LookupPanel } from '../components/LookupPanel'
import {
  Card,
  CodeBlock,
  DefList,
  IdChip,
  JsonBlock,
  PageHeader,
  Timestamp,
} from '../components/Primitives'
import { EmptyState, ErrorState, GapNotice, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/Toast'
import { RequireProject } from './Shared'
import { LocatorRepairDetails, WebLocatorPanel } from './WebLocator'

const MODULE = findModule('web.scripts')!

export function WebScriptsPage() {
  return (
    <>
      <PageHeader module={MODULE} />
      <RequireProject>{({ projectId }) => <Body projectId={projectId} />}</RequireProject>
    </>
  )
}

function Body({ projectId }: { projectId: string }) {
  const toast = useToast()
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [createOpen, setCreateOpen] = useState(false)
  const [reviewOpen, setReviewOpen] = useState(false)
  const [runOpen, setRunOpen] = useState(false)
  const recent = useRecentIds('scripts', projectId)

  const scriptId = params.get('script')

  const query = useQuery({
    queryKey: ['web-script', scriptId, projectId],
    queryFn: () => webScripts.get(scriptId!, projectId),
    enabled: Boolean(scriptId),
  })

  const scriptTextQuery = useQuery({
    queryKey: ['web-script-text', scriptId, projectId],
    queryFn: () => webScripts.script(scriptId!, projectId),
    enabled: Boolean(scriptId),
  })

  useEffect(() => {
    if (query.data) recent.remember(query.data.id)
  }, [query.data, recent])

  const create = useMutation({
    mutationFn: (body: { case_version_id: string; page_snapshot_id: string }) =>
      webScripts.create({ ...body, project_id: projectId }),
    onSuccess: (s) => {
      toast.success(`脚本已生成：${s.id}`)
      setCreateOpen(false)
      setParams({ script: s.id })
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const review = useMutation({
    mutationFn: (vars: { decision: 'APPROVE' | 'REJECT'; digest: string; note: string | null }) =>
      webScripts.review(scriptId!, projectId, vars),
    onSuccess: (s) => {
      toast.success(
        s.approval_status === 'APPROVED' ? '脚本已批准，可以执行' : '脚本已驳回',
      )
      void qc.invalidateQueries({ queryKey: ['web-script'] })
      setReviewOpen(false)
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const run = useMutation({
    mutationFn: (vars: { digest: string; timeoutSeconds?: number; key: string }) =>
      webScripts.run(
        scriptId!,
        projectId,
        {
          digest: vars.digest,
          ...(vars.timeoutSeconds ? { timeout_seconds: vars.timeoutSeconds } : {}),
        },
        vars.key,
      ),
    onSuccess: ({ status, data }) => {
      toast.success(
        status === 202 ? `任务已创建：${data.task_id}` : `同一幂等键已存在任务：${data.task_id}`,
      )
      void qc.invalidateQueries({ queryKey: ['tasks'] })
      void qc.invalidateQueries({ queryKey: ['web-script', scriptId, projectId] })
      setRunOpen(false)
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const script = query.data
  const expired = useExpired(script?.expires_at)
  const approvalStatus = script?.approval_status
  const canReview =
    Boolean(script?.digest) &&
    !expired &&
    (approvalStatus === 'PENDING_REVIEW' || approvalStatus === undefined)
  const canRun = approvalStatus === 'APPROVED' && Boolean(script?.digest) && !expired

  return (
    <>
      <GapNotice items={MODULE.restGaps ?? []} />

      <LookupPanel
        kind="scripts"
        projectId={projectId}
        label="Web 脚本"
        placeholder="web_…"
        hint="由已审核用例版本与页面快照生成。审核有效期 30 分钟。"
        activeId={scriptId}
        onPick={(id) => setParams({ script: id })}
      >
        <button
          type="button"
          className="btn btn--sm btn--primary"
          onClick={() => setCreateOpen(true)}
        >
          <Plus size={13} aria-hidden /> 生成脚本
        </button>
      </LookupPanel>

      {!scriptId ? (
        <Card>
          <EmptyState
            title="先生成或查询脚本"
            message="脚本由已审核用例版本与页面快照确定性生成，人工审核后在隔离 Runner 执行。"
            action={
              <button
                type="button"
                className="btn btn--sm btn--primary"
                onClick={() => setCreateOpen(true)}
              >
                生成脚本
              </button>
            }
          />
        </Card>
      ) : (
        <Card
          title="脚本详情与审批"
          hint="启用正式用例需在项目环境显式开启 allow_dynamic_actions：用例会注册一次性合成用户并操作购物车。"
          actions={
            <>
              <button type="button" className="btn btn--sm" onClick={() => void query.refetch()}>
                <RefreshCw size={13} aria-hidden /> 刷新
              </button>
              <button
                type="button"
                className="btn btn--sm"
                disabled={!canReview}
                title={
                  canReview
                    ? undefined
                    : expired
                      ? '审核已超过 30 分钟有效期，需重新生成脚本'
                      : '当前状态不可审核'
                }
                onClick={() => setReviewOpen(true)}
              >
                <ShieldCheck size={13} aria-hidden /> 审核脚本
              </button>
              <button
                type="button"
                className="btn btn--sm btn--primary"
                disabled={!canRun}
                title={canRun ? undefined : '需要先通过人工审批'}
                onClick={() => setRunOpen(true)}
              >
                <Play size={13} aria-hidden /> 执行
              </button>
            </>
          }
        >
          {query.error ? (
            <ErrorState error={query.error} onRetry={() => void query.refetch()} />
          ) : query.isPending ? (
            <SkeletonRows rows={6} />
          ) : script ? (
            <div className="stack">
              {expired ? (
                <div
                  className="row"
                  style={{
                    gap: 'var(--sp-2)',
                    padding: 'var(--sp-3)',
                    borderRadius: 'var(--radius-control)',
                    background: 'var(--status-warning-soft)',
                    color: 'var(--status-warning)',
                  }}
                  role="status"
                >
                  <AlertTriangle size={14} aria-hidden />
                  <span className="small">
                    审核有效期已过（{new Date(script.expires_at!).toLocaleString('zh-CN', { hour12: false })}），
                    审批与执行入口已禁用，请重新生成脚本。
                  </span>
                </div>
              ) : null}

              <DefList
                items={[
                  ['脚本 ID', <IdChip key="a" value={script.id} />],
                  [
                    '用例版本',
                    script.case_version_id ? (
                      <IdChip
                        key="c"
                        value={script.case_version_id}
                        href={`/design/cases?case=${script.case_version_id}`}
                      />
                    ) : null,
                  ],
                  [
                    'Page Snapshot',
                    script.page_snapshot_id ? (
                      <IdChip
                        key="s"
                        value={script.page_snapshot_id}
                        href={`/web/snapshots?snapshot=${script.page_snapshot_id}`}
                      />
                    ) : null,
                  ],
                  ['脚本状态', <StatusBadge key="st" status={script.status} />],
                  [
                    '审批状态',
                    <StatusBadge key="ap" status={script.approval_status ?? 'PENDING_REVIEW'} />,
                  ],
                  [
                    '当前 digest',
                    script.digest ? (
                      <code key="d" className="mono micro">
                        {script.digest}
                      </code>
                    ) : null,
                  ],
                  [
                    '脚本 SHA-256',
                    script.script_sha256 ? (
                      <code key="h" className="mono micro">
                        {script.script_sha256}
                      </code>
                    ) : null,
                  ],
                  ['审核有效期至', <Timestamp key="x" value={script.expires_at} />],
                  [
                    '关联任务',
                    script.task_id ? (
                      <IdChip
                        key="t"
                        value={script.task_id}
                        href={`/exec/tasks?task=${script.task_id}`}
                      />
                    ) : null,
                  ],
                  [
                    '原因码',
                    script.reason_code ? (
                      <code key="rc" className="chip">
                        {script.reason_code}
                      </code>
                    ) : null,
                  ],
                ]}
              />

              {script.locator_repair && <LocatorRepairDetails repair={script.locator_repair} />}
              <WebLocatorPanel key={script.id} projectId={projectId} script={script} onRepair={(id) => {
                void qc.invalidateQueries({ queryKey: ['web-script'] })
                setParams({ script: id })
                toast.success('修复脚本已生成，请审核定位变更')
              }} />

              {scriptTextQuery.error ? (
                <ErrorState
                  error={scriptTextQuery.error}
                  title="脚本下载失败"
                  onRetry={() => void scriptTextQuery.refetch()}
                />
              ) : scriptTextQuery.isPending ? (
                <SkeletonRows rows={5} />
              ) : scriptTextQuery.data ? (
                <CodeBlock
                  text={scriptTextQuery.data}
                  label="待审脚本（人工核对操作、断言与 Locator）"
                />
              ) : null}

              <details>
                <summary className="small muted" style={{ cursor: 'pointer' }}>
                  查看后端原始响应
                </summary>
                <div style={{ marginTop: 'var(--sp-3)' }}>
                  <JsonBlock value={script} />
                </div>
              </details>
            </div>
          ) : (
            <EmptyState title="未找到脚本" />
          )}
        </Card>
      )}

      <CreateScriptModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        pending={create.isPending}
        onSubmit={(body) => create.mutate(body)}
      />

      {script && reviewOpen ? (
        <ReviewScriptModal
          script={script}
          onClose={() => setReviewOpen(false)}
          pending={review.isPending}
          onSubmit={(decision, note) =>
            review.mutate({ decision, digest: script.digest!, note })
          }
        />
      ) : null}

      {script && runOpen ? (
        <RunScriptModal
          script={script}
          onClose={() => setRunOpen(false)}
          pending={run.isPending}
          onSubmit={(timeoutSeconds, key) =>
            run.mutate({ digest: script.digest!, timeoutSeconds, key })
          }
        />
      ) : null}
    </>
  )
}

function CreateScriptModal({
  open,
  onClose,
  pending,
  onSubmit,
}: {
  open: boolean
  onClose: () => void
  pending: boolean
  onSubmit: (body: { case_version_id: string; page_snapshot_id: string }) => void
}) {
  const [caseId, setCaseId] = useState('')
  const [snapshotId, setSnapshotId] = useState('')

  const ok = caseId.trim().length > 0 && snapshotId.trim().length > 0

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="生成 Web 脚本"
      subtitle="需要已审核的用例版本与已完成的页面快照。"
      width="min(640px, 100%)"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={!ok || pending}
            onClick={() =>
              onSubmit({
                case_version_id: caseId.trim(),
                page_snapshot_id: snapshotId.trim(),
              })
            }
          >
            {pending ? '生成中…' : '生成脚本'}
          </button>
        </>
      }
    >
      <TextField
        label="用例版本 ID"
        required
        mono
        value={caseId}
        onChange={setCaseId}
        placeholder="casev_…"
        hint={
          <>
            可在 <Link to="/design/cases">测试用例与版本</Link> 或{' '}
            <Link to="/design/requirements">需求与覆盖</Link> 页复制。必须是已审核版本。
          </>
        }
      />
      <TextField
        label="Page Snapshot ID"
        required
        mono
        value={snapshotId}
        onChange={setSnapshotId}
        placeholder="web_…"
        hint={
          <>
            可在 <Link to="/web/snapshots">Page Snapshot 与 Locator</Link> 页复制。
          </>
        }
      />
    </Modal>
  )
}

function ReviewScriptModal({
  script,
  onClose,
  pending,
  onSubmit,
}: {
  script: WebScript
  onClose: () => void
  pending: boolean
  onSubmit: (decision: 'APPROVE' | 'REJECT', note: string | null) => void
}) {
  const [note, setNote] = useState('')
  const [confirmed, setConfirmed] = useState(false)

  return (
    <Modal
      open
      onClose={onClose}
      title="审核 Web 脚本"
      subtitle="批准即授权按该脚本版本执行。脚本再生成、用例修订或环境变化后需重新审核。"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--danger"
            disabled={pending}
            onClick={() => onSubmit('REJECT', note.trim() || null)}
          >
            驳回
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={pending || !confirmed}
            title={confirmed ? undefined : '请先确认已核对脚本与 Locator'}
            onClick={() => onSubmit('APPROVE', note.trim() || null)}
          >
            {pending ? '提交中…' : '批准'}
          </button>
        </>
      }
    >
      <DefList
        items={[
          ['脚本 ID', <code key="a" className="mono micro">{script.id}</code>],
          ['用例版本', <code key="c" className="mono micro">{script.case_version_id}</code>],
          ['快照', <code key="s" className="mono micro">{script.page_snapshot_id}</code>],
          ['提交的 digest', <code key="d" className="mono micro">{script.digest}</code>],
          ['有效期至', <Timestamp key="x" value={script.expires_at} />],
        ]}
      />
      <div style={{ marginTop: 'var(--gap-form-group)' }}>
        <CheckboxField
          label="我已核对脚本操作、业务断言与 Locator"
          checked={confirmed}
          onChange={setConfirmed}
          hint="UI 测试必须有真实业务断言，点击成功不等于通过。"
        />
        <TextAreaField label="审核备注" value={note} onChange={setNote} rows={3} />
      </div>
    </Modal>
  )
}

function RunScriptModal({
  script,
  onClose,
  pending,
  onSubmit,
}: {
  script: WebScript
  onClose: () => void
  pending: boolean
  onSubmit: (timeoutSeconds: number | undefined, key: string) => void
}) {
  const [timeout, setTimeoutValue] = useState('')
  const [key, setKey] = useState(() => newIdempotencyKey('webrun'))

  const timeoutNum = timeout.trim() ? Number(timeout) : undefined
  const timeoutError =
    timeout.trim() && (!Number.isInteger(timeoutNum) || (timeoutNum ?? 0) <= 0)
      ? '超时秒数必须是正整数'
      : null

  return (
    <Modal
      open
      onClose={onClose}
      title="执行 Web 脚本"
      subtitle="在隔离浏览器 Runner 中执行，仅访问 Compose 内网的 http://ui-sut:3000。"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={pending || Boolean(timeoutError) || !key.trim()}
            onClick={() => onSubmit(timeoutNum, key.trim())}
          >
            {pending ? '提交中…' : '创建运行'}
          </button>
        </>
      }
    >
      <DefList
        items={[
          ['脚本 ID', <code key="a" className="mono micro">{script.id}</code>],
          ['批准的 digest', <code key="d" className="mono micro">{script.digest}</code>],
        ]}
      />
      <div style={{ marginTop: 'var(--gap-form-group)' }}>
        <TextField
          label="幂等键 Idempotency-Key"
          required
          mono
          value={key}
          onChange={setKey}
          hint="同键同请求返回同一 task_id；同键异请求返回 409 IDEMPOTENCY_CONFLICT。"
        />
        <TextField
          label="超时秒数"
          value={timeout}
          onChange={setTimeoutValue}
          error={timeoutError}
          placeholder="留空使用后端默认值"
        />
      </div>
      <p className="small muted" style={{ marginTop: 'var(--sp-4)' }}>
        运行结果含来源文档、需求、用例版本、Snapshot、脚本摘要与步骤证据，失败时附截图与受控 Trace。
        可在 <Link to="/exec/tasks">执行中心</Link> 查看。
      </p>
    </Modal>
  )
}
