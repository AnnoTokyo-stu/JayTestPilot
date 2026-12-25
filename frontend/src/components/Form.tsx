/* 表单控件。字段都有标签、必填标记、提示与错误态（V1.0 §4.9）。 */

import { AlertCircle } from 'lucide-react'
import { useId, type ReactNode } from 'react'

interface FieldShellProps {
  label: string
  required?: boolean
  hint?: ReactNode
  error?: string | null
  children: (id: string, invalid: boolean) => ReactNode
}

export function Field({ label, required, hint, error, children }: FieldShellProps) {
  const id = useId()
  const invalid = Boolean(error)
  return (
    <div className="field">
      <label className="field__label" htmlFor={id}>
        {label}
        {required ? (
          <span className="field__req" aria-hidden>
            *
          </span>
        ) : null}
        {required ? <span className="visually-hidden">（必填）</span> : null}
      </label>
      {children(id, invalid)}
      {hint && !error ? <span className="field__hint">{hint}</span> : null}
      {error ? (
        <span className="field__error" role="alert">
          <AlertCircle size={12} aria-hidden style={{ flex: 'none', marginTop: 2 }} />
          {error}
        </span>
      ) : null}
    </div>
  )
}

export function TextField({
  label,
  value,
  onChange,
  required,
  hint,
  error,
  placeholder,
  disabled,
  mono,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  required?: boolean
  hint?: ReactNode
  error?: string | null
  placeholder?: string
  disabled?: boolean
  mono?: boolean
}) {
  return (
    <Field label={label} required={required} hint={hint} error={error}>
      {(id, invalid) => (
        <input
          id={id}
          className="input"
          value={value}
          placeholder={placeholder}
          disabled={disabled}
          aria-invalid={invalid}
          style={mono ? { fontFamily: 'var(--font-mono)' } : undefined}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
    </Field>
  )
}

export function TextAreaField({
  label,
  value,
  onChange,
  required,
  hint,
  error,
  placeholder,
  rows,
  disabled,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  required?: boolean
  hint?: ReactNode
  error?: string | null
  placeholder?: string
  rows?: number
  disabled?: boolean
}) {
  return (
    <Field label={label} required={required} hint={hint} error={error}>
      {(id, invalid) => (
        <textarea
          id={id}
          className="textarea"
          value={value}
          rows={rows}
          placeholder={placeholder}
          disabled={disabled}
          aria-invalid={invalid}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
    </Field>
  )
}

export function SelectField({
  label,
  value,
  onChange,
  options,
  required,
  hint,
  error,
  disabled,
  placeholder,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  options: { value: string; label: string }[]
  required?: boolean
  hint?: ReactNode
  error?: string | null
  disabled?: boolean
  placeholder?: string
}) {
  return (
    <Field label={label} required={required} hint={hint} error={error}>
      {(id, invalid) => (
        <select
          id={id}
          className="select"
          value={value}
          disabled={disabled}
          aria-invalid={invalid}
          onChange={(e) => onChange(e.target.value)}
        >
          {placeholder ? <option value="">{placeholder}</option> : null}
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      )}
    </Field>
  )
}

export function CheckboxField({
  label,
  checked,
  onChange,
  hint,
  disabled,
}: {
  label: string
  checked: boolean
  onChange: (v: boolean) => void
  hint?: ReactNode
  disabled?: boolean
}) {
  return (
    <div className="field">
      <label className="checkbox">
        <input
          type="checkbox"
          checked={checked}
          disabled={disabled}
          onChange={(e) => onChange(e.target.checked)}
        />
        {label}
      </label>
      {hint ? <span className="field__hint">{hint}</span> : null}
    </div>
  )
}

/** JSON 输入：提交前本地解析，错误定位到行，避免把非法 JSON 发给后端。 */
export function JsonField({
  label,
  value,
  onChange,
  required,
  hint,
  error,
  rows = 8,
  placeholder,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  required?: boolean
  hint?: ReactNode
  error?: string | null
  rows?: number
  placeholder?: string
}) {
  const parseError = (() => {
    if (!value.trim()) return null
    try {
      JSON.parse(value)
      return null
    } catch (e) {
      return e instanceof Error ? `JSON 格式错误：${e.message}` : 'JSON 格式错误'
    }
  })()

  return (
    <TextAreaField
      label={label}
      value={value}
      onChange={onChange}
      required={required}
      hint={hint}
      error={error ?? parseError}
      rows={rows}
      placeholder={placeholder}
    />
  )
}

export function parseJsonOr<T>(text: string, fallback: T): T {
  if (!text.trim()) return fallback
  try {
    return JSON.parse(text) as T
  } catch {
    return fallback
  }
}

export function isValidJson(text: string, allowEmpty = true): boolean {
  if (!text.trim()) return allowEmpty
  try {
    JSON.parse(text)
    return true
  } catch {
    return false
  }
}
