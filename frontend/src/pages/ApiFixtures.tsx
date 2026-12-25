/*
 * 公共 Fixture。
 * GET/POST /shared-fixtures、GET /shared-fixtures/{version_id}、
 * POST /shared-fixtures/{version_id}/review
 * 同项目同名创建新修订；审核需提交该版本的 digest。
 */

import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { Plus, RefreshCw } from 'lucide-react'
import { fixtures as fixtureApi } from '../api/services'
import type { SharedFixture } from '../api/types'
import { errorText } from '../api/client'
import { findModule } from '../app/modules'
import { DataTable, type Column } from '../components/DataTable'
import { Drawer, Modal } from '../components/Overlay'
import { JsonField, TextAreaField, TextField, isValidJson, parseJsonOr } from '../components/Form'
import { Card, DefList, IdChip, JsonBlock, PageHeader, Timestamp } from '../components/Primitives'
import { EmptyState, ErrorState, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/Toast'
import { RequireProject } from './Shared'

const MODULE = findModule('api.fixtures')!

export function ApiFixturesPage() {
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
  const [page, setPage] = useState(1)
  const [newOpen, setNewOpen] = useState(false)
  const [reviewTarget, setReviewTarget] = useState<SharedFixture | null>(null)

  const listQuery = useQuery({
    queryKey: ['fixtures', projectId, page],
    queryFn: () => fixtureApi.list(projectId, page, 25),
  })

  const focusedId = params.get('fixture')
  const detailQuery = useQuery({
    queryKey: ['fixture', focusedId, projectId],
    queryFn: () => fixtureApi.get(focusedId!, projectId),
    enabled: Boolean(focusedId),
  })

  const create = useMutation({
    mutationFn: (body: { name: string; values: Record<string, unknown> }) =>
      fixtureApi.create({ ...body, project_id: projectId }),
    onSuccess: (f) => {
      toast.success(`Fixture 版本已创建：${f.name} r${f.revision}（待审核）`)
      void qc.invalidateQueries({ queryKey: ['fixtures'] })
      setNewOpen(false)
      setParams({ fixture: f.id })
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const review = useMutation({
    mutationFn: (vars: {
      versionId: string
      decision: 'APPROVE' | 'REJECT'
      digest: string
      note: string | null
    }) =>
      fixtureApi.review(vars.versionId, projectId, {
        decision: vars.decision,
        digest: vars.digest,
        note: vars.note,
      }),
    onSuccess: (f) => {
      toast.success(`审核已提交：${f.review_status}`)
      void qc.invalidateQueries({ queryKey: ['fixtures'] })
      void qc.invalidateQueries({ queryKey: ['fixture'] })
      setReviewTarget(null)
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const columns: Column<SharedFixture>[] = [
    {
      key: 'name',
      header: '名称',
      sortable: true,
      text: (f) => f.name,
      render: (f) => <strong className="small">{f.name}</strong>,
    },
    {
      key: 'revision',
      header: '修订',
      sortable: true,
      text: (f) => String(f.revision).padStart(5, '0'),
      render: (f) => <span className="chip">r{f.revision}</span>,
    },
    {
      key: 'review',
      header: '审核状态',
      sortable: true,
      text: (f) => f.review_status,
      render: (f) => <StatusBadge status={f.review_status} />,
    },
    {
      key: 'digest',
      header: '摘要',
      text: (f) => f.digest,
      render: (f) => (
        <code className="chip truncate" style={{ maxWidth: 130 }} title={f.digest}>
          {f.digest.slice(0, 12)}…
        </code>
      ),
    },
    {
      key: 'id',
      header: '版本 ID',
      text: (f) => f.id,
      render: (f) => <IdChip value={f.id} />,
    },
    {
      key: 'reviewer',
      header: '审核人',
      optional: true,
      text: (f) => f.reviewed_by ?? '',
      render: (f) =>
        f.reviewed_by ? (
          <span className="stack" style={{ gap: 0 }}>
            <span className="small">{f.reviewed_by}</span>
            <Timestamp value={f.reviewed_at} />
          </span>
        ) : (
          <span className="muted micro">未审核</span>
        ),
    },
    {
      key: 'created',
      header: '创建时间',
      sortable: true,
      text: (f) => f.created_at,
      render: (f) => <Timestamp value={f.created_at} />,
    },
    {
      key: 'actions',
      header: '',
      align: 'right',
      render: (f) => (
        <button
          type="button"
          className="btn btn--sm btn--primary"
          onClick={(e) => {
            e.stopPropagation()
            setReviewTarget(f)
          }}
        >
          审核
        </button>
      ),
    },
  ]

  const detail = detailQuery.data

  return (
    <>
      <Card
        title="公共 Fixture 版本"
        hint="用于非敏感结构化数据。鉴权仍使用环境的 Secret 引用，不要把凭据放进 Fixture。未审核版本不能用于正式计划。"
        actions={
          <>
            <button type="button" className="btn btn--sm" onClick={() => void listQuery.refetch()}>
              <RefreshCw size={13} aria-hidden /> 刷新
            </button>
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setNewOpen(true)}
            >
              <Plus size={13} aria-hidden /> 新建版本
            </button>
          </>
        }
        padded={false}
      >
        <DataTable
          rows={listQuery.data?.items ?? []}
          columns={columns}
          rowKey={(f) => f.id}
          loading={listQuery.isPending}
          error={listQuery.error}
          onRetry={() => void listQuery.refetch()}
          searchPlaceholder="按名称、状态或 ID 过滤"
          selectedKey={focusedId}
          onRowClick={(f) => setParams({ fixture: f.id })}
          emptyMessage="该项目还没有公共 Fixture。创建后在业务流中用命名输入引用，并在预检时显式绑定版本。"
          emptyAction={
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setNewOpen(true)}
            >
              新建版本
            </button>
          }
          pagination={
            listQuery.data
              ? {
                  page: listQuery.data.page,
                  pageSize: listQuery.data.page_size,
                  total: listQuery.data.total,
                  onPageChange: setPage,
                }
              : undefined
          }
        />
      </Card>

      <Card title="在业务流中使用" hint="两步：业务流声明命名输入，预检时绑定到已审核版本。">
        <div className="stack stack--tight">
          <JsonBlock
            value={{ source: 'fixture', name: 'quantity' }}
            label="1. 业务流步骤的 inputs 里声明命名输入"
          />
          <JsonBlock
            value={{ quantity: { version_id: '<fixv_…>', key: 'count' } }}
            label="2. 创建预检时传 fixture_bindings，绑定到该版本的 values.count"
          />
          <p className="small muted">
            显式绑定会覆盖同名内联值。创建新版本后，原有预检与报告仍保留旧绑定与摘要，
            一次 Fixture 更新只影响重新绑定或新建的执行。
          </p>
        </div>
      </Card>

      <Drawer
        open={Boolean(focusedId)}
        onClose={() => setParams({})}
        title={detail ? `Fixture：${detail.name}` : 'Fixture 版本'}
        subtitle={detail ? `修订 r${detail.revision}` : undefined}
        footer={
          detail ? (
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setReviewTarget(detail)}
            >
              审核该版本
            </button>
          ) : undefined
        }
      >
        {detailQuery.error ? (
          <ErrorState error={detailQuery.error} onRetry={() => void detailQuery.refetch()} />
        ) : detailQuery.isPending ? (
          <SkeletonRows rows={6} />
        ) : detail ? (
          <div className="stack">
            <DefList
              items={[
                ['版本 ID', <IdChip key="a" value={detail.id} />],
                ['名称', detail.name],
                ['修订号', `r${detail.revision}`],
                ['审核状态', <StatusBadge key="s" status={detail.review_status} />],
                ['摘要 digest', <code key="d" className="mono micro">{detail.digest}</code>],
                ['审核人', detail.reviewed_by],
                ['审核时间', <Timestamp key="t" value={detail.reviewed_at} />],
                ['创建时间', <Timestamp key="c" value={detail.created_at} />],
              ]}
            />
            {detail.values ? (
              <JsonBlock value={detail.values} label="values" />
            ) : (
              <p className="small muted">列表接口不返回 values，详情接口返回具体内容。</p>
            )}
          </div>
        ) : (
          <EmptyState title="未找到该版本" />
        )}
      </Drawer>

      <Modal
        open={newOpen}
        onClose={() => setNewOpen(false)}
        title="新建公共 Fixture 版本"
        subtitle="同项目同名会创建新修订，旧版本保持可查。"
        width="min(640px, 100%)"
      >
        <NewFixtureForm
          pending={create.isPending}
          onCancel={() => setNewOpen(false)}
          onSubmit={(body) => create.mutate(body)}
        />
      </Modal>

      {reviewTarget ? (
        <ReviewFixtureModal
          fixture={reviewTarget}
          onClose={() => setReviewTarget(null)}
          pending={review.isPending}
          onSubmit={(decision, note) =>
            review.mutate({
              versionId: reviewTarget.id,
              decision,
              digest: reviewTarget.digest,
              note,
            })
          }
        />
      ) : null}
    </>
  )
}

function NewFixtureForm({
  pending,
  onCancel,
  onSubmit,
}: {
  pending: boolean
  onCancel: () => void
  onSubmit: (body: { name: string; values: Record<string, unknown> }) => void
}) {
  const [name, setName] = useState('')
  const [values, setValues] = useState('{\n  "count": 1\n}')

  const ok = name.trim().length > 0 && isValidJson(values, false)

  return (
    <>
      <TextField
        label="Fixture 名称"
        required
        value={name}
        onChange={setName}
        placeholder="例如 order-sample"
        hint="项目内稳定名称。同名提交会生成新修订。"
      />
      <JsonField
        label="values"
        required
        value={values}
        onChange={setValues}
        rows={10}
        hint="只放非敏感结构化数据。凭据请用环境的 secret_refs（env: 引用）。"
      />
      <div className="row" style={{ justifyContent: 'flex-end', marginTop: 'var(--gap-form-group)' }}>
        <button type="button" className="btn btn--sm" onClick={onCancel}>
          取消
        </button>
        <button
          type="button"
          className="btn btn--sm btn--primary"
          disabled={!ok || pending}
          onClick={() =>
            onSubmit({
              name: name.trim(),
              values: parseJsonOr<Record<string, unknown>>(values, {}),
            })
          }
        >
          {pending ? '提交中…' : '创建版本'}
        </button>
      </div>
    </>
  )
}

function ReviewFixtureModal({
  fixture,
  onClose,
  pending,
  onSubmit,
}: {
  fixture: SharedFixture
  onClose: () => void
  pending: boolean
  onSubmit: (decision: 'APPROVE' | 'REJECT', note: string | null) => void
}) {
  const [note, setNote] = useState('')

  return (
    <Modal
      open
      onClose={onClose}
      title="审核 Fixture 版本"
      subtitle="提交的 digest 必须是该版本当前摘要。"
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
            disabled={pending}
            onClick={() => onSubmit('APPROVE', note.trim() || null)}
          >
            {pending ? '提交中…' : '批准'}
          </button>
        </>
      }
    >
      <DefList
        items={[
          ['名称', fixture.name],
          ['修订号', `r${fixture.revision}`],
          ['当前审核状态', <StatusBadge key="s" status={fixture.review_status} />],
          ['提交的 digest', <code key="d" className="mono micro">{fixture.digest}</code>],
        ]}
      />
      <div style={{ marginTop: 'var(--gap-form-group)' }}>
        <TextAreaField label="审核备注" value={note} onChange={setNote} rows={3} />
      </div>
    </Modal>
  )
}
