/* 加载、空、错误与受限四类状态块。表格与页面共用，覆盖双主题。 */

import { AlertCircle, Inbox, Lock, RefreshCw } from 'lucide-react'
import type { ReactNode } from 'react'
import { errorText } from '../api/client'

export function LoadingState({ label = '正在加载…' }: { label?: string }) {
  return (
    <div className="state" role="status" aria-live="polite">
      <span className="spinner" aria-hidden />
      <span className="state__msg">{label}</span>
    </div>
  )
}

export function SkeletonRows({ rows = 4 }: { rows?: number }) {
  return (
    <div className="stack stack--tight" style={{ padding: 'var(--sp-5)' }} aria-hidden>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="skeleton" style={{ width: `${92 - i * 9}%` }} />
      ))}
    </div>
  )
}

export function EmptyState({
  title = '暂无数据',
  message,
  action,
}: {
  title?: string
  message?: ReactNode
  action?: ReactNode
}) {
  return (
    <div className="state">
      <span className="state__icon" aria-hidden>
        <Inbox size={20} />
      </span>
      <span className="state__title">{title}</span>
      {message ? <span className="state__msg">{message}</span> : null}
      {action}
    </div>
  )
}

export function ErrorState({
  error,
  onRetry,
  title = '请求失败',
}: {
  error: unknown
  onRetry?: () => void
  title?: string
}) {
  return (
    <div className="state state--error" role="alert">
      <span className="state__icon" aria-hidden>
        <AlertCircle size={20} />
      </span>
      <span className="state__title">{title}</span>
      <span className="state__msg mono">{errorText(error)}</span>
      {onRetry ? (
        <button type="button" className="btn btn--sm" onClick={onRetry}>
          <RefreshCw size={13} aria-hidden /> 重试
        </button>
      ) : null}
    </div>
  )
}

/** 后端接口缺口或依赖未就绪时的受限提示，不用演示数据伪造连通性。 */
export function GapNotice({ items, title = '当前可用范围' }: { items: string[]; title?: string }) {
  if (items.length === 0) return null
  return (
    <div
      className="card"
      style={{
        borderColor: 'var(--status-info)',
        background: 'var(--status-info-soft)',
      }}
    >
      <div className="card__body" style={{ padding: 'var(--sp-4) var(--sp-5)' }}>
        <div className="row" style={{ gap: 'var(--sp-2)', alignItems: 'flex-start' }}>
          <span style={{ color: 'var(--status-info)', display: 'flex', marginTop: 2 }} aria-hidden>
            <Lock size={14} />
          </span>
          <div className="stack stack--tight" style={{ flex: 1 }}>
            <strong className="small">{title}</strong>
            <ul className="small muted" style={{ margin: 0, paddingLeft: 'var(--sp-5)' }}>
              {items.map((it) => (
                <li key={it}>{it}</li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </div>
  )
}
