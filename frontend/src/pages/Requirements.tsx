/*
 * 需求与覆盖。
 * GET /requirement-coverage（默认查询项目各来源的最新 PRD，可传 document_id 指定版本）、
 * POST /requirements/{id}/review
 *
 * 覆盖口径（后端实现）：用例覆盖按已审核需求中至少关联一条当前已审核用例的比例计算；
 * 脚本就绪与执行通过分别统计，执行按当前已审核用例的最近终态尝试判断。
 */

import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { RefreshCw, ShieldCheck } from 'lucide-react'
import { coverage as coverageApi, requirements as reqApi } from '../api/services'
import type { CoverageRequirement, RequirementCoverage } from '../api/types'
import { errorText } from '../api/client'
import { findModule, type ModuleDefinition } from '../app/modules'
import { DataTable, type Column } from '../components/DataTable'
import { Drawer, Modal } from '../components/Overlay'
import { TextAreaField, TextField } from '../components/Form'
import {
  Bars,
  Card,
  DefList,
  IdChip,
  PageHeader,
  Timestamp,
} from '../components/Primitives'
import { EmptyState, ErrorState, LoadingState } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/Toast'
import { RequireProject } from './Shared'

const REQ_MODULE = findModule('design.requirements')!
const COV_MODULE = findModule('manage.coverage')!

export function RequirementsPage() {
  return <CoverageScreen module={REQ_MODULE} showReview />
}

export function CoveragePage() {
  return <CoverageScreen module={COV_MODULE} />
}

function CoverageScreen({
  module,
  showReview,
}: {
  module: ModuleDefinition
  showReview?: boolean
}) {
  return (
    <>
      <PageHeader module={module} />
      <RequireProject>
        {({ projectId }) => <Body projectId={projectId} showReview={showReview} />}
      </RequireProject>
    </>
  )
}

