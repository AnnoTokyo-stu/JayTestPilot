/* 页面级与行内共用的小组件。 */

import { Check, Copy, ExternalLink } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import type { ModuleDefinition } from '../app/modules'
import { STATUS_LABEL } from '../app/modules'

export function PageHeader({
  module,
  actions,
  children,
}: {
  module: ModuleDefinition
  actions?: ReactNode
  children?: ReactNode
}) {
  return (
    <header className="stack stack--tight">
      <div className="row row--between" style={{ alignItems: 'flex-start' }}>
        <div className="stack stack--tight" style={{ minWidth: 0 }}>
          <div className="row" style={{ gap: 'var(--sp-3)' }}>
            <h1 style={{ fontSize: 'var(--fs-title)' }}>{module.title}</h1>
            <ModuleStatusBadge status={module.status} />
          </div>
          <p className="muted small" style={{ maxWidth: '86ch' }}>
            {module.description}
          </p>
        </div>
        {actions ? <div className="card__actions">{actions}</div> : null}
      </div>
      {children}
    </header>
  )
}

export function ModuleStatusBadge({
  status,
}: {
  status: ModuleDefinition['status']
}) {
  const tone =
    status === 'ACTIVE'
      ? 'success'
      : status === 'PREVIEW'
        ? 'accent'
        : status === 'PLANNED'
          ? 'info'
          : 'neutral'
  return (
    <span className={`badge badge--${tone}`}>
      {STATUS_LABEL[status]}
    </span>
  )
}

export function CopyButton({ value, label = '复制' }: { value: string; label?: string }) {
  const [done, setDone] = useState(false)
  return (
    <button
      type="button"
      className="btn btn--sm btn--ghost"
      title={`${label}：${value}`}
      onClick={async (e) => {
        e.stopPropagation()
        try {
          await navigator.clipboard.writeText(value)
          setDone(true)
          window.setTimeout(() => setDone(false), 1400)
        } catch {
          /* 剪贴板不可用时不做提示，值本身在界面上可见可选中。 */
        }
      }}
    >
      {done ? <Check size={12} aria-hidden /> : <Copy size={12} aria-hidden />}
      <span className="visually-hidden">
        {label} {value}
      </span>
    </button>
  )
}

/** 后端 ID 的统一呈现：等宽、可复制、可截断。 */
export function IdChip({ value, href }: { value: string; href?: string }) {
  const body = (
    <code className="chip truncate" style={{ maxWidth: 190 }} title={value}>
      {value}
    </code>
  )
  return (
    <span className="row" style={{ gap: 2, flexWrap: 'nowrap' }}>
      {href ? (
        <Link to={href} style={{ display: 'inline-flex', minWidth: 0 }}>
          {body}
        </Link>
      ) : (
        body
      )}
      <CopyButton value={value} label="复制 ID" />
    </span>
  )
}

export function Timestamp({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="muted">—</span>
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return <span className="mono micro">{value}</span>
  return (
    <time dateTime={value} className="micro tabular nowrap" title={value}>
      {d.toLocaleString('zh-CN', { hour12: false })}
    </time>
  )
}

export function DefList({ items }: { items: [ReactNode, ReactNode][] }) {
  return (
    <dl className="defs">
      {items.map(([k, v], i) => (
        <div key={i} style={{ display: 'contents' }}>
          <dt>{k}</dt>
          <dd>{v ?? <span className="muted">—</span>}</dd>
        </div>
      ))}
    </dl>
  )
}

export function CodeBlock({ text, label }: { text: string; label?: string }) {
  return (
    <div className="stack stack--tight">
      {label ? (
        <div className="row row--between">
          <span className="small muted">{label}</span>
          <CopyButton value={text} label="复制内容" />
        </div>
      ) : null}
      <pre className="codeblock" tabIndex={0}>
        {text}
      </pre>
    </div>
  )
}

export function JsonBlock({ value, label }: { value: unknown; label?: string }) {
  return <CodeBlock text={JSON.stringify(value, null, 2)} label={label} />
}

export function Card({
  title,
  hint,
  actions,
  children,
  padded = true,
}: {
  title?: ReactNode
  hint?: ReactNode
  actions?: ReactNode
  children: ReactNode
  padded?: boolean
}) {
  return (
    <section className="card">
      {title ? (
        <div className="card__head">
          <div className="stack stack--tight" style={{ minWidth: 0 }}>
            <div className="card__title">{title}</div>
            {hint ? <div className="card__hint">{hint}</div> : null}
          </div>
          {actions ? <div className="card__actions">{actions}</div> : null}
        </div>
      ) : null}
      <div className={padded ? 'card__body' : ''}>{children}</div>
    </section>
  )
}

export function Kpi({
  label,
  value,
  note,
}: {
  label: string
  value: ReactNode
  note?: ReactNode
}) {
  return (
    <section className="card">
      <div className="card__body">
        <div className="kpi__label">{label}</div>
        <div className="kpi__value">{value}</div>
        {note ? <div className="kpi__note">{note}</div> : null}
      </div>
    </section>
  )
}

export function Bars({
  rows,
}: {
  rows: { label: string; value: number; tone?: string; total: number }[]
}) {
  return (
    <div className="bars">
      {rows.map((r) => {
        const pct = r.total > 0 ? Math.round((r.value / r.total) * 100) : 0
        return (
          <div className="bars__row" key={r.label}>
            <span className="truncate" title={r.label}>
              {r.label}
            </span>
            <span className="bars__track">
              <span className="bars__fill" data-tone={r.tone} style={{ width: `${pct}%` }} />
            </span>
            <span className="bars__value">
              {r.value} · {pct}%
            </span>
          </div>
        )
      })}
    </div>
  )
}

export function ExternalPath({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noreferrer" className="row" style={{ gap: 4 }}>
      {children}
      <ExternalLink size={12} aria-hidden />
    </a>
  )
}
