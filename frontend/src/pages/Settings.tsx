import { useState } from 'react'
import { Moon, Sun, Trash2 } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { useAccessSession, useOrganizations } from '../api/access'
import { buildPath, request } from '../api/client'
import { findModule } from '../app/modules'
import { useUi, type Theme } from '../app/store'
import { AccessPanel } from '../components/AccessPanel'
import { SelectField, TextField } from '../components/Form'
import { Card, DefList, PageHeader } from '../components/Primitives'
import { ErrorState } from '../components/States'
import { useToast } from '../components/Toast'

const MODULE = findModule('system.settings')!

export function AccessPage() {
  return <>
    <PageHeader module={findModule('system.access')!} />
    <AccessPanel />
    <AuditPanel />
    <Card title="项目角色">
      <DefList items={[
        ['管理员', '管理项目、环境、审批和模型配置。'],
        ['执行者', '准备授权项目的资产并提交已批准的执行。'],
        ['审核人', '审核授权项目的资产和执行审批。'],
        ['只读', '查看授权项目、运行与证据。'],
      ]} />
    </Card>
  </>
}

export function SettingsPage() {
  const toast = useToast()
  const session = useAccessSession()
  const {
    theme,
    setTheme,
    sidebarCollapsed,
    setSidebarCollapsed,
    operator,
    setOperator,
    projectId,
    environmentId,
    storageAvailable,
  } = useUi()
  const [operatorDraft, setOperatorDraft] = useState(operator)

  const themes: { value: Theme; label: string; note: string }[] = [
    { value: 'light', label: '浅色', note: '暖橙强调色 + 米白底，长时间阅读表格为主' },
    { value: 'dark', label: '深色', note: '黑白灰为主，仅状态色保留色相' },
  ]

  return (
    <>
      <PageHeader module={MODULE} />
      <AccessPanel />

      <Card
        title="主题"
        hint="选择后立即生效并写入浏览器偏好，刷新后保持。首次进入时参考系统的深浅色偏好。"
      >
        <div className="row" style={{ gap: 'var(--sp-3)', flexWrap: 'wrap' }}>
          {themes.map((t) => (
            <button
              key={t.value}
              type="button"
              className={`btn${theme === t.value ? ' btn--primary' : ''}`}
              aria-pressed={theme === t.value}
              onClick={() => setTheme(t.value)}
            >
              {t.value === 'light' ? <Sun size={14} aria-hidden /> : <Moon size={14} aria-hidden />}
              {t.label}
            </button>
          ))}
        </div>
        <p className="small muted" style={{ marginTop: 'var(--sp-3)' }}>
          {themes.find((t) => t.value === theme)?.note}
        </p>
      </Card>

      <Card title="界面偏好">
        <label className="row" style={{ gap: 'var(--sp-3)', cursor: 'pointer' }}>
          <input
            type="checkbox"
            checked={sidebarCollapsed}
            onChange={(e) => setSidebarCollapsed(e.target.checked)}
          />
          <span className="stack" style={{ gap: 0 }}>
            <span className="small">默认折叠侧栏</span>
            <span className="muted micro">
              窄屏下侧栏始终以抽屉形式呈现，该偏好只影响桌面宽度。
            </span>
          </span>
        </label>
      </Card>

      {session.data?.mode === 'local' && <Card
        title="审批人标识"
        hint="本机单用户模式使用此标识填充审批记录。"
      >
        <div className="row" style={{ gap: 'var(--sp-3)', alignItems: 'flex-end' }}>
          <div style={{ flex: '1 1 280px' }}>
            <TextField
              label="approver"
              value={operatorDraft}
              onChange={setOperatorDraft}
              placeholder="local-operator"
              hint="后端按该值记录审批人。"
            />
          </div>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={!operatorDraft.trim() || operatorDraft.trim() === operator}
            onClick={() => {
              setOperator(operatorDraft.trim())
              toast.success('审批人标识已更新')
            }}
          >
            保存
          </button>
        </div>
      </Card>}

      <Card
        title="浏览器存储"
        hint="这里列出本应用实际写入浏览器的全部键。业务数据一律来自后端，不做本地缓存。"
      >
        <DefList
          items={[
            ['存储可用性', storageAvailable ? 'localStorage 可用，偏好会持久保存' : 'localStorage 不可用，偏好仅在本次会话内有效'],
            ['jtp.theme', theme],
            ['jtp.sidebar', sidebarCollapsed ? '1（折叠）' : '0（展开）'],
            ['jtp.project', projectId ?? null],
            ['jtp.environment', environmentId ?? null],
            ['jtp.operator', operator],
            [
              'jtp.recent.*（sessionStorage）',
              <span key="r" className="small">
                文档、业务流、预检、快照、脚本、用例版本和计划执行
                在本次会话内查看过的 <strong>ID</strong>，用作导航书签。只存 ID，不缓存任何业务内容，
                关闭标签页即清空。
              </span>,
            ],
          ]}
        />
        <p className="small muted" style={{ marginTop: 'var(--sp-4)' }}>
          凭据和访问令牌不写入 localStorage 或 sessionStorage。令牌模式使用 HttpOnly 会话 Cookie。
        </p>
        <div style={{ marginTop: 'var(--sp-4)' }}>
          <button
            type="button"
            className="btn btn--sm btn--danger"
            onClick={() => {
              try {
                for (const k of Object.keys(window.sessionStorage)) {
                  if (k.startsWith('jtp.recent.')) window.sessionStorage.removeItem(k)
                }
                toast.success('已清除本次会话的 ID 书签')
              } catch {
                toast.error('浏览器存储不可用，没有可清除的内容')
              }
            }}
          >
            <Trash2 size={13} aria-hidden /> 清除会话 ID 书签
          </button>
        </div>
      </Card>

    </>
  )
}


