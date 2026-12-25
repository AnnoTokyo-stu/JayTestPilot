/*
 * 全局搜索。后端没有全文检索接口，所以本面板只做三件真实可用的事：
 *   1. 在模块注册表内跳转页面；
 *   2. 按已加载的项目名称或 ID 切换项目上下文；
 *   3. 识别粘贴进来的ID 前缀，直接跳到对应详情页（详情接口按 ID 查询都存在）。
 * 面板底部明确说明不做跨资产全文检索，不用假结果充当连通性。
 */

import { useOverlayFocus } from '../components/useOverlayFocus'
import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { CornerDownLeft, FolderKanban, Hash, Search } from 'lucide-react'
import { useAccessSession } from '../api/access'
import { MODULES, STATUS_LABEL, visibleModule } from '../app/modules'
import { useUi } from '../app/store'
import { useProjectsQuery } from './ContextPickers'

interface Hit {
  id: string
  group: string
  title: string
  meta: string
  run: () => void
}

/** ID 前缀 → 目的地。前缀取自实测返回值。 */
const ID_ROUTES: { prefix: string; label: string; to: (id: string) => string }[] = [
  { prefix: 'proj_', label: '项目', to: (id) => `/projects?project=${id}` },
  { prefix: 'env_', label: '环境', to: (id) => `/projects?environment=${id}` },
  { prefix: 'task_', label: '执行任务', to: (id) => `/exec/tasks?task=${id}` },
  { prefix: 'run_', label: '运行详情', to: (id) => `/exec/runs/${id}` },
  { prefix: 'spec_', label: 'API 规格', to: (id) => `/api/specs?spec=${id}` },
  { prefix: 'apiop_', label: 'API 操作资产', to: (id) => `/api/dependencies?node=${id}` },
  { prefix: 'apidep_', label: 'API 依赖候选', to: (id) => `/api/dependencies?edge=${id}` },
  { prefix: 'flow_', label: 'API 业务流', to: (id) => `/api/flows?flow=${id}` },
  { prefix: 'pre_', label: 'API 预检', to: (id) => `/api/flows?preflight=${id}` },
  { prefix: 'fixv_', label: '公共 Fixture 版本', to: (id) => `/api/fixtures?fixture=${id}` },
  { prefix: 'doc_', label: 'PRD 文档', to: (id) => `/design/documents?document=${id}` },
  { prefix: 'casev_', label: '用例版本', to: (id) => `/design/cases?case=${id}` },
  { prefix: 'case_', label: '用例', to: (id) => `/design/cases?case=${id}` },
  { prefix: 'suite_', label: '测试套件', to: (id) => `/manage/suites?suite=${id}` },
  { prefix: 'plan_', label: '测试计划', to: (id) => `/manage/plans?plan=${id}` },
]

/** `web_` 前缀同时用于 Page Snapshot 与 Web 脚本，两个目的地都给出。 */
const AMBIGUOUS_WEB = [
  { label: 'Page Snapshot', to: (id: string) => `/web/snapshots?snapshot=${id}` },
  { label: 'Web 脚本', to: (id: string) => `/web/scripts?script=${id}` },
]

/**
 * 由 AppShell 条件挂载：关闭即卸载，重新打开时查询与光标自然回到初始状态，
 * 不需要用 effect 同步状态。
 */
