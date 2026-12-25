/*
 * MCP 与 REST 接入。
 * GET /healthz、GET /readyz、GET /openapi.json
 *
 * 路由清单直接从本机 OpenAPI 读取，不写死在前端：
 * 后端增删路由后本页随之变化，避免文档与实现脱节。
 */

import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { RefreshCw } from 'lucide-react'
import { system } from '../api/services'
import { findModule } from '../app/modules'
import { DataTable, type Column } from '../components/DataTable'
import { Card, DefList, PageHeader } from '../components/Primitives'
import { ErrorState, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'

const MODULE = findModule('system.integrations')!

interface RouteRow {
  key: string
  method: string
  path: string
  summary: string
  tag: string
}

export function IntegrationsPage() {
  return (
    <>
      <PageHeader module={MODULE} />
      <HealthCards />
      <RouteTable />
      <ClientNotes />
    </>
  )
}

function HealthCards() {
  const health = useQuery({ queryKey: ['healthz'], queryFn: system.health })
  const ready = useQuery({ queryKey: ['readyz'], queryFn: system.ready })

  const rows: [string, string, typeof health][] = [
    ['存活探针', 'GET /healthz', health],
    ['就绪探针', 'GET /readyz', ready],
  ]

  return (
    <Card
      title="后端健康状态"
      hint="查看应用、数据库与任务队列的连接状态。"
      actions={
        <button
          type="button"
          className="btn btn--sm"
          onClick={() => {
            void health.refetch()
            void ready.refetch()
          }}
        >
          <RefreshCw size={13} aria-hidden /> 重新探测
        </button>
      }
    >
      <div className="grid grid--kpi">
        {rows.map(([label, endpoint, q]) => (
          <div className="card" key={endpoint}>
            <div className="card__body">
              <div className="kpi__label">{label}</div>
              <div style={{ marginTop: 'var(--sp-2)' }}>
                {q.isPending ? (
                  <span className="row" style={{ gap: 'var(--sp-2)' }}>
                    <span className="spinner" aria-hidden />
                    <span className="small muted">探测中…</span>
                  </span>
                ) : q.error ? (
                  <StatusBadge status="FAILED" title={String(q.error)} />
                ) : (
                  <span className="row" style={{ gap: 'var(--sp-2)' }}>
                    <StatusBadge status={q.data?.ok ? 'PASSED' : 'FAILED'} />
                    <span className="tabular small muted">HTTP {q.data?.status}</span>
                  </span>
                )}
              </div>
              <div className="kpi__note">
                <code className="micro">{endpoint}</code>
              </div>
            </div>
          </div>
        ))}
      </div>
    </Card>
  )
}

function RouteTable() {
  const query = useQuery({ queryKey: ['openapi'], queryFn: system.openapi })
  const [filterTag, setFilterTag] = useState<string | null>(null)

  const { rows, tags, title, version } = useMemo(() => {
    const doc = query.data
    const out: RouteRow[] = []
    const paths = (doc?.paths ?? {}) as Record<string, Record<string, unknown>>
    for (const [path, ops] of Object.entries(paths)) {
      for (const [method, op] of Object.entries(ops)) {
        if (!['get', 'post', 'put', 'patch', 'delete'].includes(method)) continue
        const o = op as { summary?: string; tags?: string[] }
        out.push({
          key: `${method} ${path}`,
          method: method.toUpperCase(),
          path,
          summary: o.summary ?? '',
          tag: o.tags?.[0] ?? '—',
        })
      }
    }
    out.sort((a, b) => a.path.localeCompare(b.path) || a.method.localeCompare(b.method))
    const info = (doc?.info ?? {}) as { title?: string; version?: string }
    return {
      rows: out,
      tags: Array.from(new Set(out.map((r) => r.tag))).sort(),
      title: info.title ?? '',
      version: info.version ?? '',
    }
  }, [query.data])

  const columns: Column<RouteRow>[] = [
    {
      key: 'method',
      header: '方法',
      sortable: true,
      text: (r) => r.method,
      render: (r) => <span className="chip">{r.method}</span>,
    },
    {
      key: 'path',
      header: '路径',
      sortable: true,
      text: (r) => r.path,
      render: (r) => <code className="small mono">{r.path}</code>,
    },
    {
      key: 'tag',
      header: '分组',
      sortable: true,
      text: (r) => r.tag,
      render: (r) => <span className="muted small">{r.tag}</span>,
    },
    {
      key: 'summary',
      header: '说明',
      optional: true,
      text: (r) => r.summary,
      render: (r) => <span className="small">{r.summary || '—'}</span>,
    },
  ]

  const shown = filterTag ? rows.filter((r) => r.tag === filterTag) : rows

  return (
    <Card
      title="OpenAPI 实际路由"
      hint={
        query.data
          ? `读取自本机 /openapi.json：${title} ${version} · 共 ${rows.length} 条路由。`
          : '读取自本机 /openapi.json。'
      }
      actions={
        <button type="button" className="btn btn--sm" onClick={() => void query.refetch()}>
          <RefreshCw size={13} aria-hidden /> 刷新
        </button>
      }
      padded={false}
    >
      {query.error ? (
        <div style={{ padding: 'var(--sp-5)' }}>
          <ErrorState
            error={query.error}
            title="OpenAPI 读取失败"
            onRetry={() => void query.refetch()}
          />
        </div>
      ) : query.isPending ? (
        <div style={{ padding: 'var(--sp-5)' }}>
          <SkeletonRows rows={8} />
        </div>
      ) : (
        <>
          <div
            className="row"
            style={{
              gap: 'var(--sp-2)',
              flexWrap: 'wrap',
              padding: 'var(--sp-4) var(--sp-5) 0',
            }}
          >
            <button
              type="button"
              className={`btn btn--sm${filterTag === null ? ' btn--primary' : ''}`}
              onClick={() => setFilterTag(null)}
            >
              全部 {rows.length}
            </button>
            {tags.map((t) => (
              <button
                key={t}
                type="button"
                className={`btn btn--sm${filterTag === t ? ' btn--primary' : ''}`}
                onClick={() => setFilterTag(t)}
              >
                {t} {rows.filter((r) => r.tag === t).length}
              </button>
            ))}
          </div>
          <DataTable
            rows={shown}
            columns={columns}
            rowKey={(r) => r.key}
            searchPlaceholder="按路径、方法或说明过滤"
            emptyMessage="该分组下没有路由。"
          />
        </>
      )}
    </Card>
  )
}

function ClientNotes() {
  return (
    <Card title="接入方式" hint="Dashboard 与 Agent 侧共用同一组后端接口与审批口径。">
      <DefList
        items={[
          [
            'REST',
            <span key="rest" className="small">
              业务接口统一挂载在 <code>/api/v1</code>；写接口与带项目范围的读接口必须带{' '}
              <code>project_id</code>，不一致返回 403 <code>PROJECT_SCOPE_MISMATCH</code>。
              创建任务、测试运行、计划执行与脚本执行必须带 <code>Idempotency-Key</code> 请求头。
            </span>,
          ],
          [
            '错误结构',
            <span key="err" className="small">
              业务错误统一为{' '}
              <code>{'{"error":{"code","message","request_id","details"}}'}</code>；
              请求体校验失败时为 FastAPI 的 422 <code>detail</code> 结构，前端两种都做了解析。
            </span>,
          ],
          [
            'MCP',
            <span key="mcp" className="small">
              MCP 工具首包面向 Agent 侧（DeepSeek Harness）暴露同一批能力。后端 OpenAPI
              中没有 MCP 自身的管理路由，所以本页不展示 MCP 连接状态——那部分状态在 Harness
              侧，不在本服务里。
            </span>,
          ],
          [
            '凭据',
            <span key="sec" className="small">
              环境中的 Secret 以引用形式保存（例如 <code>env:JAYTESTPILOT_ORDER_TOKEN</code>），
              前端只读引用名，不读取也不保存明文。浏览器存储里只有主题、侧栏和最近项目等 UI 偏好。
            </span>,
          ],
        ]}
      />
    </Card>
  )
}
