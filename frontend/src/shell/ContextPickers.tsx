/*
 * 项目与环境上下文选择器。切换项目会清空环境选择，避免跨项目引用触发
 * 403 PROJECT_SCOPE_MISMATCH。所有需要项目作用域的页面都从这里取上下文。
 */

import { useEffect, useMemo, useRef, useState } from 'react'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { Check, ChevronDown, FolderKanban, Server } from 'lucide-react'
import { environments, projects } from '../api/services'
import { errorText } from '../api/client'
import { useUi } from '../app/store'
import type { Project } from '../api/types'

/** 后端 `GET /projects` 的 page_size 上限是 200；按页取，用户可继续往后翻。 */
const PROJECT_PAGE_SIZE = 200

export function useProjectsQuery() {
  return useQuery({
    queryKey: ['projects', PROJECT_PAGE_SIZE],
    queryFn: () => projects.list(1, PROJECT_PAGE_SIZE),
    staleTime: 30_000,
  })
}

/** 选择器用的分页查询：一页一页往后取，不再把范围截在首页。 */
function useProjectPages() {
  return useInfiniteQuery({
    queryKey: ['projects-paged', PROJECT_PAGE_SIZE],
    initialPageParam: 1,
    queryFn: ({ pageParam }) => projects.list(pageParam, PROJECT_PAGE_SIZE),
    getNextPageParam: (last, all) => {
      const loaded = all.reduce((n, p) => n + p.items.length, 0)
      return loaded < last.total ? all.length + 1 : undefined
    },
    staleTime: 30_000,
  })
}

/** 当前选中的项目可能不在已加载的页里，用详情接口解析出名称。 */
function useProjectDetail(projectId: string | null, known: boolean) {
  return useQuery({
    queryKey: ['project', projectId],
    queryFn: () => projects.get(projectId!),
    enabled: Boolean(projectId) && !known,
    staleTime: 30_000,
    retry: false,
  })
}

export function useEnvironmentsQuery(projectId: string | null) {
  return useQuery({
    queryKey: ['environments', projectId],
    queryFn: () => environments.list(projectId!, 1, 100),
    enabled: Boolean(projectId),
    staleTime: 30_000,
  })
}

function useDismiss(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    function onDown(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) close()
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') close()
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open, close])
  return ref
}

export function ProjectPicker() {
  const { projectId, setProject } = useUi()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const ref = useDismiss(open, () => setOpen(false))
  const pages = useProjectPages()

  const loaded = useMemo<Project[]>(
    () => (pages.data?.pages ?? []).flatMap((p) => p.items),
    [pages.data],
  )
  const total = pages.data?.pages[0]?.total ?? 0
  const known = loaded.some((p) => p.id === projectId)
  const detail = useProjectDetail(projectId, known)
  const current = loaded.find((p) => p.id === projectId) ?? detail.data

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return loaded
    return loaded.filter(
      (p) => p.name.toLowerCase().includes(q) || p.id.toLowerCase().includes(q),
    )
  }, [loaded, query])

  // 选中项目不在已加载页里时，把详情接口解析到的项目并入候选，便于确认与取消。
  const extra = !known && detail.data ? detail.data : null
  // 输入的是一个完整项目 ID 且当前页里没有，直接给出「用 ID 建立上下文」入口。
  const typed = query.trim()
  const idJump =
    typed.startsWith('proj_') && typed !== projectId && !loaded.some((p) => p.id === typed)
      ? typed
      : null

  return (
    <div className="ctxpicker" ref={ref}>
      <button
        type="button"
        className="ctxpicker__btn"
        data-empty={!projectId}
        aria-expanded={open}
        aria-haspopup="listbox"
        onClick={() => setOpen((v) => !v)}
      >
        <FolderKanban size={15} aria-hidden style={{ flex: 'none' }} />
        <span className="ctxpicker__labels">
          <span className="ctxpicker__kind">项目</span>
          <span className="ctxpicker__value">
            {current ? current.name : projectId ? projectId : '未选择'}
          </span>
        </span>
        <ChevronDown size={14} aria-hidden style={{ flex: 'none', marginLeft: 'auto' }} />
      </button>

      {open ? (
        <div className="ctxpicker__panel">
          <div className="ctxpicker__search">
            <input
              className="input"
              type="search"
              autoFocus
              value={query}
              placeholder="按名称或 ID 过滤，或粘贴 proj_… 直达"
              aria-label="过滤项目"
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <div className="ctxpicker__list" role="listbox" aria-label="项目列表">
            {pages.error ? (
              <div className="small" style={{ padding: 'var(--sp-3)', color: 'var(--status-danger)' }}>
                {errorText(pages.error)}
              </div>
            ) : pages.isPending ? (
              <div className="small muted" style={{ padding: 'var(--sp-3)' }}>
                正在加载项目…
              </div>
            ) : filtered.length === 0 && !extra ? (
              <div className="small muted" style={{ padding: 'var(--sp-3)' }}>
                已加载范围内没有匹配的项目
                {pages.hasNextPage ? '，可继续加载后面的页。' : '。'}
              </div>
            ) : (
              <>
                {extra ? (
                  <ProjectOption
                    project={extra}
                    selected
                    suffix="当前选择"
                    onPick={() => setOpen(false)}
                  />
                ) : null}
                {filtered.map((p) => (
                  <ProjectOption
                    key={p.id}
                    project={p}
                    selected={p.id === projectId}
                    onPick={() => {
                      setProject(p.id)
                      setOpen(false)
                      setQuery('')
                    }}
                  />
                ))}
              </>
            )}
            {idJump ? (
              <div style={{ padding: 'var(--sp-2) var(--sp-3)' }}>
                <button
                  type="button"
                  className="btn btn--sm"
                  onClick={() => {
                    setProject(idJump)
                    setOpen(false)
                    setQuery('')
                  }}
                >
                  直接用 ID 建立上下文
                </button>
                <p className="micro muted" style={{ marginTop: 'var(--sp-2)' }}>
                  本轮刚建的项目可能还不在已加载页里；选中后顶部会用详情接口显示它的名称。
                </p>
              </div>
            ) : null}
            {pages.hasNextPage ? (
              <div style={{ padding: 'var(--sp-2) var(--sp-3)' }}>
                <button
                  type="button"
                  className="btn btn--sm"
                  disabled={pages.isFetchingNextPage}
                  onClick={() => void pages.fetchNextPage()}
                >
                  {pages.isFetchingNextPage
                    ? '加载中…'
                    : `加载后面 ${Math.min(PROJECT_PAGE_SIZE, total - loaded.length)} 个`}
                </button>
              </div>
            ) : null}
          </div>
          <div className="ctxpicker__foot">
            已加载 {loaded.length} / {total} 个项目，按名称筛选已加载的项目。
          </div>
        </div>
      ) : null}
    </div>
  )
}

