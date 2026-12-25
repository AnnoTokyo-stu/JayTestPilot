/*
 * 文档中心。
 * POST /documents、GET /documents/{id}、GET /documents/{id}/original
 * 后端无文档列表接口，本页按 ID 查询，并把本次会话内导入或查看过的 ID 作为书签。
 * 文档上限 512 KiB；PDF 上限 40 页。Markdown/TXT 传文本，文本型 PDF/DOCX 传 Base64。
 */

import { useEffect, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { Download, FileUp, RefreshCw } from 'lucide-react'
import { DocumentReview } from './DocumentReview'
import { documents as docApi } from '../api/services'
import { errorText } from '../api/client'
import { findModule } from '../app/modules'
import { useRecentIds } from '../app/recent'
import { Drawer } from '../components/Overlay'
import { SelectField, TextAreaField, TextField } from '../components/Form'
import { LookupPanel } from '../components/LookupPanel'
import {
  Card,
  DefList,
  IdChip,
  JsonBlock,
  PageHeader,
} from '../components/Primitives'
import { EmptyState, ErrorState, GapNotice, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/Toast'
import { RequireProject } from './Shared'

const MODULE = findModule('design.documents')!

const MAX_BYTES = 512 * 1024

const SAMPLE = `需求：购物车需要支持查找商品并加入购物车
规则：加购后购物车条目数量与所选数量一致
测试点：正向加购、错误密码登录被拒绝
场景：[CART] 查找商品并加购
步骤：登录 → 搜索 apple → 加入购物车
预期：购物车含 Apple Juice (1000ml)，数量 1
数据：{"query":"apple","product":"Apple Juice (1000ml)","quantity":1}
`

export function DocumentsPage() {
  return (
    <>
      <PageHeader module={MODULE} />
      <RequireProject>{({ projectId }) => <Body projectId={projectId} />}</RequireProject>
    </>
  )
}

function Body({ projectId }: { projectId: string }) {
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const [importOpen, setImportOpen] = useState(false)
  const recent = useRecentIds('documents', projectId)

  const documentId = params.get('document')

  const docQuery = useQuery({
    queryKey: ['document', documentId, projectId],
    queryFn: () => docApi.get(documentId!, projectId),
    enabled: Boolean(documentId),
  })

  useEffect(() => {
    if (docQuery.data) recent.remember(docQuery.data.id)
  }, [docQuery.data, recent])

  const importMutation = useMutation({
    mutationFn: (body: { source: string; format: string; content: string }) =>
      docApi.import({ ...body, project_id: projectId }),
    onSuccess: ({ status, data }) => {
      toast.success(
        status === 201
          ? `文档已导入：${data.source} r${data.revision}`
          : `文档已复用现有版本：${data.source} r${data.revision}`,
      )
      setImportOpen(false)
      setParams({ document: data.id })
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const doc = docQuery.data
  const requirements = doc?.requirements ?? []

  return (
    <>
      <GapNotice items={MODULE.restGaps ?? []} />

      <LookupPanel
        kind="documents"
        projectId={projectId}
        label="PRD 文档"
        placeholder="doc_…"
        hint="同一来源下新内容会创建新版本。原文位置按行号、页码或段号定位。"
        activeId={documentId}
        onPick={(id) => setParams({ document: id })}
      >
        <button
          type="button"
          className="btn btn--sm btn--primary"
          onClick={() => setImportOpen(true)}
        >
          <FileUp size={13} aria-hidden /> 导入文档
        </button>
      </LookupPanel>

      {documentId ? (
        <Card
          title="文档详情"
          hint="解析结果与原文位置由后端保留，可下载原件核对。"
          actions={
            <>
              <button type="button" className="btn btn--sm" onClick={() => void docQuery.refetch()}>
                <RefreshCw size={13} aria-hidden /> 刷新
              </button>
              {doc ? (
                <a
                  className="btn btn--sm"
                  href={docApi.originalPath(doc.id, projectId)}
                  target="_blank"
                  rel="noreferrer"
                >
                  <Download size={13} aria-hidden /> 下载原件
                </a>
              ) : null}
            </>
          }
        >
          {docQuery.error ? (
            <ErrorState error={docQuery.error} onRetry={() => void docQuery.refetch()} />
          ) : docQuery.isPending ? (
            <SkeletonRows rows={6} />
          ) : doc ? (
            <div className="stack">
              <DefList
                items={[
                  ['文档 ID', <IdChip key="a" value={doc.id} />],
                  ['来源名称', doc.source],
                  ['格式', <span key="f" className="chip">{doc.format}</span>],
                  ['修订号', `r${doc.revision}`],
                  [
                    '内容 SHA-256',
                    <code key="d" className="mono micro">
                      {doc.sha256}
                    </code>,
                  ],
                  ['解析出的段落数', doc.segments?.length ?? 0],
                  ['解析出的需求数', requirements.length],
                ]}
              />

              <DocumentReview key={doc.id} doc={doc} />
              {requirements.length > 0 ? (
                <div className="table-wrap">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>需求 ID</th>
                        <th>原文位置</th>
                        <th>审核状态</th>
                        <th style={{ textAlign: 'right' }}>规则 / 测试点</th>
                        <th style={{ textAlign: 'right' }}>待确认</th>
                        <th>内容</th>
                      </tr>
                    </thead>
                    <tbody>
                      {requirements.map((r) => (
                        <tr key={r.id}>
                          <td>
                            <IdChip value={r.id} />
                          </td>
                          <td>
                            {r.source_location ? (
                              <code className="chip">{r.source_location}</code>
                            ) : (
                              <span className="muted micro">—</span>
                            )}
                          </td>
                          <td>
                            <StatusBadge status={r.review_status} />
                          </td>
                          <td style={{ textAlign: 'right' }} className="tabular small">
                            {r.rules?.length ?? 0} / {r.test_points?.length ?? 0}
                          </td>
                          <td style={{ textAlign: 'right' }} className="tabular small">
                            {(r.unresolved?.length ?? 0) > 0 ? (
                              <span className="badge badge--warning">{r.unresolved?.length}</span>
                            ) : (
                              <span className="muted">0</span>
                            )}
                          </td>
                          <td className="small">{r.text}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="small muted">
                  该文档详情未返回需求列表。需求与覆盖统计可在
                  <a href="/design/requirements"> 需求与用例 </a>
                  页按项目查询。
                </p>
              )}

              <details>
                <summary className="small muted" style={{ cursor: 'pointer' }}>
                  查看后端原始响应
                </summary>
                <div style={{ marginTop: 'var(--sp-3)' }}>
                  <JsonBlock value={doc} />
                </div>
              </details>
            </div>
          ) : (
            <EmptyState title="未找到文档" />
          )}
        </Card>
      ) : (
        <Card>
          <EmptyState
            title="先导入或查询文档"
            message="导入 PRD 后，后端会解析需求、规则与测试点并保留原文位置，用例从这里生成。"
            action={
              <button
                type="button"
                className="btn btn--sm btn--primary"
                onClick={() => setImportOpen(true)}
              >
                导入文档
              </button>
            }
          />
        </Card>
      )}

      <ImportDrawer
        open={importOpen}
        onClose={() => setImportOpen(false)}
        pending={importMutation.isPending}
        onSubmit={(body) => importMutation.mutate(body)}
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
  onSubmit: (body: { source: string; format: string; content: string }) => void
}) {
  const [source, setSource] = useState('')
  const [format, setFormat] = useState('md')
  const [content, setContent] = useState('')

  const isBinary = format === 'pdf' || format === 'docx' || format === 'png'
  const byteSize = isBinary
    ? Math.floor(content.length * 3 / 4) - (content.endsWith('==') ? 2 : content.endsWith('=') ? 1 : 0)
    : new TextEncoder().encode(content).length
  const tooLarge = byteSize > MAX_BYTES
  const ok = source.trim().length > 0 && content.trim().length > 0 && !tooLarge

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="导入 PRD 文档"
      subtitle="Markdown / TXT 传文本；文本型 PDF、DOCX 和 PNG 传 Base64。上限 512 KiB，PDF 上限 40 页。"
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
        placeholder="例如 shopping.md"
        hint="项目内稳定的来源名称。同名新内容会创建新版本。"
      />
      <SelectField
        label="格式 format"
        required
        value={format}
        onChange={(v) => {
          setFormat(v)
          setContent('')
        }}
        options={[
          { value: 'md', label: 'Markdown（文本）' },
          { value: 'txt', label: 'TXT（文本）' },
          { value: 'pdf', label: 'PDF（Base64，仅文本型）' },
          { value: 'docx', label: 'DOCX（Base64）' },
          { value: 'png', label: 'PNG 扫描页（本地识别）' },
        ]}
      />
      <div className="field">
        <label className="field__label" htmlFor="doc-file">
          从本地文件读取
        </label>
        <input
          id="doc-file"
          className="input"
          type="file"
          accept=".md,.markdown,.txt,.pdf,.docx,.png"
          onChange={async (e) => {
            const file = e.target.files?.[0]
            if (!file) return
            if (!source.trim()) setSource(file.name)
            if (/\.pdf$/i.test(file.name) || /\.(docx|png)$/i.test(file.name)) {
              const buf = await file.arrayBuffer()
              const bytes = new Uint8Array(buf)
              let binary = ''
              for (let i = 0; i < bytes.length; i += 1) binary += String.fromCharCode(bytes[i])
              setContent(btoa(binary))
              setFormat(/\.pdf$/i.test(file.name) ? 'pdf' : /\.png$/i.test(file.name) ? 'png' : 'docx')
            } else {
              setContent(await file.text())
              setFormat(/\.txt$/i.test(file.name) ? 'txt' : 'md')
            }
          }}
        />
        <span className="field__hint">
          文件只在浏览器内读取；PDF、DOCX 和 PNG 会自动转为 Base64 填入下方。
        </span>
      </div>
      <TextAreaField
        label={isBinary ? '内容 content（Base64）' : '内容 content'}
        required
        value={content}
        onChange={setContent}
        rows={14}
        error={tooLarge ? `内容为 ${byteSize} B，超过 512 KiB 上限` : null}
        hint={
          isBinary ? (
            `当前 ${byteSize} B / 上限 ${MAX_BYTES} B`
          ) : (
            <>
              合成样本使用 <code>需求：</code>、<code>规则：</code>、<code>测试点：</code>、
              <code>场景：[CART] 场景名</code>、<code>步骤：</code>、<code>预期：</code>、
              <code>数据：</code>。当前 {byteSize} B / 上限 {MAX_BYTES} B。
            </>
          )
        }
      />
      {!isBinary ? (
        <button
          type="button"
          className="btn btn--sm"
          onClick={() => setContent(SAMPLE)}
          style={{ alignSelf: 'flex-start' }}
        >
          填入合成样本格式
        </button>
      ) : null}
    </Drawer>
  )
}
