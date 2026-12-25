/*
 * 测试套件。
 * GET/POST /test-suites、GET /test-suites/{id}
 * 每项包含 kind（API / WEB / POSTMAN）、version_id（API 业务流版本或已审 Web 用例版本）、
 * environment_id，可选 timeout_seconds。同名创建会增加修订号。
 */

import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { Plus, RefreshCw, Trash2 } from 'lucide-react'
import { suites as suiteApi } from '../api/services'
import type { SuiteItem, SuiteItemKind, TestSuite } from '../api/types'
import { errorText } from '../api/client'
import { findModule } from '../app/modules'
import { useUi } from '../app/store'
import { useEnvironmentsQuery } from '../shell/ContextPickers'
import { DataTable, type Column } from '../components/DataTable'
import { Drawer } from '../components/Overlay'
import { SelectField, TextField } from '../components/Form'
import { Card, DefList, IdChip, PageHeader, Timestamp } from '../components/Primitives'
import { EmptyState, ErrorState, SkeletonRows } from '../components/States'
import { useToast } from '../components/Toast'
import { RequireProject } from './Shared'

const MODULE = findModule('manage.suites')!

export function SuitesPage() {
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
  const [createOpen, setCreateOpen] = useState(false)

  const listQuery = useQuery({
    queryKey: ['suites', projectId, page],
    queryFn: () => suiteApi.list(projectId, page, 25),
  })

  const focusedId = params.get('suite')
  const detailQuery = useQuery({
    queryKey: ['suite', focusedId, projectId],
    queryFn: () => suiteApi.get(focusedId!, projectId),
    enabled: Boolean(focusedId),
  })

  const create = useMutation({
    mutationFn: (body: { name: string; items: SuiteItem[] }) =>
      suiteApi.create({ ...body, project_id: projectId }),
    onSuccess: (s) => {
      toast.success(`套件已创建：${s.name} r${s.revision}`)
      void qc.invalidateQueries({ queryKey: ['suites'] })
      setCreateOpen(false)
      setParams({ suite: s.id })
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const columns: Column<TestSuite>[] = [
    {
      key: 'name',
      header: '名称',
      sortable: true,
      text: (s) => s.name,
      render: (s) => <strong className="small">{s.name}</strong>,
    },
    {
      key: 'revision',
      header: '修订',
      sortable: true,
      text: (s) => String(s.revision).padStart(5, '0'),
      render: (s) => <span className="chip">r{s.revision}</span>,
    },
    {
      key: 'items',
      header: '项数',
      align: 'right',
      sortable: true,
      text: (s) => String(s.items.length).padStart(4, '0'),
      render: (s) => <span className="tabular small">{s.items.length}</span>,
    },
    {
      key: 'kinds',
      header: '组成',
      render: (s) => {
        const api = s.items.filter((i) => i.kind === 'API').length
        const collections = s.items.filter((i) => i.kind === 'POSTMAN').length
        const web = s.items.filter((i) => i.kind === 'WEB').length
        return (
          <span className="row" style={{ gap: 'var(--sp-1)' }}>
            {api > 0 ? <span className="chip">API × {api}</span> : null}
            {collections > 0 ? <span className="chip">Postman × {collections}</span> : null}
            {web > 0 ? <span className="chip">WEB × {web}</span> : null}
          </span>
        )
      },
    },
    {
      key: 'id',
      header: '套件版本 ID',
      text: (s) => s.id,
      render: (s) => <IdChip value={s.id} />,
    },
    {
      key: 'created',
      header: '创建时间',
      sortable: true,
      text: (s) => s.created_at,
      render: (s) => <Timestamp value={s.created_at} />,
    },
  ]

  const detail = detailQuery.data

  return (
    <>
      <Card
        title="测试套件版本"
        hint="套件冻结有序项与各项的运行环境。计划引用套件版本 ID。"
        actions={
          <>
            <button type="button" className="btn btn--sm" onClick={() => void listQuery.refetch()}>
              <RefreshCw size={13} aria-hidden /> 刷新
            </button>
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setCreateOpen(true)}
            >
              <Plus size={13} aria-hidden /> 新建套件
            </button>
          </>
        }
        padded={false}
      >
        <DataTable
          rows={listQuery.data?.items ?? []}
          columns={columns}
          rowKey={(s) => s.id}
          loading={listQuery.isPending}
          error={listQuery.error}
          onRetry={() => void listQuery.refetch()}
          searchPlaceholder="按名称或 ID 过滤"
          selectedKey={focusedId}
          onRowClick={(s) => setParams({ suite: s.id })}
          emptyMessage="该项目还没有测试套件。套件把 API 业务流、已审 Web 用例与冻结集合按顺序组织起来。"
          emptyAction={
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setCreateOpen(true)}
            >
              新建套件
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

      <Drawer
        open={Boolean(focusedId)}
        onClose={() => setParams({})}
        title={detail ? `套件：${detail.name}` : '套件详情'}
        subtitle={detail ? `修订 r${detail.revision} · ${detail.items.length} 项` : undefined}
      >
        {detailQuery.error ? (
          <ErrorState error={detailQuery.error} onRetry={() => void detailQuery.refetch()} />
        ) : detailQuery.isPending ? (
          <SkeletonRows rows={5} />
        ) : detail ? (
          <div className="stack">
            <DefList
              items={[
                ['套件版本 ID', <IdChip key="a" value={detail.id} />],
                ['名称', detail.name],
                ['修订号', `r${detail.revision}`],
                ['项数', detail.items.length],
                ['创建时间', <Timestamp key="c" value={detail.created_at} />],
              ]}
            />
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th style={{ width: 44 }}>#</th>
                    <th>类型</th>
                    <th>版本 ID</th>
                    <th>环境</th>
                    <th style={{ textAlign: 'right' }}>超时</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.items.map((it, i) => (
                    <tr key={`${it.version_id}-${i}`}>
                      <td className="tabular muted">{i + 1}</td>
                      <td>
                        <span className="chip">{it.kind}</span>
                      </td>
                      <td>
                        <IdChip
                          value={it.version_id}
                          href={
                            it.kind === 'API'
                              ? `/api/flows?flow=${it.version_id}`
                              : it.kind === 'POSTMAN' ? '/api/collections' : `/design/cases?case=${it.version_id}`
                          }
                        />
                      </td>
                      <td>
                        <code className="chip truncate" style={{ maxWidth: 160 }}>
                          {it.environment_id}
                        </code>
                      </td>
                      <td style={{ textAlign: 'right' }} className="tabular small">
                        {it.timeout_seconds ?? '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : (
          <EmptyState title="未找到套件" />
        )}
      </Drawer>

      <CreateSuiteDrawer
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        pending={create.isPending}
        onSubmit={(body) => create.mutate(body)}
      />
    </>
  )
}

function CreateSuiteDrawer({
  open,
  onClose,
  pending,
  onSubmit,
}: {
  open: boolean
  onClose: () => void
  pending: boolean
  onSubmit: (body: { name: string; items: SuiteItem[] }) => void
}) {
  const { projectId, environmentId } = useUi()
  const envQuery = useEnvironmentsQuery(projectId)
  const [name, setName] = useState('')
  const [items, setItems] = useState<SuiteItem[]>([])

  const envOptions = (envQuery.data?.items ?? []).map((e) => ({
    value: e.id,
    label: `${e.name} · ${e.base_url}`,
  }))

  function addItem() {
    setItems((prev) => [
      ...prev,
      { kind: 'API', version_id: '', environment_id: environmentId ?? '' },
    ])
  }

  function patchItem(index: number, patch: Partial<SuiteItem>) {
    setItems((prev) => prev.map((it, i) => (i === index ? { ...it, ...patch } : it)))
  }

  const ok =
    name.trim().length > 0 &&
    items.length > 0 &&
    items.every((it) => it.version_id.trim().length > 0 && it.environment_id.length > 0)

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="新建测试套件"
      subtitle="按执行顺序添加项。同名创建会增加修订号。"
      width="min(720px, 100vw)"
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
                name: name.trim(),
                items: items.map((it) => ({
                  kind: it.kind,
                  version_id: it.version_id.trim(),
                  environment_id: it.environment_id,
                  ...(it.timeout_seconds ? { timeout_seconds: it.timeout_seconds } : {}),
                })),
              })
            }
          >
            {pending ? '提交中…' : '创建套件'}
          </button>
        </>
      }
    >
      <TextField
        label="套件名称"
        required
        value={name}
        onChange={setName}
        placeholder="例如 orders"
      />

      <div className="stack" style={{ marginTop: 'var(--gap-form-group)' }}>
        <div className="row row--between">
          <strong className="small">有序项（{items.length}）</strong>
          <button type="button" className="btn btn--sm" onClick={addItem}>
            <Plus size={13} aria-hidden /> 添加项
          </button>
        </div>

        {items.length === 0 ? (
          <EmptyState
            title="还没有项"
            message="API 项填业务流版本 ID（flow_…），WEB 项填已审核用例版本 ID（casev_…），Postman 项填已批准计划复用的集合 ID（compat_…）。"
            action={
              <button type="button" className="btn btn--sm btn--primary" onClick={addItem}>
                添加第一项
              </button>
            }
          />
        ) : (
          items.map((it, i) => (
            <div className="card" key={i}>
              <div className="card__body">
                <div className="row row--between" style={{ marginBottom: 'var(--sp-3)' }}>
                  <strong className="small">第 {i + 1} 项</strong>
                  <button
                    type="button"
                    className="btn btn--sm btn--ghost"
                    onClick={() => setItems((prev) => prev.filter((_, j) => j !== i))}
                    aria-label={`删除第 ${i + 1} 项`}
                  >
                    <Trash2 size={13} aria-hidden /> 删除
                  </button>
                </div>
                <SelectField
                  label="类型"
                  required
                  value={it.kind}
                  onChange={(v) => patchItem(i, { kind: v as SuiteItemKind })}
                  options={[
                    { value: 'API', label: 'API（业务流版本）' },
                    { value: 'WEB', label: 'WEB（已审核用例版本）' },
                    { value: 'POSTMAN', label: 'Postman（冻结集合）' },
                  ]}
                />
                <TextField
                  label="版本 ID"
                  required
                  mono
                  value={it.version_id}
                  onChange={(v) => patchItem(i, { version_id: v })}
                  placeholder={it.kind === 'API' ? 'flow_…' : it.kind === 'POSTMAN' ? 'compat_…' : 'casev_…'}
                />
                <SelectField
                  label="运行环境"
                  required
                  value={it.environment_id}
                  onChange={(v) => patchItem(i, { environment_id: v })}
                  options={envOptions}
                  placeholder="选择环境"
                />
                <TextField
                  label="超时秒数"
                  value={it.timeout_seconds ? String(it.timeout_seconds) : ''}
                  onChange={(v) => {
                    const n = Number(v)
                    patchItem(i, {
                      timeout_seconds: v.trim() && Number.isInteger(n) && n > 0 ? n : null,
                    })
                  }}
                  placeholder="留空使用默认值"
                  hint="可选。"
                />
              </div>
            </div>
          ))
        )}
      </div>
    </Drawer>
  )
}