function ProjectOption({
  project,
  selected,
  suffix,
  onPick,
}: {
  project: Project
  selected: boolean
  suffix?: string
  onPick: () => void
}) {
  return (
    <button
      type="button"
      role="option"
      aria-selected={selected}
      className="ctxpicker__item"
      onClick={onPick}
    >
      {selected ? (
        <Check size={13} aria-hidden style={{ flex: 'none' }} />
      ) : (
        <span style={{ width: 13, flex: 'none' }} aria-hidden />
      )}
      <span className="truncate" style={{ flex: 1 }}>
        {project.name}
        {suffix ? <span className="muted micro"> · {suffix}</span> : null}
      </span>
      <code className="chip truncate" style={{ maxWidth: 130 }}>
        {project.id}
      </code>
    </button>
  )
}

export function EnvironmentPicker() {
  const { projectId, environmentId, setEnvironment } = useUi()
  const [open, setOpen] = useState(false)
  const ref = useDismiss(open, () => setOpen(false))
  const { data, isPending, error } = useEnvironmentsQuery(projectId)

  const current = data?.items.find((e) => e.id === environmentId)
  const disabled = !projectId

  return (
    <div className="ctxpicker" ref={ref}>
      <button
        type="button"
        className="ctxpicker__btn"
        data-empty={!environmentId && !disabled}
        aria-expanded={open}
        aria-haspopup="listbox"
        disabled={disabled}
        title={disabled ? '先选择项目' : undefined}
        onClick={() => setOpen((v) => !v)}
      >
        <Server size={15} aria-hidden style={{ flex: 'none' }} />
        <span className="ctxpicker__labels">
          <span className="ctxpicker__kind">环境</span>
          <span className="ctxpicker__value">
            {disabled ? '先选项目' : current ? current.name : '未选择'}
          </span>
        </span>
        <ChevronDown size={14} aria-hidden style={{ flex: 'none', marginLeft: 'auto' }} />
      </button>

      {open && !disabled ? (
        <div className="ctxpicker__panel">
          <div className="ctxpicker__list" role="listbox" aria-label="环境列表">
            {error ? (
              <div className="small" style={{ padding: 'var(--sp-3)', color: 'var(--status-danger)' }}>
                {errorText(error)}
              </div>
            ) : isPending ? (
              <div className="small muted" style={{ padding: 'var(--sp-3)' }}>
                正在加载环境…
              </div>
            ) : (data?.items.length ?? 0) === 0 ? (
              <div className="small muted" style={{ padding: 'var(--sp-3)' }}>
                该项目下还没有环境。可在「项目与环境」页新建。
              </div>
            ) : (
              data!.items.map((e) => (
                <button
                  key={e.id}
                  type="button"
                  role="option"
                  aria-selected={e.id === environmentId}
                  className="ctxpicker__item"
                  onClick={() => {
                    setEnvironment(e.id)
                    setOpen(false)
                  }}
                >
                  {e.id === environmentId ? (
                    <Check size={13} aria-hidden style={{ flex: 'none' }} />
                  ) : (
                    <span style={{ width: 13, flex: 'none' }} aria-hidden />
                  )}
                  <span className="stack" style={{ flex: 1, gap: 0, minWidth: 0 }}>
                    <span className="truncate">{e.name}</span>
                    <span className="muted micro truncate mono">{e.base_url}</span>
                  </span>
                  <span className="row" style={{ gap: 4, flexWrap: 'nowrap' }}>
                    <span className="chip">v{e.version}</span>
                    {!e.enabled ? <span className="badge">停用</span> : null}
                    {e.allow_dynamic_actions ? (
                      <span className="badge badge--warning" title="允许写操作">
                        写
                      </span>
                    ) : null}
                  </span>
                </button>
              ))
            )}
          </div>
          <div className="ctxpicker__foot">
            切换环境只影响新建任务，已创建任务保留自己的环境快照。
          </div>
        </div>
      ) : null}
    </div>
  )
}
