/*
 * 项目与环境。
 * 真实接口：GET/POST /projects、GET/POST /projects/{id}/environments、PATCH /environments/{id}。
 * PATCH 必须带 project_id 查询参数；归属不符时后端返回 403 PROJECT_SCOPE_MISMATCH。
 */

import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { Plus, RefreshCw } from 'lucide-react'
import { useAccessSession, useOrganizations, type Organization } from '../api/access'
import { environments as envApi, projects as projectApi } from '../api/services'
import type { Environment, Project } from '../api/types'
import { errorText } from '../api/client'
import { findModule } from '../app/modules'
import { useUi } from '../app/store'
import { useEnvironmentsQuery, useProjectsQuery } from '../shell/ContextPickers'
import { DataTable, type Column } from '../components/DataTable'
import { Drawer, Modal } from '../components/Overlay'
import {
  CheckboxField,
  JsonField,
  SelectField,
  TextField,
  isValidJson,
  parseJsonOr,
} from '../components/Form'
import {
  Card,
  DefList,
  IdChip,
  JsonBlock,
  PageHeader,
  Timestamp,
} from '../components/Primitives'
import { GapNotice } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/Toast'

const MODULE = findModule('project.list')!

export function ProjectsPage() {
  const toast = useToast()
  const qc = useQueryClient()
  const { projectId, setProject, environmentId, setEnvironment } = useUi()
  const [params, setParams] = useSearchParams()

  const session = useAccessSession()
  const enterprise = session.data?.mode === 'enterprise'
  const organizations = useOrganizations(enterprise && session.data?.authenticated === true)
  const administered = organizations.data?.items.filter((org) => org.role === 'admin') ?? []
  const canCreate = enterprise ? administered.length > 0 : session.data?.role === 'admin'
  const projectsQuery = useProjectsQuery()
  const envQuery = useEnvironmentsQuery(projectId)

  const [newProjectOpen, setNewProjectOpen] = useState(false)
  const [newEnvOpen, setNewEnvOpen] = useState(false)
  const [editEnv, setEditEnv] = useState<Environment | null>(null)

  const focusedEnvId = params.get('environment')
  const focusedEnv = envQuery.data?.items.find((e) => e.id === focusedEnvId) ?? null

  const createProject = useMutation({
    mutationFn: projectApi.create,
    onSuccess: (p) => {
      toast.success(`项目已创建：${p.name}`)
      void qc.invalidateQueries({ queryKey: ['projects'] })
      void qc.invalidateQueries({ queryKey: ['projects-paged'] })
      void qc.invalidateQueries({ queryKey: ['access-session'] })
      setProject(p.id)
      setNewProjectOpen(false)
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const createEnv = useMutation({
    mutationFn: (vars: { projectId: string; body: Parameters<typeof envApi.create>[1] }) =>
      envApi.create(vars.projectId, vars.body),
    onSuccess: (e) => {
      toast.success(`环境已创建：${e.name}（v${e.version}）`)
      void qc.invalidateQueries({ queryKey: ['environments'] })
      setEnvironment(e.id)
      setNewEnvOpen(false)
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const patchEnv = useMutation({
    mutationFn: (vars: {
      environmentId: string
      projectId: string
      body: Parameters<typeof envApi.update>[2]
    }) => envApi.update(vars.environmentId, vars.projectId, vars.body),
    onSuccess: (e) => {
      toast.success(`环境已更新：${e.name} 升至 v${e.version}`)
      void qc.invalidateQueries({ queryKey: ['environments'] })
      setEditEnv(null)
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const projectColumns: Column<Project>[] = [
    {
      key: 'name',
      header: '名称',
      sortable: true,
      text: (p) => p.name,
      render: (p) => (
        <span className="row" style={{ gap: 'var(--sp-2)' }}>
          <strong className="small">{p.name}</strong>
          {enterprise && <span className="muted small">
            {organizations.data?.items.find((org) => org.id === p.organization_id)?.name ?? p.organization_id}
          </span>}
          {p.id === projectId ? <span className="badge badge--accent">当前</span> : null}
        </span>
      ),
    },
    {
      key: 'id',
      header: '项目 ID',
      text: (p) => p.id,
      render: (p) => <IdChip value={p.id} />,
    },
    {
      key: 'status',
      header: '状态',
      sortable: true,
      text: (p) => p.status,
      render: (p) => <StatusBadge status={p.status} />,
    },
    {
      key: 'description',
      header: '说明',
      optional: true,
      text: (p) => p.description ?? '',
      render: (p) => <span className="small muted">{p.description || '—'}</span>,
    },
    {
      key: 'default_env',
      header: '默认环境',
      optional: true,
      text: (p) => p.default_environment_id ?? '',
      render: (p) =>
        p.default_environment_id ? (
          <code className="chip">{p.default_environment_id}</code>
        ) : (
          <span className="muted micro">未设置</span>
        ),
    },
    {
      key: 'created',
      header: '创建时间',
      sortable: true,
      text: (p) => p.created_at,
      render: (p) => <Timestamp value={p.created_at} />,
    },
    {
      key: 'actions',
      header: '',
      align: 'right',
      render: (p) => (
        <button
          type="button"
          className="btn btn--sm"
          onClick={(e) => {
            e.stopPropagation()
            setProject(p.id)
            toast.info(`已切换到项目 ${p.name}`)
          }}
          disabled={p.id === projectId}
        >
          {p.id === projectId ? '已选中' : '设为当前'}
        </button>
      ),
    },
  ]

  const envColumns: Column<Environment>[] = [
    {
      key: 'name',
      header: '名称',
      sortable: true,
      text: (e) => e.name,
      render: (e) => (
        <span className="row" style={{ gap: 'var(--sp-2)' }}>
          <strong className="small">{e.name}</strong>
          {e.id === environmentId ? <span className="badge badge--accent">当前</span> : null}
        </span>
      ),
    },
    {
      key: 'base_url',
      header: '基础地址',
      text: (e) => e.base_url,
      render: (e) => (
        <code className="chip truncate" style={{ maxWidth: 260 }} title={e.base_url}>
          {e.base_url}
        </code>
      ),
    },
    {
      key: 'version',
      header: '版本',
      sortable: true,
      text: (e) => String(e.version).padStart(6, '0'),
      render: (e) => <span className="chip">v{e.version}</span>,
    },
    {
      key: 'enabled',
      header: '启用',
      render: (e) => <StatusBadge status={e.enabled ? 'ACTIVE' : 'DISABLED'} />,
    },
    {
      key: 'dynamic',
      header: '写操作',
      render: (e) =>
        e.allow_dynamic_actions ? (
          <span className="badge badge--warning" title="allow_dynamic_actions = true">
            允许
          </span>
        ) : (
          <span className="badge">只读</span>
        ),
    },
    {
      key: 'hosts',
      header: '允许主机',
      optional: true,
      text: (e) => e.allowed_hosts.join(','),
      render: (e) => (
        <span className="small muted">
          {e.allowed_hosts.length > 0 ? e.allowed_hosts.join('、') : '—'}
        </span>
      ),
    },
    {
      key: 'secrets',
      header: 'Secret 引用',
      optional: true,
      render: (e) => (
        <span className="small muted">{Object.keys(e.secret_refs).length} 项</span>
      ),
    },
    {
      key: 'actions',
      header: '',
      align: 'right',
      render: (e) => (
        <span className="row" style={{ gap: 'var(--sp-2)', justifyContent: 'flex-end' }}>
          <button
            type="button"
            className="btn btn--sm"
            onClick={(ev) => {
              ev.stopPropagation()
              setEnvironment(e.id)
            }}
            disabled={e.id === environmentId}
          >
            {e.id === environmentId ? '已选中' : '设为当前'}
          </button>
          <button
            type="button"
            className="btn btn--sm"
            onClick={(ev) => {
              ev.stopPropagation()
              setEditEnv(e)
            }}
          >
            编辑
          </button>
        </span>
      ),
    },
  ]

  return (
    <>
      <PageHeader
        module={MODULE}
        actions={
          <>
            <button
              type="button"
              className="btn btn--sm"
              onClick={() => {
                void projectsQuery.refetch()
                void envQuery.refetch()
              }}
            >
              <RefreshCw size={13} aria-hidden /> 刷新
            </button>
            <button
              type="button"
              className="btn btn--sm btn--primary"
              disabled={!canCreate}
              onClick={() => setNewProjectOpen(true)}
            >
              <Plus size={13} aria-hidden /> 新建项目
            </button>
          </>
        }
      />

      <Card title="项目" hint="点击行可查看详情，或直接设为当前上下文。" padded={false}>
        <DataTable
          rows={projectsQuery.data?.items ?? []}
          columns={projectColumns}
          rowKey={(p) => p.id}
          loading={projectsQuery.isPending}
          error={projectsQuery.error}
          onRetry={() => void projectsQuery.refetch()}
          searchPlaceholder="按名称或 ID 过滤"
          selectedKey={projectId}
          onRowClick={(p) => setParams({ project: p.id })}
          emptyMessage="还没有项目。新建一个项目后即可创建环境并发起任务。"
          emptyAction={
            <button
              type="button"
              className="btn btn--sm btn--primary"
              disabled={!canCreate}
              onClick={() => setNewProjectOpen(true)}
            >
              新建项目
            </button>
          }
          footNote={
            projectsQuery.data
              ? `已加载 ${projectsQuery.data.items.length} / ${projectsQuery.data.total} 条，按名称筛选已加载的项目`
              : undefined
          }
        />
      </Card>

      <Card
        title="测试环境"
        hint={
          projectId
            ? '环境包含基础地址、允许主机、变量与 Secret 引用。修改会生成新版本，只影响之后创建的任务。'
            : '先在上方选择一个项目，再查看或新建环境。'
        }
        actions={
          projectId ? (
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setNewEnvOpen(true)}
            >
              <Plus size={13} aria-hidden /> 新建环境
            </button>
          ) : undefined
        }
        padded={false}
      >
        {projectId ? (
          <DataTable
            rows={envQuery.data?.items ?? []}
            columns={envColumns}
            rowKey={(e) => e.id}
            loading={envQuery.isPending}
            error={envQuery.error}
            onRetry={() => void envQuery.refetch()}
            searchPlaceholder="按名称或地址过滤"
            selectedKey={environmentId}
            onRowClick={(e) => setParams({ environment: e.id })}
            emptyMessage="该项目下还没有环境。需要写操作的用例必须在环境上显式开启 allow_dynamic_actions。"
            emptyAction={
              <button
                type="button"
                className="btn btn--sm btn--primary"
                onClick={() => setNewEnvOpen(true)}
              >
                新建环境
              </button>
            }
          />
        ) : (
          <div className="state">
            <span className="state__title">未选择项目</span>
            <span className="state__msg">
              请先选择项目，再查看该项目的环境。
            </span>
          </div>
        )}
      </Card>

      <GapNotice items={MODULE.restGaps ?? []} />

      <NewProjectModal
        key={administered.map((org) => org.id).join(',')}
        open={newProjectOpen}
        organizations={enterprise ? administered : undefined}
        onClose={() => setNewProjectOpen(false)}
        pending={createProject.isPending}
        onSubmit={(body) => createProject.mutate(body)}
      />

      {projectId ? (
        <NewEnvironmentDrawer
          open={newEnvOpen}
          onClose={() => setNewEnvOpen(false)}
          pending={createEnv.isPending}
          onSubmit={(body) => createEnv.mutate({ projectId, body })}
        />
      ) : null}

      {editEnv && projectId ? (
        <EditEnvironmentDrawer
          env={editEnv}
          onClose={() => setEditEnv(null)}
          pending={patchEnv.isPending}
          onSubmit={(body) =>
            patchEnv.mutate({ environmentId: editEnv.id, projectId, body })
          }
        />
      ) : null}

      <Drawer
        open={Boolean(focusedEnv)}
        onClose={() => setParams({})}
        title={focusedEnv ? `环境：${focusedEnv.name}` : '环境'}
        subtitle={focusedEnv ? `版本 v${focusedEnv.version}` : undefined}
      >
        {focusedEnv ? (
          <div className="stack">
            <DefList
              items={[
                ['环境 ID', <IdChip key="id" value={focusedEnv.id} />],
                ['所属项目', <IdChip key="p" value={focusedEnv.project_id} />],
                ['基础地址', <code key="u" className="mono">{focusedEnv.base_url}</code>],
                ['版本', `v${focusedEnv.version}`],
                [
                  '启用',
                  <StatusBadge key="e" status={focusedEnv.enabled ? 'ACTIVE' : 'DISABLED'} />,
                ],
                [
                  '允许写操作',
                  focusedEnv.allow_dynamic_actions ? (
                    <span key="d" className="badge badge--warning">
                      allow_dynamic_actions = true
                    </span>
                  ) : (
                    <span key="d" className="badge">
                      只读
                    </span>
                  ),
                ],
                [
                  '允许主机',
                  focusedEnv.allowed_hosts.length > 0
                    ? focusedEnv.allowed_hosts.join('、')
                    : null,
                ],
                ['创建时间', <Timestamp key="c" value={focusedEnv.created_at} />],
                ['更新时间', <Timestamp key="u2" value={focusedEnv.updated_at} />],
              ]}
            />
            <JsonBlock value={focusedEnv.variables} label="变量 variables" />
            <JsonBlock value={focusedEnv.secret_refs} label="Secret 引用 secret_refs（只存引用，不存值）" />
          </div>
        ) : null}
      </Drawer>
    </>
  )
}

function NewProjectModal({
  open,
  organizations,
  onClose,
  pending,
  onSubmit,
}: {
  open: boolean
  onClose: () => void
  pending: boolean
  organizations?: Organization[]
  onSubmit: (body: Parameters<typeof projectApi.create>[0]) => void
}) {
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [organization, setOrganization] = useState(organizations?.[0]?.id ?? '')
  const invalid = !name.trim() || (organizations !== undefined && !organization)

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="新建项目"
      subtitle="项目是所有测试资产与任务的归属单位。"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={invalid || pending}
            onClick={() =>
              onSubmit({
                name: name.trim(), description: description.trim() || null,
                organization_id: organization || undefined,
              })
            }
          >
            {pending ? '提交中…' : '创建'}
          </button>
        </>
      }
    >
      {organizations && <SelectField
        label="所属组织"
        required
        value={organization}
        onChange={setOrganization}
        options={organizations.map((org) => ({ value: org.id, label: org.name }))}
      />}
      <TextField
        label="项目名称"
        required
        value={name}
        onChange={setName}
        placeholder="例如 orders-regression"
        error={invalid && name.length > 0 ? '名称不能为空' : null}
      />
      <TextField
        label="说明"
        value={description}
        onChange={setDescription}
        hint="可选。用于区分同类项目的用途。"
      />
    </Modal>
  )
}

function NewEnvironmentDrawer({
  open,
  onClose,
  pending,
  onSubmit,
}: {
  open: boolean
  onClose: () => void
  pending: boolean
  onSubmit: (body: Parameters<typeof envApi.create>[1]) => void
}) {
  const [name, setName] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const [hosts, setHosts] = useState('')
  const [variables, setVariables] = useState('{}')
  const [secretRefs, setSecretRefs] = useState('{}')
  const [allowDynamic, setAllowDynamic] = useState(false)
  const [enabled, setEnabled] = useState(true)

  const ok =
    name.trim().length > 0 &&
    baseUrl.trim().length > 0 &&
    isValidJson(variables) &&
    isValidJson(secretRefs)

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="新建环境"
      subtitle="Secret 只写引用（如 env:JAYTESTPILOT_ORDER_TOKEN），实际值由 Runner 解析。"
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
                base_url: baseUrl.trim(),
                allowed_hosts: hosts
                  .split(/[\s,，]+/)
                  .map((h) => h.trim())
                  .filter(Boolean),
                variables: parseJsonOr<Record<string, unknown>>(variables, {}),
                secret_refs: parseJsonOr<Record<string, unknown>>(secretRefs, {}),
                allow_dynamic_actions: allowDynamic,
                enabled,
              })
            }
          >
            {pending ? '提交中…' : '创建环境'}
          </button>
        </>
      }
    >
      <TextField
        label="环境名称"
        required
        value={name}
        onChange={setName}
        placeholder="例如 synthetic-a"
      />
      <TextField
        label="基础地址"
        required
        mono
        value={baseUrl}
        onChange={setBaseUrl}
        placeholder="http://sut-a:8001"
        hint="当前 Runner 仅支持 Compose 内网的合成地址（http://sut-a:8001、http://sut-b:8001、http://ui-sut:3000）。"
      />
      <TextField
        label="允许主机"
        value={hosts}
        onChange={setHosts}
        hint="用空格或逗号分隔。留空表示不额外放行。"
        placeholder="sut-a ui-sut"
      />
      <JsonField
        label="变量 variables"
        value={variables}
        onChange={setVariables}
        rows={5}
        hint="非敏感结构化数据。"
      />
      <JsonField
        label="Secret 引用 secret_refs"
        value={secretRefs}
        onChange={setSecretRefs}
        rows={5}
        hint='只允许 env: 引用，例如 {"order_token": "env:JAYTESTPILOT_ORDER_TOKEN"}。不要在此填入任何真实凭据。'
      />
      <CheckboxField
        label="允许写操作（allow_dynamic_actions）"
        checked={allowDynamic}
        onChange={setAllowDynamic}
        hint="只有显式开启后，会改变数据的用例与动态预检才可以执行。"
      />
      <CheckboxField label="启用该环境" checked={enabled} onChange={setEnabled} />
    </Drawer>
  )
}

function EditEnvironmentDrawer({
  env,
  onClose,
  pending,
  onSubmit,
}: {
  env: Environment
  onClose: () => void
  pending: boolean
  onSubmit: (body: Parameters<typeof envApi.update>[2]) => void
}) {
  const [baseUrl, setBaseUrl] = useState(env.base_url)
  const [hosts, setHosts] = useState(env.allowed_hosts.join(' '))
  const [variables, setVariables] = useState(JSON.stringify(env.variables, null, 2))
  const [secretRefs, setSecretRefs] = useState(JSON.stringify(env.secret_refs, null, 2))
  const [allowDynamic, setAllowDynamic] = useState(env.allow_dynamic_actions)
  const [enabled, setEnabled] = useState(env.enabled)

  const ok = baseUrl.trim().length > 0 && isValidJson(variables) && isValidJson(secretRefs)

  return (
    <Drawer
      open
      onClose={onClose}
      title={`编辑环境：${env.name}`}
      subtitle={`当前 v${env.version} · 提交后生成新版本，已创建的任务保留旧快照`}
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
                base_url: baseUrl.trim(),
                allowed_hosts: hosts
                  .split(/[\s,，]+/)
                  .map((h) => h.trim())
                  .filter(Boolean),
                variables: parseJsonOr<Record<string, unknown>>(variables, {}),
                secret_refs: parseJsonOr<Record<string, unknown>>(secretRefs, {}),
                allow_dynamic_actions: allowDynamic,
                enabled,
              })
            }
          >
            {pending ? '提交中…' : '保存为新版本'}
          </button>
        </>
      }
    >
      <TextField label="基础地址" required mono value={baseUrl} onChange={setBaseUrl} />
      <TextField label="允许主机" value={hosts} onChange={setHosts} hint="用空格或逗号分隔。" />
      <JsonField label="变量 variables" value={variables} onChange={setVariables} rows={6} />
      <JsonField
        label="Secret 引用 secret_refs"
        value={secretRefs}
        onChange={setSecretRefs}
        rows={5}
        hint="只允许 env: 引用，不要填入真实凭据。"
      />
      <CheckboxField
        label="允许写操作（allow_dynamic_actions）"
        checked={allowDynamic}
        onChange={setAllowDynamic}
        hint="关闭后，依赖写操作的用例在该环境将被拒绝执行。"
      />
      <CheckboxField label="启用该环境" checked={enabled} onChange={setEnabled} />
    </Drawer>
  )
}