export function SearchPalette({ onClose }: { onClose: () => void }) {
  const { ref, onKeyDown } = useOverlayFocus(true, onClose)
  const [query, setQuery] = useState('')
  const [cursor, setCursor] = useState(0)
  const navigate = useNavigate()
  const { setProject } = useUi()
  const { data: projectPage } = useProjectsQuery()
  const role = useAccessSession().data?.role

  const hits = useMemo<Hit[]>(() => {
    const q = query.trim()
    const lower = q.toLowerCase()
    const out: Hit[] = []

    // 1) ID 直达
    if (q.includes('_')) {
      if (q.startsWith('web_')) {
        for (const dest of AMBIGUOUS_WEB) {
          out.push({
            id: `id-web-${dest.label}`,
            group: '按 ID 直达',
            title: `${dest.label}：${q}`,
            meta: 'web_ 前缀两种资产都可能',
            run: () => navigate(dest.to(q)),
          })
        }
      }
      for (const r of ID_ROUTES) {
        if (q.startsWith(r.prefix)) {
          out.push({
            id: `id-${r.prefix}`,
            group: '按 ID 直达',
            title: `${r.label}：${q}`,
            meta: r.prefix,
            run: () => navigate(r.to(q)),
          })
        }
      }
    }

    // 2) 项目切换
    if (lower) {
      for (const p of projectPage?.items ?? []) {
        if (p.name.toLowerCase().includes(lower) || p.id.toLowerCase().includes(lower)) {
          out.push({
            id: `proj-${p.id}`,
            group: '切换项目',
            title: p.name,
            meta: p.id,
            run: () => {
              setProject(p.id)
              navigate('/projects')
            },
          })
        }
        if (out.filter((h) => h.group === '切换项目').length >= 6) break
      }
    }

    // 3) 模块跳转
    for (const m of MODULES) {
      if (!visibleModule(m, role)) continue
      const hay = `${m.title} ${m.route} ${m.description}`.toLowerCase()
      if (!lower || hay.includes(lower)) {
        out.push({
          id: `mod-${m.id}`,
          group: '页面',
          title: m.title,
          meta: m.status === 'ACTIVE' ? m.route : `${STATUS_LABEL[m.status]} · ${m.route}`,
          run: () => navigate(m.route),
        })
      }
      if (out.filter((h) => h.group === '页面').length >= 10) break
    }

    if (q) out.push({
      id: 'help-query', group: '使用帮助', title: '在帮助中搜索「' + q + '」',
      meta: '操作指南', run: () => navigate('/help?' + new URLSearchParams({ q })),
    })
    return out
  }, [query, projectPage, navigate, setProject, role])

  // 结果变少时读取处夹紧，不用 effect 回写 state。
  const active = Math.min(cursor, Math.max(0, hits.length - 1))

  useEffect(() => {
    ref.current?.querySelector('[data-active="true"]')?.scrollIntoView({ block: 'nearest' })
  }, [active, query, ref])

  function activate(hit: Hit | undefined) {
    if (!hit) return
    hit.run()
    onClose()
  }

  const groups = [...new Set(hits.map((h) => h.group))]
  let flat = -1

  return (
    <>
      <div className="overlay" style={{ zIndex: 'var(--z-dialog)' }} onClick={onClose} />
      <div className="palette" onClick={onClose}>
        <div
          className="palette__panel"
          ref={ref}
          onKeyDown={onKeyDown}
          role="dialog"
          aria-modal="true"
          aria-label="全局搜索"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="palette__inputrow">
            <Search size={18} aria-hidden style={{ color: 'var(--text-secondary)' }} />
            <input
              className="palette__input"
              value={query}
              placeholder="搜索页面、项目，或粘贴ID（task_… / run_… / proj_…）"
              aria-label="搜索页面、项目或ID"
              onChange={(e) => { setQuery(e.target.value); setCursor(0) }}
              onKeyDown={(e) => {
                if (e.nativeEvent.isComposing) { e.stopPropagation(); return }
                if (e.key === 'ArrowDown') {
                  e.preventDefault()
                  setCursor(Math.min(active + 1, hits.length - 1))
                } else if (e.key === 'ArrowUp') {
                  e.preventDefault()
                  setCursor(Math.max(active - 1, 0))
                } else if (e.key === 'Enter') {
                  e.preventDefault()
                  activate(hits[active])
                }
              }}
            />
          </div>

          <div className="palette__results">
            {hits.length === 0 ? (
              <div className="small muted" style={{ padding: 'var(--sp-5)', textAlign: 'center' }}>
                没有匹配项。可输入页面名称，或粘贴完整的ID。
              </div>
            ) : (
              groups.map((g) => (
                <div key={g}>
                  <div className="palette__sectionhead">{g}</div>
                  {hits
                    .filter((h) => h.group === g)
                    .map((h) => {
                      flat += 1
                      const idx = flat
                      return (
                        <button
                          key={h.id}
                          type="button"
                          className="palette__item"
                          data-active={idx === active}
                          onMouseEnter={() => setCursor(idx)}
                          onClick={() => activate(h)}
                        >
                          {g === '切换项目' ? (
                            <FolderKanban size={14} aria-hidden style={{ flex: 'none' }} />
                          ) : g === '按 ID 直达' ? (
                            <Hash size={14} aria-hidden style={{ flex: 'none' }} />
                          ) : (
                            <CornerDownLeft size={14} aria-hidden style={{ flex: 'none' }} />
                          )}
                          <span className="truncate">{h.title}</span>
                          <span className="palette__itemmeta mono truncate">{h.meta}</span>
                        </button>
                      )
                    })}
                </div>
              ))
            )}
          </div>

          <div className="palette__foot">
            ↑↓ 选择 · Enter 打开 · Esc 关闭
          </div>
        </div>
      </div>
    </>
  )
}
