/*
 * 共享表格。参考 VibeFather 模板公开说明的"组合检索 + 可选列 + 分页 + 批量操作"模式，
 * 以及 Youlai / Art Design Pro 的 useTable 抽象思路，按本项目需求原创实现。
 *
 * 检索与排序在已加载的数据内进行，分页由调用方决定是客户端还是服务端：
 * 后端列表接口只提供 page / page_size，没有检索与排序参数，界面不隐瞒这一点。
 */

import { useMemo, useState, type ReactNode } from 'react'
import { ArrowDown, ArrowUp, ChevronsUpDown, Columns3, Search } from 'lucide-react'
import { EmptyState, ErrorState, SkeletonRows } from './States'

export interface Column<T> {
  key: string
  header: string
  render: (row: T) => ReactNode
  /** 参与检索与排序时提供的纯文本值。 */
  text?: (row: T) => string
  sortable?: boolean
  /** 默认隐藏，可由列配置打开。 */
  optional?: boolean
  width?: string
  align?: 'left' | 'right'
}

export interface DataTableProps<T> {
  rows: T[]
  columns: Column<T>[]
  rowKey: (row: T) => string
  loading?: boolean
  error?: unknown
  onRetry?: () => void
  /** 顶部检索框占位符；不传则不显示检索。 */
  searchPlaceholder?: string
  /** 工具栏左侧的筛选控件。 */
  filters?: ReactNode
  /** 工具栏右侧的操作。 */
  actions?: ReactNode
  onRowClick?: (row: T) => void
  selectedKey?: string | null
  emptyTitle?: string
  emptyMessage?: ReactNode
  emptyAction?: ReactNode
  /** 服务端分页信息。 */
  pagination?: {
    page: number
    pageSize: number
    total: number
    onPageChange: (page: number) => void
  }
  /** 表格下方的补充说明（如后端缺少检索参数）。 */
  footNote?: ReactNode
}

