/* Toast 提示。入场 6px 上移、默认约 4s（参考模板公开 DESIGN.md 的交互时序），悬停或聚焦时暂停。 */

import { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react'

type ToastKind = 'success' | 'error' | 'info'

interface ToastItem {
  id: number
  kind: ToastKind
  text: string
}

interface ToastApi {
  push: (kind: ToastKind, text: string) => void
  success: (text: string) => void
  error: (text: string) => void
  info: (text: string) => void
}

const ToastContext = createContext<ToastApi | null>(null)

const ICONS = {
  success: CheckCircle2,
  error: AlertCircle,
  info: Info,
} as const

const LIFETIME_MS = 4200

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([])
  const nextId = useRef(1)
  const timers = useRef(new Map<number, number>())

  const dismiss = useCallback((id: number) => {
    const t = timers.current.get(id)
    if (t) window.clearTimeout(t)
    timers.current.delete(id)
    setItems((prev) => prev.filter((i) => i.id !== id))
  }, [])

  const arm = useCallback(
    (id: number) => {
      const t = window.setTimeout(() => dismiss(id), LIFETIME_MS)
      timers.current.set(id, t)
    },
    [dismiss],
  )

  const push = useCallback(
    (kind: ToastKind, text: string) => {
      const id = nextId.current++
      setItems((prev) => [...prev, { id, kind, text }])
      arm(id)
    },
    [arm],
  )

  const api = useMemo<ToastApi>(
    () => ({
      push,
      success: (t) => push('success', t),
      error: (t) => push('error', t),
      info: (t) => push('info', t),
    }),
    [push],
  )

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="toasts" role="region" aria-label="通知提示">
        {items.map((item) => {
          const Icon = ICONS[item.kind]
          return (
            <div
              key={item.id}
              className={`toast toast--${item.kind}`}
              role={item.kind === 'error' ? 'alert' : 'status'}
              aria-live={item.kind === 'error' ? 'assertive' : 'polite'}
              onMouseEnter={() => {
                const t = timers.current.get(item.id)
                if (t) window.clearTimeout(t)
              }}
              onMouseLeave={() => arm(item.id)}
              onFocus={() => {
                const t = timers.current.get(item.id)
                if (t) window.clearTimeout(t)
              }}
              onBlur={() => arm(item.id)}
            >
              <span aria-hidden style={{ display: 'flex', marginTop: 2, flex: 'none' }}>
                <Icon size={14} />
              </span>
              <span className="toast__text">{item.text}</span>
              <button
                type="button"
                className="btn btn--icon btn--sm"
                style={{ width: 24, minHeight: 24, flex: 'none' }}
                onClick={() => dismiss(item.id)}
                aria-label="关闭提示"
              >
                <X size={13} aria-hidden />
              </button>
            </div>
          )
        })}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext)
  if (!ctx) throw new Error('useToast 必须在 ToastProvider 内使用')
  return ctx
}
