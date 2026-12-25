import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { errorText } from '../api/client'
import { knowledge } from '../api/services'
import type { KnowledgeKind, KnowledgeMaterialKind, KnowledgeSource, KnowledgeVisibility } from '../api/types'
import { findModule } from '../app/modules'
import { CheckboxField, SelectField, TextAreaField, TextField } from '../components/Form'
import { Drawer } from '../components/Overlay'
import { Card, PageHeader } from '../components/Primitives'
import { EmptyState, ErrorState, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/Toast'
import { RequireProject } from './Shared'

const MODULE = findModule('ai.knowledge')!
const TYPES = [
  { value: 'DOCUMENT', label: 'PRD、业务规则或测试规范' },
  { value: 'OPENAPI', label: 'OpenAPI' },
  { value: 'DB_SCHEMA', label: '数据库结构' },
  { value: 'SCREENSHOT', label: '页面截图' },
  { value: 'DEFECTS', label: '历史缺陷' },
]

function OriginalLink({ kind, assetId, projectId }: { kind: KnowledgeKind; assetId: string; projectId: string }) {
  if (kind !== 'DOCUMENT' && kind !== 'OPENAPI') {
    return <a href={knowledge.originalHref(projectId, assetId, kind === 'SCREENSHOT')} target="_blank" rel="noreferrer">查看原件</a>
  }
  const destination = kind === 'DOCUMENT' ? '/design/documents?document=' : '/api/specs?spec='
  return <Link to={destination + encodeURIComponent(assetId)}>查看原件</Link>
}

function Publication({ source }: { source: KnowledgeSource }) {
  const status = source.publication_status === 'DRAFT' ? 'KNOWLEDGE_DRAFT' : source.publication_status
  return <StatusBadge status={status} />
}

export function KnowledgeLibraryPage() {
  return (
    <>
      <PageHeader module={MODULE} />
      <RequireProject>
        {({ projectId }) => <Library key={projectId} projectId={projectId} />}
      </RequireProject>
    </>
  )
}

function Library({ projectId }: { projectId: string }) {
  const [params, setParams] = useSearchParams()
  const [page, setPage] = useState(1)
  const [input, setInput] = useState('')
  const [question, setQuestion] = useState('')
  const [indexOpen, setIndexOpen] = useState(false)
  const sourceId = params.get('source')
  const selectedChunk = params.get('quote')
  const key = ['knowledge', projectId]
  const search = useQuery({
    queryKey: [...key, 'search', question],
    queryFn: ({ signal }) => knowledge.search(projectId, question, signal),
    enabled: question.length >= 2,
  })
  const sources = useQuery({
    queryKey: [...key, 'sources', page],
    queryFn: () => knowledge.sources(projectId, page),
  })
  const detail = useQuery({
    queryKey: [...key, 'source', sourceId],
    queryFn: () => knowledge.detail(projectId, sourceId!),
    enabled: Boolean(sourceId),
  })
  const showSource = (id: string, quote?: string) =>
    setParams(quote ? { source: id, quote } : { source: id })

  return (
    <>
      <Card title="检索已发布资料">
        <form className="stack" onSubmit={(event) => {
          event.preventDefault()
          const value = input.trim()
          if (value === question) void search.refetch()
          else setQuestion(value)
        }}>
          <TextField label="业务问题或关键词" value={input} onChange={setInput}
            placeholder="例如，订单取消后还能支付吗？" />
          <div>
            <button className="btn btn--primary" disabled={input.trim().length < 2
              || input.trim().length > 300 || search.isFetching}>
              {search.isFetching ? '检索中' : '检索'}
            </button>
          </div>
        </form>
        {search.error && <ErrorState error={search.error} onRetry={() => void search.refetch()} />}
        {search.data?.status === 'NO_EVIDENCE' && <EmptyState title="未找到依据" />}
        {search.data?.status === 'FOUND' && (
          <ul className="knowledge-results" aria-label="检索结果">
            {search.data.items.map((hit) => (
              <li key={hit.id} className="stack stack--tight">
                <strong>{hit.source} · r{hit.revision}</strong>
                <span className="muted small knowledge-content">{hit.location}</span>
                <p className="knowledge-content">{hit.excerpt}</p>
                <div className="knowledge-actions">
                  <button type="button" className="btn btn--sm"
                    onClick={() => showSource(hit.knowledge_id, hit.id)}>查看引用</button>
                  <OriginalLink kind={hit.kind} assetId={hit.asset_id} projectId={projectId} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card title="知识库资料" actions={
        <button type="button" className="btn btn--primary" onClick={() => setIndexOpen(true)}>添加资料</button>
      }>
        {sources.error ? <ErrorState error={sources.error} onRetry={() => void sources.refetch()} />
          : sources.isPending ? <SkeletonRows rows={4} />
          : !sources.data?.items.length ? <EmptyState title="还没有索引资料" />
          : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr><th>资料</th><th>版本</th><th>索引</th><th>发布</th><th>查询范围</th></tr>
                </thead>
                <tbody>
                  {sources.data.items.map((source) => (
                    <tr key={source.id}>
                      <td><button type="button" className="btn btn--sm"
                        onClick={() => showSource(source.id)}>{source.source}</button></td>
                      <td>r{source.revision}</td>
                      <td><StatusBadge status={source.index_status === 'READY' ? 'INDEX_READY' : source.index_status} /></td>
                      <td><Publication source={source} /></td>
                      <td>{source.visibility === 'PUBLIC' ? '本地和 Harness' : '仅本地'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        <Pager page={page} hasMore={Boolean(sources.data?.has_more)} onPage={setPage} />
      </Card>
      <Drawer open={indexOpen} title="添加已有资料" onClose={() => setIndexOpen(false)}>
        {indexOpen && <IndexForm projectId={projectId} onDone={(id) => {
          setIndexOpen(false)
          showSource(id)
        }} />}
      </Drawer>
      <Drawer open={Boolean(sourceId)} title="资料与引用" onClose={() => setParams({})}>
        {detail.error ? <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />
          : detail.isPending ? <SkeletonRows rows={5} />
          : detail.data ? (
            <SourceDetail key={detail.data.id} projectId={projectId} source={detail.data}
              selectedChunk={selectedChunk} />
          ) : null}
      </Drawer>
    </>
  )
}

function Pager({ page, hasMore, onPage }: { page: number; hasMore: boolean; onPage: (page: number) => void }) {
  if (page === 1 && !hasMore) return null
  return (
    <div className="knowledge-actions">
      <button type="button" className="btn btn--sm" disabled={page === 1} onClick={() => onPage(page - 1)}>上一页</button>
      <span className="muted small">第 {page} 页</span>
      <button type="button" className="btn btn--sm" disabled={!hasMore} onClick={() => onPage(page + 1)}>下一页</button>
    </div>
  )
}

function IndexForm({ projectId, onDone }: { projectId: string; onDone: (id: string) => void }) {
  const [kind, setKind] = useState<KnowledgeKind>('DOCUMENT')
  const [page, setPage] = useState(1)
  const [assetId, setAssetId] = useState('')
  const queryClient = useQueryClient()
  const existing = kind === 'DOCUMENT' || kind === 'OPENAPI'
  const assets = useQuery({
    queryKey: ['knowledge', projectId, 'assets', kind, page],
    queryFn: () => knowledge.assets(projectId, kind, page),
    enabled: existing,
  })
  const index = useMutation({
    mutationFn: () => knowledge.index(projectId, kind, assetId),
    onSuccess: (source) => {
      void queryClient.invalidateQueries({ queryKey: ['knowledge', projectId] })
      onDone(source.id)
    },
  })
  const choices = assets.data?.items.map((asset) => ({
    value: asset.id,
    label: asset.source + ' · r' + asset.revision + (asset.knowledge_id ? ' · 已添加' : ''),
  })) ?? []
  return (
    <form className="stack" onSubmit={(event) => { event.preventDefault(); if (existing && assetId) index.mutate() }}>
      <SelectField label="资料类型" value={kind} options={TYPES} disabled={index.isPending}
        onChange={(kind) => { setKind(kind as KnowledgeKind); setAssetId(''); setPage(1) }} />
      {!existing ? <MaterialFields key={kind} projectId={projectId} kind={kind} onDone={(id) => {
        void queryClient.invalidateQueries({ queryKey: ['knowledge', projectId] })
        onDone(id)
      }} /> : <>
      <SelectField label="来源版本" value={assetId} onChange={setAssetId}
        options={choices} placeholder="选择资料版本" disabled={assets.isFetching || index.isPending} />
      <Pager page={page} hasMore={Boolean(assets.data?.has_more)} onPage={(page) => {
        setPage(page)
        setAssetId('')
      }} />
      {assets.error && <ErrorState error={assets.error} onRetry={() => void assets.refetch()} />}
      {index.error && <ErrorState error={index.error} />}
      {!assets.isFetching && !assets.error && !choices.length && (
        <Link to={kind === 'DOCUMENT' ? '/design/documents' : '/api/specs'}>先导入资料</Link>
      )}
      <div><button className="btn btn--primary" disabled={!assetId || index.isPending}>
        {index.isPending ? '正在建立索引' : '建立索引'}
      </button></div>
      </>}
    </form>
  )
}

function MaterialFields({ projectId, kind, onDone }: {
  projectId: string; kind: KnowledgeMaterialKind; onDone: (id: string) => void
}) {
  const [name, setName] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [notes, setNotes] = useState('')
  const screenshot = kind === 'SCREENSHOT'
  const mutation = useMutation({
    mutationFn: async () => {
      if (!file || file.size > (screenshot ? 2_000_000 : 1_000_000)) throw new Error('资料大小超过上传上限')
      let payload: unknown
      if (screenshot) {
        const url = await new Promise<string>((resolve, reject) => {
          const reader = new FileReader()
          reader.onload = () => typeof reader.result === 'string' ? resolve(reader.result) : reject(new Error('无法读取截图'))
          reader.onerror = () => reject(new Error('无法读取截图'))
          reader.readAsDataURL(file)
        })
        payload = { image_base64: url.slice(url.indexOf(',') + 1), notes: notes.trim() ? JSON.parse(notes) : [] }
      } else {
        payload = JSON.parse((await file.text()).replace(/^\uFEFF/, ''))
      }
      return knowledge.import(projectId, kind, name.trim(), payload)
    },
    onSuccess: (source) => onDone(source.id),
  })
  return <div className="stack">
    <TextField label="资料名称" value={name} onChange={setName} hint="同名资料上传变更内容时生成新修订。" />
    <label className="field">上传{ screenshot ? ' PNG 截图' : ' JSON 文件' }
      <input type="file" accept={screenshot ? 'image/png' : '.json,application/json'}
        onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
    </label>
    {screenshot ? <TextAreaField label="区域说明 JSON（可选）" value={notes} onChange={setNotes}
      hint={'每项填写 text 与 region，region 为 [左, 上, 宽, 高] 像素。'} />
      : <p className="small muted">{kind === 'DB_SCHEMA' ? '文件需包含 tables，每张表提供 name 和 columns。'
        : '文件需包含 defects，每条填写 id、title、status、steps 和 conclusion。'}</p>}
    {mutation.error && <ErrorState error={mutation.error} />}
    <div><button type="button" className="btn btn--primary" disabled={!name.trim() || !file || mutation.isPending}
      onClick={() => mutation.mutate()}>{mutation.isPending ? '正在建立索引' : '上传并建立索引'}</button></div>
  </div>
}

function ScreenshotRegion({ assetId, projectId, location }: { assetId: string; projectId: string; location: string }) {
  const original = useQuery({ queryKey: ['knowledge-material', projectId, assetId],
    queryFn: () => knowledge.original(projectId, assetId) })
  const width = original.data?.payload.width
  const height = original.data?.payload.height
  const match = /^region:(\d+),(\d+),(\d+),(\d+)$/.exec(location)
  if (!width || !height || !match) return null
  const [left, top, w, h] = match.slice(1).map(Number)
  return <figure className="knowledge-region">
    <img src={knowledge.originalHref(projectId, assetId, true)} alt="引用对应的原始截图" />
    <span aria-hidden="true" style={{ left: left / width * 100 + '%', top: top / height * 100 + '%',
      width: w / width * 100 + '%', height: h / height * 100 + '%' }} />
  </figure>
}

function SourceDetail({ projectId, source, selectedChunk }: {
  projectId: string
  source: Awaited<ReturnType<typeof knowledge.detail>>
  selectedChunk: string | null
}) {
  const [visibility, setVisibility] = useState<KnowledgeVisibility>(source.visibility)
  const [confirmPublic, setConfirmPublic] = useState(false)
  const queryClient = useQueryClient()
  const toast = useToast()
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['knowledge', projectId] })
  const action = useMutation({
    mutationFn: (action: 'PUBLISH' | 'WITHDRAW' | 'RETRY') =>
      action === 'RETRY' ? knowledge.index(projectId, source.kind, source.asset_id)
        : knowledge.review(projectId, source.id, action, visibility, confirmPublic),
    onSuccess: (result) => {
      refresh()
      if (result.index_error) toast.error(result.index_error)
    },
    onError: (error) => toast.error(errorText(error)),
  })
  const editable = source.index_status === 'READY'
    && (source.publication_status === 'DRAFT' || source.publication_status === 'PUBLISHED')
  const quote = source.chunks.find((chunk) => chunk.id === selectedChunk)
  return (
    <div className="stack">
      <div className="stack stack--tight">
        <strong>{source.source} · r{source.revision}</strong>
        <div className="knowledge-actions">
          <Publication source={source} />
          <OriginalLink kind={source.kind} assetId={source.asset_id} projectId={projectId} />
        </div>
      </div>
      {source.index_error && (
        <div className="stack stack--tight">
          <p role="alert">{source.index_error}</p>
          <div><button type="button" className="btn" disabled={action.isPending}
            onClick={() => action.mutate('RETRY')}>重试索引</button></div>
        </div>
      )}
      {quote && <Card title={quote.location}><p className="knowledge-content">{quote.content}</p>
        {source.kind === 'SCREENSHOT' && <ScreenshotRegion assetId={source.asset_id}
          projectId={projectId} location={quote.location} />}
      </Card>}
      {source.chunks.length > 0 && <details open={!quote && editable}>
        <summary>核对索引摘录（{source.chunk_count} 段）</summary>
        <ol className="knowledge-results">
          {source.chunks.map((chunk) => <li key={chunk.id}>
            <strong className="knowledge-content">{chunk.location}</strong>
            <p className="knowledge-content">{chunk.content}</p>
          </li>)}
        </ol>
      </details>}
      {editable && (
        <form className="stack" onSubmit={(event) => { event.preventDefault(); action.mutate('PUBLISH') }}>
          <SelectField label="发布范围" value={visibility} onChange={(value) => {
            setVisibility(value as KnowledgeVisibility)
            setConfirmPublic(false)
          }} options={[
            { value: 'LOCAL', label: '仅本地查询' },
            { value: 'PUBLIC', label: '公开资料，可由 Harness 查询' },
          ]} />
          {visibility === 'PUBLIC' && <CheckboxField label="我已核对摘录，确认资料可公开"
            checked={confirmPublic} onChange={setConfirmPublic} />}
          <div className="knowledge-actions">
            <button className="btn btn--primary" disabled={action.isPending || (visibility === 'PUBLIC' && !confirmPublic)}>
              {source.publication_status === 'PUBLISHED' ? '更新发布范围' : '审核并发布'}
            </button>
            {source.publication_status === 'PUBLISHED' && <button type="button" className="btn"
              disabled={action.isPending} onClick={() => action.mutate('WITHDRAW')}>撤回发布</button>}
          </div>
        </form>
      )}
    </div>
  )
}
