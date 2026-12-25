/*
 * 测试用例与版本。
 * GET /test-case-versions/{id}、PATCH /test-case-versions/{id}（创建新版本，201）、
 * POST /test-case-versions/{id}/review、GET /test-case-versions/{id}/diff
 *
 * 后端无用例列表接口；本页按版本 ID 查询，并把本次会话内查看过的 ID 作为书签。
 * 请求体按 OpenAPI：
 *   CaseEdit   { title, scenario: CART|LOGIN_REJECTED, expected, steps: string[], data? }，全部必填
 *   CaseReview { decision: APPROVED|REJECTED, confirmation? }，没有 note 字段
 * 需求解析留下的待确认点在需求上（RequirementOut.unresolved），审核时用 confirmation 说明依据。
 */

import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { GitCompare, Pencil, Plus, RefreshCw, ShieldCheck, Trash2 } from 'lucide-react'
import { testCases } from '../api/services'
import type { CaseDiffEntry, CaseScenario, CaseVersion } from '../api/types'
import { errorText } from '../api/client'
import { findModule } from '../app/modules'
import { useRecentIds } from '../app/recent'
import { Modal } from '../components/Overlay'
import {
  JsonField,
  SelectField,
  TextAreaField,
  TextField,
  isValidJson,
  parseJsonOr,
} from '../components/Form'
import { LookupPanel } from '../components/LookupPanel'
import { Card, DefList, IdChip, JsonBlock, PageHeader } from '../components/Primitives'
import { EmptyState, ErrorState, GapNotice, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/Toast'
import { RequireProject } from './Shared'

const MODULE = findModule('design.cases')!

const SCENARIOS: CaseScenario[] = ['CART', 'LOGIN_REJECTED', 'HTTP_READ']

type EditBody = Parameters<typeof testCases.edit>[2]

export function CasesPage() {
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
  const [editOpen, setEditOpen] = useState(false)
  const [reviewOpen, setReviewOpen] = useState(false)
  const [compareTo, setCompareTo] = useState('')
  const recent = useRecentIds('cases', projectId)

  const caseId = params.get('case')

  const caseQuery = useQuery({
    queryKey: ['case', caseId, projectId],
    queryFn: () => testCases.get(caseId!, projectId),
    enabled: Boolean(caseId),
  })

  const diffQuery = useQuery({
    queryKey: ['case-diff', caseId, compareTo, projectId],
    queryFn: () => testCases.diff(caseId!, projectId, compareTo),
    enabled: Boolean(caseId) && Boolean(compareTo),
  })

  useEffect(() => {
    if (caseQuery.data) recent.remember(caseQuery.data.id)
  }, [caseQuery.data, recent])

  const edit = useMutation({
    mutationFn: (body: EditBody) => testCases.edit(caseId!, projectId, body),
    onSuccess: (c) => {
      toast.success(`已创建新版本：r${c.revision}（${c.id}）`)
      void qc.invalidateQueries({ queryKey: ['case'] })
      void qc.invalidateQueries({ queryKey: ['coverage'] })
      setEditOpen(false)
      setParams({ case: c.id })
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const review = useMutation({
    mutationFn: (vars: { decision: 'APPROVED' | 'REJECTED'; confirmation: string | null }) =>
      testCases.review(caseId!, projectId, vars),
    onSuccess: (c) => {
      toast.success(`审核已提交：${c.review_status}`)
      void qc.invalidateQueries({ queryKey: ['case'] })
      void qc.invalidateQueries({ queryKey: ['coverage'] })
      setReviewOpen(false)
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const cv = caseQuery.data

  const diffEntries: CaseDiffEntry[] = (() => {
    const raw = diffQuery.data
    if (!raw) return []
    if (Array.isArray(raw.entries)) return raw.entries
    // 该接口无响应模型；兼容把差异数组放在其它常见键上的情况。
    for (const key of ['changes', 'diff', 'items']) {
      const v = (raw as Record<string, unknown>)[key]
      if (Array.isArray(v)) return v as CaseDiffEntry[]
    }
    return []
  })()

  return (
    <>
      <GapNotice items={MODULE.restGaps ?? []} />

      <LookupPanel
        kind="cases"
        projectId={projectId}
        label="用例版本"
        placeholder="casev_…"
        hint="可从需求覆盖页点击用例版本进入，或直接粘贴版本 ID。"
        activeId={caseId}
        onPick={(id) => setParams({ case: id })}
      >
        <Link to="/design/requirements" className="btn btn--sm">
          从需求覆盖进入
        </Link>
      </LookupPanel>

      {!caseId ? (
        <Card>
          <EmptyState
            title="先选择用例版本"
            message="用例由 PRD 解析生成草稿，经人工审核后才能生成脚本。"
            action={
              <Link to="/design/requirements" className="btn btn--sm btn--primary">
                前往需求与覆盖
              </Link>
            }
          />
        </Card>
      ) : (
        <>
          <Card
            title="版本详情"
            hint="修改会创建新版本；审核通过的版本才可用于脚本生成与正式计划。"
            actions={
              <>
                <button
                  type="button"
                  className="btn btn--sm"
                  onClick={() => void caseQuery.refetch()}
                >
                  <RefreshCw size={13} aria-hidden /> 刷新
                </button>
                <button
                  type="button"
                  className="btn btn--sm"
                  disabled={!cv}
                  onClick={() => setEditOpen(true)}
                >
                  <Pencil size={13} aria-hidden /> 创建新版本
                </button>
                <button
                  type="button"
                  className="btn btn--sm btn--primary"
                  disabled={!cv}
                  onClick={() => setReviewOpen(true)}
                >
                  <ShieldCheck size={13} aria-hidden /> 审核
                </button>
              </>
            }
          >
            {caseQuery.error ? (
              <ErrorState error={caseQuery.error} onRetry={() => void caseQuery.refetch()} />
            ) : caseQuery.isPending ? (
              <SkeletonRows rows={6} />
            ) : cv ? (
              <div className="stack">
                <DefList
                  items={[
                    ['版本 ID', <IdChip key="a" value={cv.id} />],
                    ['用例 ID', <IdChip key="c" value={cv.case_id} />],
                    ['修订号', `r${cv.revision}`],
                    ['审核状态', <StatusBadge key="s" status={cv.review_status} />],
                    ['审核人', cv.reviewed_by],
                    ['标题', cv.title],
                    ['场景', <span key="sc" className="chip">{cv.scenario}</span>],
                    [
                      '原文位置',
                      cv.source_location ? (
                        <code key="l" className="chip">
                          {cv.source_location}
                        </code>
                      ) : null,
                    ],
                    [
                      '关联需求',
                      cv.requirement_id ? (
                        <IdChip
                          key="r"
                          value={cv.requirement_id}
                          href={`/design/requirements?requirement=${cv.requirement_id}`}
                        />
                      ) : null,
                    ],
                    ['预期', cv.expected],
                  ]}
                />

                <div className="stack stack--tight">
                  <strong className="small">步骤（{cv.steps.length}）</strong>
                  {cv.steps.length === 0 ? (
                    <span className="muted small">该版本没有步骤。</span>
                  ) : (
                    <ol className="stack stack--tight" style={{ paddingLeft: '1.4em', margin: 0 }}>
                      {cv.steps.map((step, i) => (
                        <li key={i} className="small">
                          {step}
                        </li>
                      ))}
                    </ol>
                  )}
                </div>

                {cv.data && Object.keys(cv.data).length > 0 ? (
                  <JsonBlock value={cv.data} label="结构化数据 data" />
                ) : null}

                <details>
                  <summary className="small muted" style={{ cursor: 'pointer' }}>
                    查看后端原始响应
                  </summary>
                  <div style={{ marginTop: 'var(--sp-3)' }}>
                    <JsonBlock value={cv} />
                  </div>
                </details>
              </div>
            ) : (
              <EmptyState title="未找到用例版本" />
            )}
          </Card>

          <Card title="版本差异比较" hint="只能比较同一用例的两个版本，否则后端返回 400 VALIDATION_ERROR。">
            <div className="row" style={{ gap: 'var(--sp-3)', alignItems: 'flex-end' }}>
              <div style={{ flex: '1 1 300px' }}>
                <TextField
                  label="对比版本 compare_to"
                  mono
                  value={compareTo}
                  onChange={setCompareTo}
                  placeholder="同一用例的另一个版本 ID"
                  hint={cv ? `当前用例为 ${cv.case_id}。` : undefined}
                />
              </div>
              {compareTo ? (
                <button type="button" className="btn btn--sm" onClick={() => setCompareTo('')}>
                  清除
                </button>
              ) : null}
            </div>

            {!compareTo ? (
              <p className="small muted" style={{ marginTop: 'var(--sp-4)' }}>
                填入对比版本 ID 后自动查询差异。
              </p>
            ) : diffQuery.error ? (
              <div style={{ marginTop: 'var(--sp-4)' }}>
                <ErrorState error={diffQuery.error} onRetry={() => void diffQuery.refetch()} />
              </div>
            ) : diffQuery.isPending ? (
              <SkeletonRows rows={4} />
            ) : diffEntries.length > 0 ? (
              <div className="table-wrap" style={{ marginTop: 'var(--sp-4)' }}>
                <table className="table">
                  <thead>
                    <tr>
                      <th>字段路径</th>
                      <th>变更</th>
                      <th>原值</th>
                      <th>新值</th>
                    </tr>
                  </thead>
                  <tbody>
                    {diffEntries.map((d, i) => (
                      <tr key={`${d.path}-${i}`}>
                        <td>
                          <code className="small mono">{d.path}</code>
                        </td>
                        <td>
                          <span className="chip">{d.change}</span>
                        </td>
                        <td className="small mono micro">
                          {d.from === undefined ? '—' : JSON.stringify(d.from)}
                        </td>
                        <td className="small mono micro">
                          {d.to === undefined ? '—' : JSON.stringify(d.to)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : diffQuery.data ? (
              <div style={{ marginTop: 'var(--sp-4)' }} className="stack stack--tight">
                <span className="small muted row" style={{ gap: 4 }}>
                  <GitCompare size={13} aria-hidden /> 后端返回了差异结果，但不含可表格化的条目数组，以下为原始响应。
                </span>
                <JsonBlock value={diffQuery.data} />
              </div>
            ) : null}
          </Card>
        </>
      )}

      {cv && editOpen ? (
        <EditCaseModal
          caseVersion={cv}
          onClose={() => setEditOpen(false)}
          pending={edit.isPending}
          onSubmit={(body) => edit.mutate(body)}
        />
      ) : null}

      {cv && reviewOpen ? (
        <ReviewCaseModal
          caseVersion={cv}
          onClose={() => setReviewOpen(false)}
          pending={review.isPending}
          onSubmit={(decision, confirmation) => review.mutate({ decision, confirmation })}
        />
      ) : null}
    </>
  )
}

function EditCaseModal({
  caseVersion,
  onClose,
  pending,
  onSubmit,
}: {
  caseVersion: CaseVersion
  onClose: () => void
  pending: boolean
  onSubmit: (body: EditBody) => void
}) {
  const [title, setTitle] = useState(caseVersion.title)
  const [scenario, setScenario] = useState<CaseScenario>(caseVersion.scenario)
  const [expected, setExpected] = useState(caseVersion.expected)
  const [steps, setSteps] = useState<string[]>(
    caseVersion.steps.length > 0 ? caseVersion.steps : [''],
  )
  const [data, setData] = useState(JSON.stringify(caseVersion.data ?? {}, null, 2))

  const filledSteps = steps.map((x) => x.trim()).filter(Boolean)
  const dataOk = isValidJson(data, false)
  const ok =
    title.trim().length > 0 && expected.trim().length > 0 && filledSteps.length > 0 && dataOk

  return (
    <Modal
      open
      onClose={onClose}
      title="创建新版本"
      subtitle={`基于 ${caseVersion.id}（r${caseVersion.revision}）· PATCH 会创建新版本，旧版本保持可查`}
      width="min(720px, 100%)"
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
                title: title.trim(),
                scenario,
                expected: expected.trim(),
                steps: filledSteps,
                data: parseJsonOr<Record<string, unknown>>(data, {}),
              })
            }
          >
            {pending ? '提交中…' : '创建新版本'}
          </button>
        </>
      }
    >
      <TextField label="标题 title" required value={title} onChange={setTitle} />
      <SelectField
        label="场景 scenario"
        required
        value={scenario}
        onChange={(v) => setScenario(v as CaseScenario)}
        options={SCENARIOS.map((x) => ({ value: x, label: x }))}
        hint="后端只接受这两个场景；脚本生成器按场景决定可执行的操作集合。"
      />
      <TextAreaField
        label="预期 expected"
        required
        value={expected}
        onChange={setExpected}
        rows={3}
        hint="必须是可核对的业务结果，不能只写「操作成功」。"
      />

      <div className="stack stack--tight" style={{ marginTop: 'var(--gap-form-group)' }}>
        <div className="row row--between">
          <strong className="small">步骤 steps（{filledSteps.length}）</strong>
          <button type="button" className="btn btn--sm" onClick={() => setSteps((p) => [...p, ''])}>
            <Plus size={13} aria-hidden /> 添加步骤
          </button>
        </div>
        {steps.map((step, i) => (
          <div className="row" style={{ gap: 'var(--sp-3)', alignItems: 'flex-end' }} key={i}>
            <div style={{ flex: '1 1 auto' }}>
              <TextField
                label={`第 ${i + 1} 步`}
                value={step}
                onChange={(v) => setSteps((p) => p.map((x, j) => (j === i ? v : x)))}
              />
            </div>
            <button
              type="button"
              className="btn btn--sm btn--ghost"
              disabled={steps.length === 1}
              aria-label={`删除第 ${i + 1} 步`}
              onClick={() => setSteps((p) => p.filter((_, j) => j !== i))}
            >
              <Trash2 size={13} aria-hidden />
            </button>
          </div>
        ))}
      </div>

      <div style={{ marginTop: 'var(--gap-form-group)' }}>
        <JsonField
          label="结构化数据 data"
          value={data}
          onChange={setData}
          rows={8}
          hint="脚本按该数据断言业务结果，例如 CART 场景的 product 与 quantity。"
        />
      </div>
    </Modal>
  )
}

function ReviewCaseModal({
  caseVersion,
  onClose,
  pending,
  onSubmit,
}: {
  caseVersion: CaseVersion
  onClose: () => void
  pending: boolean
  onSubmit: (decision: 'APPROVED' | 'REJECTED', confirmation: string | null) => void
}) {
  const [decision, setDecision] = useState<'APPROVED' | 'REJECTED'>('APPROVED')
  const [confirmation, setConfirmation] = useState('')

  return (
    <Modal
      open
      onClose={onClose}
      title="审核用例版本"
      subtitle={`${caseVersion.id} · r${caseVersion.revision} · ${caseVersion.scenario}`}
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className={`btn btn--sm ${decision === 'APPROVED' ? 'btn--primary' : 'btn--danger'}`}
            disabled={pending}
            onClick={() => onSubmit(decision, confirmation.trim() || null)}
          >
            {pending ? '提交中…' : decision === 'APPROVED' ? '批准' : '驳回'}
          </button>
        </>
      }
    >
      <DefList
        items={[
          ['标题', caseVersion.title],
          ['预期', caseVersion.expected],
          ['当前状态', <StatusBadge key="s" status={caseVersion.review_status} />],
        ]}
      />
      <div style={{ marginTop: 'var(--gap-form-group)' }}>
        <SelectField
          label="审核结论 decision"
          required
          value={decision}
          onChange={(v) => setDecision(v as 'APPROVED' | 'REJECTED')}
          options={[
            { value: 'APPROVED', label: 'APPROVED（批准）' },
            { value: 'REJECTED', label: 'REJECTED（驳回）' },
          ]}
        />
        <TextAreaField
          label="确认说明 confirmation"
          value={confirmation}
          onChange={setConfirmation}
          rows={4}
          hint="来源需求仍有未确认点时，后端要求提交确认依据；不需要时可留空。接口没有单独的备注字段。"
        />
      </div>
    </Modal>
  )
}
