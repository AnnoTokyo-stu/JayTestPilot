/* 顶部全局工具栏：项目 / 环境选择器、全局搜索、Agent 入口、通知、主题切换、设置（V1.0 §3.1）。 */

import { Link } from 'react-router-dom'
import { Bell, Bot, Menu, Moon, PanelLeftClose, PanelLeftOpen, Search, Settings, Sun } from 'lucide-react'
import { useUi } from '../app/store'
import { EnvironmentPicker, ProjectPicker } from './ContextPickers'
import { useAttentionTasks } from './Drawers'

export function Topbar({
  narrow,
  onOpenSearch,
  onOpenNotifications,
  onOpenAgent,
  onToggleNav,
}: {
  narrow: boolean
  onOpenSearch: () => void
  onOpenNotifications: () => void
  onOpenAgent: () => void
  onToggleNav: () => void
}) {
  const { theme, toggleTheme, sidebarCollapsed, toggleSidebar } = useUi()
  const { attention } = useAttentionTasks()

  return (
    <header className="topbar">
      {narrow ? (
        <button type="button" className="btn btn--icon" onClick={onToggleNav} aria-label="打开导航">
          <Menu size={18} aria-hidden />
        </button>
      ) : (
        <button
          type="button"
          className="btn btn--icon"
          onClick={toggleSidebar}
          aria-label={sidebarCollapsed ? '展开侧栏' : '折叠侧栏'}
          title={sidebarCollapsed ? '展开侧栏' : '折叠侧栏'}
        >
          {sidebarCollapsed ? (
            <PanelLeftOpen size={17} aria-hidden />
          ) : (
            <PanelLeftClose size={17} aria-hidden />
          )}
        </button>
      )}

      {narrow && <strong className="topbar__name">JayTestPilot</strong>}
      <div className="topbar__group">
        <ProjectPicker />
        <EnvironmentPicker />
      </div>

      <div className="topbar__spacer" />

      <button type="button" className="searchtrigger" onClick={onOpenSearch}>
        <Search size={14} aria-hidden style={{ flex: 'none' }} />
        <span className="searchtrigger__label">搜索页面、项目或 ID</span>
        <span className="searchtrigger__kbd" aria-hidden>
          Ctrl K
        </span>
        <span className="visually-hidden">打开全局搜索，快捷键 Ctrl K</span>
      </button>

      <span className="topbar__divider topbar__hideNarrow" aria-hidden />

      <button
        type="button"
        className="btn btn--icon"
        onClick={onOpenAgent}
        aria-label="Agent 任务"
        title="Agent 任务"
      >
        <Bot size={17} aria-hidden />
      </button>

      <button
        type="button"
        className="btn btn--icon iconbtn"
        onClick={onOpenNotifications}
        aria-label={
          attention.length > 0 ? `通知中心，${attention.length} 项待处理` : '通知中心'
        }
        title="通知中心"
      >
        <Bell size={17} aria-hidden />
        {attention.length > 0 ? (
          <span className="iconbtn__dot" aria-hidden>
            {attention.length > 99 ? '99+' : attention.length}
          </span>
        ) : null}
      </button>

      <button
        type="button"
        className="btn btn--icon"
        onClick={toggleTheme}
        aria-label={theme === 'light' ? '切换到深色主题' : '切换到浅色主题'}
        title={theme === 'light' ? '切换到深色主题' : '切换到浅色主题'}
      >
        {theme === 'light' ? <Moon size={17} aria-hidden /> : <Sun size={17} aria-hidden />}
      </button>

      <Link
        to="/system/settings"
        className="btn btn--icon topbar__hideNarrow"
        aria-label="系统设置"
        title="系统设置"
      >
        <Settings size={17} aria-hidden />
      </Link>
    </header>
  )
}