export function DataTable<T>({
  rows,
  columns,
  rowKey,
  loading,
  error,
  onRetry,
  searchPlaceholder,
  filters,
  actions,
  onRowClick,
  selectedKey,
  emptyTitle,
  emptyMessage,
  emptyAction,
  pagination,
  footNote,
}: DataTableProps<T>) {
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState<{ key: string; dir: 'asc' | 'desc' } | null>(null)
  const [hidden, setHidden] = useState<Set<string>>(
    () => new Set(columns.filter((c) => c.optional).map((c) => c.key)),
  )
  const [colsOpen, setColsOpen] = useState(false)

  const visible = columns.filter((c) => !hidden.has(c.key))

  const shaped = useMemo(() => {
    let out = rows
    const q = query.trim().toLowerCase()
    if (q) {
      out = out.filter((row) =>
        columns.some((c) => (c.text ? c.text(row).toLowerCase().includes(q) : false)),
      )
    }
    if (sort) {
      const col = columns.find((c) => c.key === sort.key)
      if (col?.text) {
        const dir = sort.dir === 'asc' ? 1 : -1
        out = [...out].sort((a, b) =>
          col.text!(a).localeCompare(col.text!(b), 'zh-Hans-CN', { numeric: true }) * dir,
        )
      }
    }
    return out
  }, [rows, columns, query, sort])

  function toggleSort(key: string) {
    setSort((prev) => {
      if (prev?.key !== key) return { key, dir: 'asc' }
      if (prev.dir === 'asc') return { key, dir: 'desc' }
      return null
    })
  }

  const showToolbar = Boolean(searchPlaceholder || filters || actions || columns.some((c) => c.optional))
  const pageCount = pagination ? Math.max(1, Math.ceil(pagination.total / pagination.pageSize)) : 1

  return (
    <div className="table-wrap">
      {showToolbar ? (
        <div className="table__toolbar">
          {searchPlaceholder ? (
            <div className="table__search">
              <span className="table__search-icon" aria-hidden>
                <Search size={14} />
              </span>
              <input
                className="input"
                type="search"
                value={query}
                placeholder={searchPlaceholder}
                aria-label={searchPlaceholder}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>
          ) : null}
          {filters}
          <div className="row" style={{ marginLeft: 'auto', gap: 'var(--sp-2)' }}>
            {actions}
            {columns.some((c) => c.optional) ? (
              <div className="table__cols">
                <button
                  type="button"
                  className="btn btn--sm"
                  aria-expanded={colsOpen}
                  onClick={() => setColsOpen((v) => !v)}
                >
                  <Columns3 size={13} aria-hidden /> 列
                </button>
                {colsOpen ? (
                  <div className="table__cols-menu" role="group" aria-label="显示的列">
                    {columns.map((c) => (
                      <label key={c.key}>
                        <input
                          type="checkbox"
                          checked={!hidden.has(c.key)}
                          onChange={(e) => {
                            setHidden((prev) => {
                              const next = new Set(prev)
                              if (e.target.checked) next.delete(c.key)
                              else next.add(c.key)
                              return next
                            })
                          }}
                        />
                        {c.header}
                      </label>
                    ))}
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        </div>
      ) : null}

      {error ? (
        <ErrorState error={error} onRetry={onRetry} />
      ) : loading ? (
        <SkeletonRows rows={5} />
      ) : shaped.length === 0 ? (
        <EmptyState
          title={emptyTitle ?? (query ? '没有匹配的记录' : '暂无数据')}
          message={
            query ? (
              <>
                检索词 <code>{query}</code> 在已加载的 {rows.length} 条记录中没有匹配。
              </>
            ) : (
              emptyMessage
            )
          }
          action={
            query ? (
              <button type="button" className="btn btn--sm" onClick={() => setQuery('')}>
                清除检索
              </button>
            ) : (
              emptyAction
            )
          }
        />
      ) : (
        <table className="table">
          <thead>
            <tr>
              {visible.map((c) => (
                <th
                  key={c.key}
                  style={{
                    width: c.width,
                    textAlign: c.align === 'right' ? 'right' : undefined,
                  }}
                  aria-sort={
                    sort?.key === c.key
                      ? sort.dir === 'asc'
                        ? 'ascending'
                        : 'descending'
                      : undefined
                  }
                >
                  {c.sortable && c.text ? (
                    <button type="button" className="table__sort" onClick={() => toggleSort(c.key)}>
                      {c.header}
                      {sort?.key === c.key ? (
                        sort.dir === 'asc' ? (
                          <ArrowUp size={12} aria-hidden />
                        ) : (
                          <ArrowDown size={12} aria-hidden />
                        )
                      ) : (
                        <ChevronsUpDown size={12} aria-hidden style={{ opacity: 0.5 }} />
                      )}
                    </button>
                  ) : (
                    c.header
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shaped.map((row) => {
              const key = rowKey(row)
              const clickable = Boolean(onRowClick)
              return (
                <tr
                  key={key}
                  data-selected={selectedKey === key}
                  onClick={clickable ? () => onRowClick!(row) : undefined}
                  onKeyDown={
                    clickable
                      ? (e) => {
                          if (e.target !== e.currentTarget) return
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault()
                            onRowClick!(row)
                          }
                        }
                      : undefined
                  }
                  tabIndex={clickable ? 0 : undefined}
                  style={clickable ? { cursor: 'pointer' } : undefined}
                >
                  {visible.map((c) => (
                    <td
                      key={c.key}
                      style={{ textAlign: c.align === 'right' ? 'right' : undefined }}
                    >
                      {c.render(row)}
                    </td>
                  ))}
                </tr>
              )
            })}
          </tbody>
        </table>
      )}

      {(pagination || footNote || (!error && !loading && shaped.length > 0)) && (
        <div className="table__foot">
          <span>
            {pagination
              ? `第 ${pagination.page} / ${pageCount} 页，共 ${pagination.total} 条`
              : `共 ${shaped.length} 条`}
            {footNote ? <> · {footNote}</> : null}
          </span>
          {pagination && pageCount > 1 ? (
            <span className="row" style={{ gap: 'var(--sp-2)' }}>
              <button
                type="button"
                className="btn btn--sm"
                disabled={pagination.page <= 1}
                onClick={() => pagination.onPageChange(pagination.page - 1)}
              >
                上一页
              </button>
              <button
                type="button"
                className="btn btn--sm"
                disabled={pagination.page >= pageCount}
                onClick={() => pagination.onPageChange(pagination.page + 1)}
              >
                下一页
              </button>
            </span>
          ) : null}
        </div>
      )}
    </div>
  )
}
