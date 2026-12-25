import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useAccessSession } from '../api/access'
import { request } from '../api/client'
import { findModule } from '../app/modules'
import { SelectField, TextField } from '../components/Form'
import { Card, PageHeader } from '../components/Primitives'
import { ErrorState, LoadingState } from '../components/States'
import { RequireProject } from './Shared'

type Provider = 'openai' | 'deepseek'
type Draft = { provider: Provider; model: string; secret_ref: string }
type Configuration = Draft & { revision: number; credential_available: boolean }
type Probe = {
  status: keyof typeof PROBE_LABELS
  revision: number
}

const PROBE_LABELS = {
  AVAILABLE: '凭据有效，模型可用',
  SECRET_UNAVAILABLE: '服务端未配置此凭据引用',
  CREDENTIAL_REJECTED: '供应商拒绝了凭据',
  PROVIDER_UNAVAILABLE: '无法读取供应商模型列表',
  PROVIDER_TIMEOUT: '连接供应商超时',
  INVALID_PROVIDER_RESPONSE: '供应商返回的模型列表格式无效',
  MODEL_NOT_AVAILABLE: '供应商的模型列表不包含此模型',
}

const MODULE = findModule('ai.model-config')!

export function ModelConfigPage() {
  const session = useAccessSession()
  return <>
    <PageHeader module={MODULE} />
    {session.isPending ? <LoadingState /> : session.isError ? <ErrorState error={session.error} />
      : session.data.role !== 'admin' ? <p role="status">此页面需要管理员权限。</p>
      : <RequireProject>{({ projectId }) => <ProjectConfig key={projectId} projectId={projectId} />}</RequireProject>}
  </>
}

function ProjectConfig({ projectId }: { projectId: string }) {
  const key = ['model-config', projectId]
  const path = '/model-config/' + encodeURIComponent(projectId)
  const query = useQuery({
    queryKey: key,
    queryFn: () => request<{ configuration: Configuration | null }>(path),
  })
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />
  if (!query.data) return <LoadingState />
  const saved = query.data.configuration
  return <ConfigForm key={saved?.revision ?? 'empty'} path={path} projectId={projectId} saved={saved} />
}

function ConfigForm({ path, projectId, saved }: { path: string; projectId: string; saved: Configuration | null }) {
  const [draft, setDraft] = useState<Draft>(() => saved
    ? { provider: saved.provider, model: saved.model, secret_ref: saved.secret_ref }
    : { provider: 'deepseek', model: '', secret_ref: '' })
  const cache = useQueryClient()
  const save = useMutation({
    mutationFn: () => request<Configuration>(path, { method: 'PUT', body: draft }),
    onSuccess: (configuration) => cache.setQueryData(['model-config', projectId], { configuration }),
  })
  const probe = useMutation({
    mutationFn: () => request<Probe>(path + '/probe', { method: 'POST' }),
  })
  const changed = !saved || draft.provider !== saved.provider || draft.model !== saved.model ||
    draft.secret_ref !== saved.secret_ref
  const result = changed ? undefined : probe.data
  return (
    <Card title="项目模型" hint="连接验证只读取供应商模型列表。API 密钥由部署环境管理。">
      <form className="stack" onSubmit={(event) => { event.preventDefault(); save.mutate() }}>
        <SelectField label="供应商" value={draft.provider}
          onChange={(value) => setDraft({ ...draft, provider: value as Provider })}
          options={[{ value: 'deepseek', label: 'DeepSeek' }, { value: 'openai', label: 'OpenAI' }]} />
        <TextField label="模型 ID" required value={draft.model}
          onChange={(model) => setDraft({ ...draft, model })} />
        <TextField label="密钥引用" required mono value={draft.secret_ref}
          placeholder="env:JTP_MODEL_TEAM"
          onChange={(secret_ref) => setDraft({ ...draft, secret_ref })} />
        {saved && <p className="small" role="status">
          已保存 · 版本 {saved.revision}
          {!result && (saved.credential_available ? ' · 服务端凭据已配置' : ' · 服务端缺少该凭据')}
        </p>}
        <div className="row" style={{ flexWrap: 'wrap' }}>
          <button type="submit" className="btn btn--primary" disabled={!changed || save.isPending || probe.isPending}>
            保存配置
          </button>
          <button type="button" className="btn" disabled={changed || save.isPending || probe.isPending}
            onClick={() => probe.mutate()}>{probe.isPending ? '正在验证…' : '验证连接'}</button>
        </div>
        {save.error && <ErrorState error={save.error} />}
        {probe.error && <ErrorState error={probe.error} />}
        {result && <p role="status">{PROBE_LABELS[result.status]}</p>}
      </form>
    </Card>
  )
}