function Body({ projectId, showReview }: { projectId: string; showReview?: boolean }) {
  const toast = useToast()
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [documentId, setDocumentId] = useState('')
  const [reviewTarget, setReviewTarget] = useState<CoverageRequirement | null>(null)

  const query = useQuery({
    queryKey: ['coverage', projectId, documentId],
    queryFn: () => coverageApi.get(projectId, documentId || undefined),
  })

  const review = useMutation({
    // 后端 RequirementReview 只接受 confirmation；提交即表示人工确认该需求。
    mutationFn: (vars: { requirementId: string; confirmation: string | null }) =>
      reqApi.review(vars.requirementId, projectId, { confirmation: vars.confirmation }),
    onSuccess: () => {
      toast.success('需求确认已提交')
      void qc.invalidateQueries({ queryKey: ['coverage'] })
      setReviewTarget(null)
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const focusedId = params.get('requirement')
  const data = query.data
  const rows = data?.requirements ?? []
  const focused = rows.find((r) => r.requirement_id === focusedId) ?? null

  const columns: Column<CoverageRequirement>[] = [
    {
      key: 'review',
      header: '需求状态',
      sortable: true,
      text: (r) => r.review_status,
      render: (r) => <StatusBadge status={r.review_status} />,
    },
    {
      key: 'id',
      header: '需求 ID',
      text: (r) => r.requirement_id,
      render: (r) => <IdChip value={r.requirement_id} />,
    },
    {
      key: 'source',
      header: '来源文档',
      sortable: true,
      text: (r) => `${r.document_source} ${r.source_location ?? ''}`,
      render: (r) => (
        <span className="stack" style={{ gap: 0, minWidth: 0 }}>
          <Link to={`/design/documents?document=${r.document_id}`} className="small truncate">
            {r.document_source}
          </Link>
          <span className="muted micro">
            r{r.document_revision}
            {r.source_location ? ` · ${r.source_location}` : ''}
          </span>
        </span>
      ),
    },
    {
      key: 'cases',
      header: '关联用例',
      align: 'right',
      sortable: true,
      text: (r) => String(r.cases.length),
      render: (r) => <span className="tabular small">{r.cases.length}</span>,
    },
    {
      key: 'covered',
      header: '用例覆盖',
      render: (r) =>
        r.covered ? <StatusBadge status="PASSED" /> : <span className="badge">未覆盖</span>,
    },
    {
      key: 'script',
      header: '脚本就绪',
      render: (r) =>
        r.script_ready ? <StatusBadge status="PASSED" /> : <span className="badge">未就绪</span>,
    },
    {
      key: 'exec',
      header: '执行通过',
      render: (r) =>
        r.execution_passed ? (
          <StatusBadge status="PASSED" />
        ) : (
          <span className="badge">未通过</span>
        ),
    },
    ...(showReview
      ? [
          {
            key: 'actions',
            header: '',
            align: 'right' as const,
            render: (r: CoverageRequirement) =>
              r.review_status.toUpperCase() === 'REVIEWED' ? (
                <span className="muted micro">已审核</span>
              ) : (
                <button
                  type="button"
                  className="btn btn--sm btn--primary"
                  onClick={(e) => {
                    e.stopPropagation()
                    setReviewTarget(r)
                  }}
                >
                  <ShieldCheck size={12} aria-hidden /> 确认
                </button>
              ),
          },
        ]
      : []),
  ]

  return (
    <>
      <Card
        title="查询范围"
        hint="默认查询项目中各来源的最新 PRD。填入 document_id 可查询指定文档版本的覆盖。"
        actions={
          <button type="button" className="btn btn--sm" onClick={() => void query.refetch()}>
            <RefreshCw size={13} aria-hidden /> {query.isFetching ? '查询中…' : '刷新'}
          </button>
        }
      >
        <div className="row" style={{ gap: 'var(--sp-3)', alignItems: 'flex-end' }}>
          <div style={{ flex: '1 1 300px' }}>
            <TextField
              label="文档 ID（可选）"
              mono
              value={documentId}
              onChange={setDocumentId}
              placeholder="doc_… 留空表示各来源最新版本"
            />
          </div>
          {documentId ? (
            <button type="button" className="btn btn--sm" onClick={() => setDocumentId('')}>
              清除
            </button>
          ) : null}
        </div>
        {data ? (
          <p className="small muted" style={{ marginTop: 'var(--sp-3)' }}>
            统计时间 <Timestamp value={data.as_of} />
            {data.document_id ? (
              <>
                {' · '}限定文档 <code className="chip">{data.document_id}</code>
              </>
            ) : (
              ' · 各来源最新 PRD'
            )}
          </p>
        ) : null}
      </Card>

      {query.error ? (
        <Card>
          <ErrorState error={query.error} onRetry={() => void query.refetch()} />
        </Card>
      ) : query.isPending ? (
        <Card>
          <LoadingState label="正在查询需求覆盖…" />
        </Card>
      ) : !data || data.summary.requirements === 0 ? (
        <Card>
          <EmptyState
            title="还没有需求记录"
            message="先在文档中心导入 PRD，后端解析出需求后这里才有覆盖统计。"
            action={
              <Link to="/design/documents" className="btn btn--sm btn--primary">
                前往文档中心
              </Link>
            }
          />
        </Card>
      ) : (
        <>
          <Summary data={data} />

          <Card
            title="需求明细"
            hint="点击行查看关联用例版本、审核状态与最近执行。"
            padded={false}
          >
            <DataTable
              rows={rows}
              columns={columns}
              rowKey={(r) => r.requirement_id}
              searchPlaceholder="按需求 ID、来源或状态过滤"
              selectedKey={focusedId}
              onRowClick={(r) => setParams({ requirement: r.requirement_id })}
              emptyMessage="该范围内没有需求。"
            />
          </Card>
        </>
      )}

      <Drawer
        open={Boolean(focused)}
        onClose={() => setParams({})}
        title="需求详情"
        subtitle={focused ? focused.document_source : undefined}
        footer={
          showReview && focused && focused.review_status.toUpperCase() !== 'REVIEWED' ? (
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setReviewTarget(focused)}
            >
              确认该需求
            </button>
          ) : undefined
        }
      >
        {focused ? (
          <div className="stack">
            <DefList
              items={[
                ['需求 ID', <IdChip key="a" value={focused.requirement_id} />],
                [
                  '来源文档',
                  <IdChip
                    key="d"
                    value={focused.document_id}
                    href={`/design/documents?document=${focused.document_id}`}
                  />,
                ],
                ['来源名称', `${focused.document_source}（r${focused.document_revision}）`],
                [
                  '原文位置',
                  focused.source_location ? (
                    <code key="l" className="chip">
                      {focused.source_location}
                    </code>
                  ) : null,
                ],
                ['审核状态', <StatusBadge key="s" status={focused.review_status} />],
                ['用例覆盖', focused.covered ? '已覆盖' : '未覆盖'],
                ['脚本就绪', focused.script_ready ? '就绪' : '未就绪'],
                ['执行通过', focused.execution_passed ? '通过' : '未通过'],
              ]}
            />

            <div className="stack stack--tight">
              <strong className="small">关联用例版本（{focused.cases.length}）</strong>
              {focused.cases.length === 0 ? (
                <span className="muted small">该需求还没有关联用例。</span>
              ) : (
                <div className="table-wrap">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>用例版本</th>
                        <th>修订</th>
                        <th>审核</th>
                        <th>脚本</th>
                        <th>最近运行</th>
                      </tr>
                    </thead>
                    <tbody>
                      {focused.cases.map((c) => (
                        <tr key={c.id}>
                          <td>
                            <IdChip value={c.id} href={`/design/cases?case=${c.id}`} />
                          </td>
                          <td className="tabular small">r{c.revision}</td>
                          <td>
                            <StatusBadge status={c.review_status} />
                          </td>
                          <td className="tabular small">
                            {c.approved_script_ids.length > 0 ? (
                              c.approved_script_ids.length
                            ) : (
                              <span className="muted">0</span>
                            )}
                          </td>
                          <td>
                            {c.latest_run ? (
                              <span className="stack" style={{ gap: 2 }}>
                                <Link to={`/exec/runs/${c.latest_run.id}`} className="row" style={{ gap: 4 }}>
                                  <StatusBadge status={c.latest_run.status} />
                                </Link>
                                <Timestamp value={c.latest_run.finished_at} />
                              </span>
                            ) : (
                              <span className="muted micro">无</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        ) : null}
      </Drawer>

      {reviewTarget ? (
        <ReviewRequirementModal
          requirement={reviewTarget}
          onClose={() => setReviewTarget(null)}
          pending={review.isPending}
          onSubmit={(confirmation) =>
            review.mutate({ requirementId: reviewTarget.requirement_id, confirmation })
          }
        />
      ) : null}
    </>
  )
}

function Summary({ data }: { data: RequirementCoverage }) {
  const s = data.summary
  const pct = Math.round(s.coverage_ratio * 100)

  return (
    <>
      <div className="grid grid--kpi">
        <Card>
          <div className="kpi__label">需求总数</div>
          <div className="kpi__value">{s.requirements}</div>
          <div className="kpi__note">其中 {s.reviewed} 条已审核</div>
        </Card>
        <Card>
          <div className="kpi__label">用例覆盖率</div>
          <div className="kpi__value">{pct}%</div>
          <div className="kpi__note" style={{ marginTop: 'var(--sp-3)' }}>
            <span className="meter">
              <span className="meter__fill" style={{ width: `${pct}%` }} />
            </span>
          </div>
        </Card>
        <Card>
          <div className="kpi__label">脚本就绪</div>
          <div className="kpi__value">{s.script_ready}</div>
          <div className="kpi__note">有当前已审核脚本的需求数</div>
        </Card>
        <Card>
          <div className="kpi__label">执行通过</div>
          <div className="kpi__value">{s.execution_passed}</div>
          <div className="kpi__note">按已审核用例的最近终态尝试判断</div>
        </Card>
      </div>

      <Card title="覆盖口径分解" hint="分母为需求总数，便于与人工核算的样本比对。">
        <Bars
          rows={[
            { label: '已审核需求', value: s.reviewed, total: s.requirements, tone: 'info' },
            { label: '已覆盖用例', value: s.covered, total: s.requirements, tone: 'accent' },
            { label: '脚本就绪', value: s.script_ready, total: s.requirements, tone: 'warning' },
            {
              label: '执行通过',
              value: s.execution_passed,
              total: s.requirements,
              tone: 'success',
            },
          ]}
        />
        <p className="small muted" style={{ marginTop: 'var(--sp-4)' }}>
          后端的 <code>coverage_ratio</code> 为 {s.coverage_ratio}，按<strong>已审核需求</strong>
          中至少关联一条当前已审核用例的比例计算，分母与上方条形图的需求总数可能不同。
        </p>
      </Card>
    </>
  )
}

function ReviewRequirementModal({
  requirement,
  onClose,
  pending,
  onSubmit,
}: {
  requirement: CoverageRequirement
  onClose: () => void
  pending: boolean
  onSubmit: (confirmation: string | null) => void
}) {
  const [confirmation, setConfirmation] = useState('')

  return (
    <Modal
      open
      onClose={onClose}
      title="确认需求"
      subtitle="待确认需求经人工明示确认后纳入覆盖统计。"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={pending}
            onClick={() => onSubmit(confirmation.trim() || null)}
          >
            {pending ? '提交中…' : '确认该需求'}
          </button>
        </>
      }
    >
      <DefList
        items={[
          ['需求 ID', <code key="a" className="mono micro">{requirement.requirement_id}</code>],
          ['来源', `${requirement.document_source} ${requirement.source_location ?? ''}`],
          ['当前状态', <StatusBadge key="s" status={requirement.review_status} />],
        ]}
      />
      <div style={{ marginTop: 'var(--gap-form-group)' }}>
        <TextAreaField
          label="确认说明 confirmation"
          value={confirmation}
          onChange={setConfirmation}
          rows={4}
          hint="解析留下未确认点时，后端要求在这里写明确认依据。接口只接受这一个字段，没有驳回选项。"
        />
      </div>
    </Modal>
  )
}
