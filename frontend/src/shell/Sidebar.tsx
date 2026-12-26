/* 侧栏导航。导航项与路由、开放状态同源于模块注册表（V1.0 §3.4）。 */

import { useOverlayFocus } from '../components/useOverlayFocus'
import { useUi } from '../app/store'
import { NavLink, useLocation } from 'react-router-dom'
import {
  Boxes,
  ChevronDown,
  ChevronRight,
  ClipboardList,
  FileText,
  FolderKanban,
  Gauge,
  LayoutDashboard,
  MousePointerClick,
  Network,
  Play,
  Settings,
  Sparkles,
  X,
} from 'lucide-react'
import type { ComponentType } from 'react'
import { useAccessSession } from '../api/access'
import { MODULE_GROUPS, modulesOfGroup } from '../app/modules'

const ICONS: Record<string, ComponentType<{ size?: number }>> = {
  LayoutDashboard,
  FolderKanban,
  Gauge,
  FileText,
  Network,
  MousePointerClick,
  ClipboardList,
  Play,
  Sparkles,
  Boxes,
  Settings,
}

export function Sidebar({
  collapsed,
  collapsedGroups,
  onToggleGroup,
  onNavigate,
  narrow,
}: {
  collapsed: boolean
  collapsedGroups: Set<string>
  onToggleGroup: (id: string) => void
  onNavigate: () => void
  narrow: boolean
}) {
  const { toggleSidebar } = useUi()
  const { pathname } = useLocation()
  const focus = useOverlayFocus<HTMLElement>(narrow, onNavigate)
  const role = useAccessSession().data?.role
  if (collapsed && !narrow) {
    return (
      <nav className="nav" aria-label="主导航（已折叠）">
        <div className="nav__collapsed">
          {MODULE_GROUPS.map((g) => {
            const items = modulesOfGroup(g.id, role)
            if (!items.length) return null
            const Icon = ICONS[g.icon] ?? Boxes
            return (
              <button
                key={g.id}
                type="button"
                data-active={items.some(item => item.route === pathname)}
                title={g.title}
                aria-label={g.title}
                onClick={() => {
                  if (collapsedGroups.has(g.id)) onToggleGroup(g.id)
                  toggleSidebar()
                  requestAnimationFrame(() => {
                    const header = document.getElementById('nav-group-' + g.id)
                    header?.focus()
                    header?.scrollIntoView({ block: 'center' })
                  })
                }}
              >
                <Icon size={18} />
              </button>
            )
          })}
        </div>
      </nav>
    )
  }

  return (
    <nav className="nav" aria-label="主导航" {...(narrow ? focus : {})}>
      {narrow ? (
        <div className="nav__mobilehead">
          <strong className="small">导航</strong>
          <button type="button" className="btn btn--icon" onClick={onNavigate} aria-label="关闭导航">
            <X size={16} aria-hidden />
          </button>
        </div>
      ) : null}

      {MODULE_GROUPS.map((group) => {
        const mods = modulesOfGroup(group.id, role)
        if (mods.length === 0) return null
        const Icon = ICONS[group.icon] ?? Boxes
        const isCollapsed = collapsedGroups.has(group.id)

        return (
          <div className="nav__group" key={group.id}>
            <button
              type="button"
              className="nav__grouphead"
              id={'nav-group-' + group.id}
              aria-expanded={!isCollapsed}
              onClick={() => onToggleGroup(group.id)}
            >
              <Icon size={14} />
              {group.title}
              {isCollapsed ? <ChevronRight size={13} /> : <ChevronDown size={13} />}
            </button>

            {!isCollapsed
              ? mods.map((m) => (
                  <NavLink
                    key={m.id}
                    to={m.route}
                    className="nav__item"
                    end={m.route === '/'}
                    onClick={onNavigate}
                    title={m.title}
                  >
                    <span className="nav__itemtext">{m.title}</span>
                  </NavLink>
                ))
              : null}
          </div>
        )
      })}
    </nav>
  )
}
