/*
 * API 规格与接口资产。
 * GET/POST /api-specs、GET /api-specs/{id}、GET /api-endpoints
 * 导入新建返回 201，等价文档复用已有规格返回 200。
 */

import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { Download, RefreshCw, Upload } from 'lucide-react'
import { apiEndpoints, apiSpecs } from '../api/services'
import type { ApiEndpoint, ApiSpec } from '../api/types'
import { errorText } from '../api/client'
import { findModule } from '../app/modules'
import { DataTable, type Column } from '../components/DataTable'
import { Drawer } from '../components/Overlay'
import { SelectField, TextAreaField, TextField } from '../components/Form'
import {
  Card,
  DefList,
  IdChip,
  JsonBlock,
  PageHeader,
  Timestamp,
} from '../components/Primitives'
import { EmptyState, ErrorState, SkeletonRows } from '../components/States'
import { useToast } from '../components/Toast'
import { RequireProject } from './Shared'

const MODULE = findModule('api.specs')!

export function ApiSpecsPage() {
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
  const [importOpen, setImportOpen] = useState(false)
  const [page, setPage] = useState(1)

  const specsQuery = useQuery({
    queryKey: ['api-specs', projectId, page],
    queryFn: () => apiSpecs.list(projectId, page, 25),
  })

  const selectedSpecId = params.get('spec')

  const detailQuery = useQuery({
    queryKey: ['api-spec', selectedSpecId, projectId],
    queryFn: () => apiSpecs.get(selectedSpecId!, projectId),
    enabled: Boolean(selectedSpecId),
  })

  const endpointsQuery = useQuery({
    queryKey: ['api-endpoints', projectId, selectedSpecId],
    queryFn: () => apiEndpoints.list(projectId, selectedSpecId!),
    enabled: Boolean(selectedSpecId),
  })

  const importMutation = useMutation({
    mutationFn: (body: Parameters<typeof apiSpecs.import>[0]) => apiSpecs.import(body),
    onSuccess: ({ status, data }) => {
      toast.success(
        status === 201
          ? `规格已导入：${data.title}（修订 ${data.revision}）`
          : `等价文档已复用现有规格：${data.title}（修订 ${data.revision}）`,
      )
      void qc.invalidateQueries({ queryKey: ['api-specs'] })
      setImportOpen(false)
      setParams({ spec: data.id })
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const specColumns: Column<ApiSpec>[] = [
    {
      key: 'source',
      header: '来源名称',
      sortable: true,
      text: (s) => s.source,
      render: (s) => <strong className="small">{s.source}</strong>,
    },
    {
      key: 'title',
      header: '文档标题',
      sortable: true,
      text: (s) => s.title,
      render: (s) => <span className="small">{s.title}</span>,
    },
    {
      key: 'version',
      header: 'OpenAPI',
      text: (s) => s.openapi_version,
      render: (s) => <span className="chip">{s.openapi_version}</span>,
    },
    {
      key: 'docver',
      header: '文档版本',
      optional: true,
      text: (s) => s.document_version,
      render: (s) => <span className="small mono">{s.document_version}</span>,
    },
    {
      key: 'revision',
      header: '修订',
      sortable: true,
      text: (s) => String(s.revision).padStart(5, '0'),
      render: (s) => <span className="chip">r{s.revision}</span>,
    },
    {
      key: 'digest',
      header: '摘要',
      optional: true,
      text: (s) => s.digest,
      render: (s) => (
        <code className="chip truncate" style={{ maxWidth: 140 }} title={s.digest}>
          {s.digest.slice(0, 12)}…
        </code>
      ),
    },
    {
      key: 'id',
      header: '规格 ID',
      text: (s) => s.id,
      render: (s) => <IdChip value={s.id} />,
    },
    {
      key: 'created',
      header: '导入时间',
      sortable: true,
      text: (s) => s.created_at,
      render: (s) => <Timestamp value={s.created_at} />,
    },
  ]

  const endpointColumns: Column<ApiEndpoint>[] = [
    {
      key: 'method',
      header: '方法',
      sortable: true,
      text: (e) => e.method,
      render: (e) => <span className="chip">{e.method.toUpperCase()}</span>,
    },
    {
      key: 'path',
      header: '路径',
      sortable: true,
      text: (e) => e.path,
      render: (e) => <code className="small mono">{e.path}</code>,
    },
    {
      key: 'operation_id',
      header: '操作 ID',
      sortable: true,
      text: (e) => e.operation_id,
      render: (e) => <strong className="small">{e.operation_id}</strong>,
    },
    {
      key: 'summary',
      header: '说明',
      optional: true,
      text: (e) => e.summary ?? '',
      render: (e) => <span className="small muted">{e.summary || '—'}</span>,
    },
    {
      key: 'asset',
      header: '资产 ID',
      text: (e) => e.id,
      render: (e) => <IdChip value={e.id} />,
    },
  ]

  const selectedSpec = detailQuery.data

  return (
    <>
      <Card
        title="API 规格"
        hint="同一来源的等价文档会复用已有规格与操作 ID；内容变更增加修订号，旧版本及其依赖仍可查。"
        actions={
          <>
            <button
              type="button"
              className="btn btn--sm"
              onClick={() => void specsQuery.refetch()}
            >
              <RefreshCw size={13} aria-hidden /> 刷新
            </button>
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setImportOpen(true)}
            >
              <Upload size={13} aria-hidden /> 导入规格
            </button>
          </>
        }
        padded={false}
      >
        <DataTable
          rows={specsQuery.data?.items ?? []}
          columns={specColumns}
          rowKey={(s) => s.id}
          loading={specsQuery.isPending}
          error={specsQuery.error}
          onRetry={() => void specsQuery.refetch()}
          searchPlaceholder="按来源、标题或 ID 过滤"
          selectedKey={selectedSpecId}
          onRowClick={(s) => setParams({ spec: s.id })}
          emptyMessage="该项目还没有导入 API 规格。支持 Swagger 2.0、OpenAPI 3.0 与 3.1 的 JSON 或 YAML。"
          emptyAction={
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setImportOpen(true)}
            >
              导入规格
            </button>
          }
          pagination={
            specsQuery.data
              ? {
                  page: specsQuery.data.page,
                  pageSize: specsQuery.data.page_size,
                  total: specsQuery.data.total,
                  onPageChange: setPage,
                }
              : undefined
          }
        />
      </Card>

      <Card
        title="接口资产"
        hint={
          selectedSpecId
            ? '当前规格修订下的版本化操作。业务流的步骤引用这里的资产 ID。'
            : '在上方选择一个规格，查看其版本化操作资产。'
        }
        padded={false}
      >
        {!selectedSpecId ? (
          <div className="state">
            <span className="state__title">未选择规格</span>
            <span className="state__msg">
              <code>GET /api-endpoints</code> 需要 <code>api_spec_id</code>，请先在上方选择规格。
            </span>
          </div>
        ) : (
          <DataTable
            rows={endpointsQuery.data ?? []}
            columns={endpointColumns}
            rowKey={(e) => e.id}
            loading={endpointsQuery.isPending}
            error={endpointsQuery.error}
            onRetry={() => void endpointsQuery.refetch()}
            searchPlaceholder="按方法、路径或操作 ID 过滤"
            emptyMessage="该规格修订下没有解析出操作。"
            footNote={`规格 ${selectedSpecId}`}
          />
        )}
      </Card>

      <Drawer
        open={Boolean(selectedSpecId)}
        onClose={() => setParams({})}
        title={selectedSpec ? `规格：${selectedSpec.source}` : '规格详情'}
        subtitle={selectedSpec ? `${selectedSpec.title} · 修订 r${selectedSpec.revision}` : undefined}
        footer={
          selectedSpec ? (
            <a
              className="btn btn--sm"
              download={`${selectedSpec.source}-r${selectedSpec.revision}.json`}
              href={`data:application/json;charset=utf-8,${encodeURIComponent(
                JSON.stringify(selectedSpec.document, null, 2),
              )}`}
            >
              <Download size={13} aria-hidden /> 下载文档
            </a>
          ) : undefined
        }
      >
        {detailQuery.error ? (
          <ErrorState error={detailQuery.error} onRetry={() => void detailQuery.refetch()} />
        ) : detailQuery.isPending ? (
          <SkeletonRows rows={6} />
        ) : selectedSpec ? (
          <div className="stack">
            <DefList
              items={[
                ['规格 ID', <IdChip key="a" value={selectedSpec.id} />],
                ['来源名称', selectedSpec.source],
                ['文档标题', selectedSpec.title],
                ['OpenAPI 版本', selectedSpec.openapi_version],
                ['文档版本', selectedSpec.document_version],
                ['修订号', `r${selectedSpec.revision}`],
                ['内容摘要', <code key="d" className="mono micro">{selectedSpec.digest}</code>],
                ['导入时间', <Timestamp key="t" value={selectedSpec.created_at} />],
                ['解析出的操作数', endpointsQuery.data ? endpointsQuery.data.length : '查询中…'],
              ]}
            />
            <JsonBlock value={selectedSpec.document} label="文档内容（供 Schema 引用查阅）" />
          </div>
        ) : (
          <EmptyState title="未找到规格" />
        )}
      </Drawer>

      <ImportDrawer
        open={importOpen}
        onClose={() => setImportOpen(false)}
        pending={importMutation.isPending}
        onSubmit={(body) => importMutation.mutate({ ...body, project_id: projectId })}
      />
    </>
  )
}

function ImportDrawer({
  open,
  onClose,
  pending,
  onSubmit,
}: {
  open: boolean
  onClose: () => void
  pending: boolean
  onSubmit: (body: { source: string; format: 'json' | 'yaml'; content: string }) => void
}) {
  const [source, setSource] = useState('')
  const [format, setFormat] = useState<'json' | 'yaml'>('json')
  const [content, setContent] = useState('')

  const jsonError =
    format === 'json' && content.trim()
      ? (() => {
          try {
            JSON.parse(content)
            return null
          } catch (e) {
            return e instanceof Error ? `JSON 解析失败：${e.message}` : 'JSON 解析失败'
          }
        })()
      : null

  const ok = source.trim().length > 0 && content.trim().length > 0 && !jsonError

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="导入 API 规格"
      subtitle="解析限于同一文档内的 JSON Pointer 引用，不解析外部引用。"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={!ok || pending}
            onClick={() => onSubmit({ source: source.trim(), format, content })}
          >
            {pending ? '导入中…' : '导入'}
          </button>
        </>
      }
    >
      <TextField
        label="来源名称 source"
        required
        value={source}
        onChange={setSource}
        placeholder="例如 orders"
        hint="项目内稳定的规格名称。同名来源的新内容会增加修订号。"
      />
      <SelectField
        label="序列化格式"
        required
        value={format}
        onChange={(v) => setFormat(v as 'json' | 'yaml')}
        options={[
          { value: 'json', label: 'JSON' },
          { value: 'yaml', label: 'YAML' },
        ]}
      />
      <TextAreaField
        label="文档内容 content"
        required
        value={content}
        onChange={setContent}
        rows={16}
        error={jsonError}
        placeholder='{"openapi": "3.1.0", "info": {...}, "paths": {...}}'
        hint="粘贴完整的规格文档文本。"
      />
      <div className="field">
        <label className="field__label" htmlFor="spec-file">
          或从本地文件读取
        </label>
        <input
          id="spec-file"
          className="input"
          type="file"
          accept=".json,.yaml,.yml,application/json,text/yaml"
          onChange={async (e) => {
            const file = e.target.files?.[0]
            if (!file) return
            const text = await file.text()
            setContent(text)
            if (!source.trim()) setSource(file.name.replace(/\.(json|ya?ml)$/i, ''))
            setFormat(/\.ya?ml$/i.test(file.name) ? 'yaml' : 'json')
          }}
        />
        <span className="field__hint">文件只在浏览器内读取为文本，再按上述字段提交。</span>
      </div>
    </Drawer>
  )
}