type AuditEvent = { id: string; actor: string; action: string; request_id?: string; created_at: string }

function AuditPanel() {
  const access = useAccessSession().data
  const organizations = useOrganizations(access?.mode === 'enterprise' && access.authenticated)
  const administered = organizations.data?.items.filter((item) => item.role === 'admin') ?? []
  const [selected, setSelected] = useState('')
  const [filter, setFilter] = useState({ subject: '', action: '', request_id: '' })
  const [page, setPage] = useState(1)
  const org = administered.find((item) => item.id === selected) ?? administered[0]
  const path = '/enterprise/organizations/' + (org?.id ?? '') + '/audit'
  const results = useQuery({
    queryKey: ['organization-audit', org?.id, filter, page],
    queryFn: () => request<{ items: AuditEvent[]; has_more: boolean }>(path, { query: { ...filter, page } }),
    enabled: Boolean(org),
  })
  if (!org) return null
  return <Card title="组织审计">
    <div className="stack">
      <SelectField label="组织" value={org.id} onChange={(id) => { setSelected(id); setPage(1) }}
        options={administered.map((item) => ({ value: item.id, label: item.name }))} />
      <form className="stack" onSubmit={(event) => {
        event.preventDefault()
        const fields = new FormData(event.currentTarget)
        setFilter({ subject: String(fields.get('subject') ?? '').trim(),
          action: String(fields.get('action') ?? '').trim(), request_id: String(fields.get('request') ?? '').trim() })
        setPage(1)
      }}>
        <label>操作者 <input className="input" name="subject" maxLength={80} /></label>
        <label>动作 <input className="input" name="action" placeholder="evidence.read" maxLength={64} /></label>
        <label>请求 ID <input className="input" name="request" maxLength={64} /></label>
        <div className="row"><button className="btn" type="submit">筛选</button>
          <a className="btn" href={buildPath(path, { ...filter, page, export: 'true' })}>导出本页</a></div>
      </form>
      {results.error ? <ErrorState error={results.error} onRetry={() => void results.refetch()} />
        : results.isPending ? <p role="status">正在读取审计记录…</p>
        : results.data.items.length === 0 ? <p>这一页没有匹配记录。</p>
        : <ul>{results.data.items.map((event) => <li key={event.id}>
          {new Date(event.created_at).toLocaleString()} · {event.actor} · <code>{event.action}</code>
          {event.request_id && <> · <code>{event.request_id}</code></>}
        </li>)}</ul>}
      <div className="row">
        <button className="btn" disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</button>
        <button className="btn" disabled={!results.data?.has_more} onClick={() => setPage(page + 1)}>下一页</button>
      </div>
    </div>
  </Card>
}
