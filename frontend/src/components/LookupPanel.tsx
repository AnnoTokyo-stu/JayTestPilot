/*
 * 按 ID 查询面板：用于后端没有列表接口的资产。
 * 真实可用范围：输入或粘贴 ID 即查询后端；本次会话内查过的 ID 作为书签列出。
 */

import { useState, type ReactNode } from 'react'
import { History, Search, X } from 'lucide-react'
import { useRecentIds } from '../app/recent'
import { Card } from './Primitives'

export function LookupPanel({
  kind,
  projectId,
  label,
  placeholder,
  hint,
  activeId,
  onPick,
  children,
}: {
  /** useRecentIds 的分桶键。 */
  kind: string
  projectId: string | null
  label: string
  placeholder: string
  hint?: ReactNode
  activeId: string | null
  onPick: (id: string) => void
  /** 新建入口等额外操作。 */
  children?: ReactNode
}) {
  const [draft, setDraft] = useState('')
  const { ids, forget, clear } = useRecentIds(kind, projectId)

  return (
    <Card title={label} hint={hint} actions={children}>
      <form
        className="row"
        style={{ gap: 'var(--sp-2)', alignItems: 'flex-end' }}
        onSubmit={(e) => {
          e.preventDefault()
          const id = draft.trim()
          if (id) {
            onPick(id)
            setDraft('')
          }
        }}
      >
        <div className="field" style={{ flex: '1 1 280px' }}>
          <label className="field__label" htmlFor={`lookup-${kind}`}>
            按 ID 查询
          </label>
          <input
            id={`lookup-${kind}`}
            className="input"
            value={draft}
            placeholder={placeholder}
            style={{ fontFamily: 'var(--font-mono)' }}
            onChange={(e) => setDraft(e.target.value)}
          />
        </div>
        <button type="submit" className="btn btn--sm btn--primary" disabled={!draft.trim()}>
          <Search size={13} aria-hidden /> 查询
        </button>
      </form>

      {ids.length > 0 ? (
        <div className="stack stack--tight" style={{ marginTop: 'var(--sp-4)' }}>
          <div className="row row--between">
            <span className="muted micro row" style={{ gap: 4 }}>
              <History size={12} aria-hidden /> 本次会话查看过
            </span>
            <button type="button" className="btn btn--sm btn--ghost" onClick={clear}>
              清空
            </button>
          </div>
          <div className="row" style={{ gap: 'var(--sp-2)' }}>
            {ids.map((id) => (
              <span
                key={id}
                className="row"
                style={{ gap: 0, flexWrap: 'nowrap' }}
              >
                <button
                  type="button"
                  className="btn btn--sm"
                  data-active={id === activeId}
                  style={
                    id === activeId
                      ? {
                          borderColor: 'var(--accent-primary)',
                          color: 'var(--accent-primary)',
                          background: 'var(--accent-soft)',
                        }
                      : undefined
                  }
                  onClick={() => onPick(id)}
                  title={id}
                >
                  <code style={{ fontSize: 'var(--fs-micro)' }}>{id}</code>
                </button>
                <button
                  type="button"
                  className="btn btn--sm btn--ghost"
                  style={{ paddingInline: 4 }}
                  onClick={() => forget(id)}
                  aria-label={`移除书签 ${id}`}
                >
                  <X size={11} aria-hidden />
                </button>
              </span>
            ))}
          </div>
        </div>
      ) : null}
    </Card>
  )
}
