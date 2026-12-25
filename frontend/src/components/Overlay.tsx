/*
 * 覆盖层基座：抽屉与模态共用焦点管理。
 * 要求（V1.0 §4.9）：焦点进入覆盖层并被约束、Esc 关闭最上层、关闭后焦点归还触发元素、
 * 背景点击关闭。破坏性操作由调用方额外确认。
 */

import type { ReactNode } from 'react'
import { useOverlayFocus } from './useOverlayFocus'
import { X } from 'lucide-react'

export interface OverlayProps {
  open: boolean
  onClose: () => void
  title: string
  subtitle?: ReactNode
  children: ReactNode
  footer?: ReactNode
  /** 抽屉宽度，默认 620px。 */
  width?: string
}

export function Drawer({
  open,
  onClose,
  title,
  subtitle,
  children,
  footer,
  width,
}: OverlayProps) {
  const { ref, onKeyDown } = useOverlayFocus(open, onClose)
  if (!open) return null

  return (
    <>
      <div className="overlay" style={{ zIndex: 'var(--z-drawer)' }} onClick={onClose} />
      <div
        ref={ref}
        className="drawer"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        onKeyDown={onKeyDown}
        style={width ? { width } : undefined}
      >
        <div className="drawer__head">
          <div className="stack stack--tight" style={{ minWidth: 0 }}>
            <h3>{title}</h3>
            {subtitle ? <div className="muted small">{subtitle}</div> : null}
          </div>
          <button type="button" className="btn btn--icon" onClick={onClose} aria-label="关闭抽屉">
            <X size={16} aria-hidden />
          </button>
        </div>
        <div className="drawer__body">{children}</div>
        {footer ? <div className="drawer__foot">{footer}</div> : null}
      </div>
    </>
  )
}

export function Modal({ open, onClose, title, subtitle, children, footer, width }: OverlayProps) {
  const { ref, onKeyDown } = useOverlayFocus(open, onClose)
  if (!open) return null

  return (
    <>
      <div className="overlay" style={{ zIndex: 'var(--z-dialog)' }} onClick={onClose} />
      <div className="dialog-wrap" onClick={onClose}>
        <div
          ref={ref}
          className="dialog"
          role="dialog"
          aria-modal="true"
          aria-label={title}
          tabIndex={-1}
          onKeyDown={onKeyDown}
          onClick={(e) => e.stopPropagation()}
          style={width ? { width } : undefined}
        >
          <div className="dialog__head">
            <div className="stack stack--tight" style={{ minWidth: 0 }}>
              <h3>{title}</h3>
              {subtitle ? <div className="muted small">{subtitle}</div> : null}
            </div>
            <button type="button" className="btn btn--icon" onClick={onClose} aria-label="关闭对话框">
              <X size={16} aria-hidden />
            </button>
          </div>
          <div className="dialog__body">{children}</div>
          {footer ? <div className="dialog__foot">{footer}</div> : null}
        </div>
      </div>
    </>
  )
}
