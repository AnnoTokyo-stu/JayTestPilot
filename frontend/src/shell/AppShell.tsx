/* App Shell：布局骨架、窄屏导航抽屉、全局快捷键与存储回退提示。 */

import { useEffect, useState } from 'react'
import { Outlet } from 'react-router-dom'
import { Info } from 'lucide-react'
import { useAccessSession } from '../api/access'
import { useUi } from '../app/store'
import { AccessPanel } from '../components/AccessPanel'
import { Sidebar } from './Sidebar'
import { Topbar } from './Topbar'
import { SearchPalette } from './SearchPalette'
import { AgentDrawer, NotificationsDrawer } from './Drawers'

const NARROW_QUERY = '(max-width: 860px)'

function useNarrow(): boolean {
  const [narrow, setNarrow] = useState(
    () => typeof window !== 'undefined' && window.matchMedia(NARROW_QUERY).matches,
  )
  useEffect(() => {
    const mq = window.matchMedia(NARROW_QUERY)
    const onChange = (e: MediaQueryListEvent) => setNarrow(e.matches)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [])
  return narrow
}

export function AppShell() {
  const session = useAccessSession()
  const { sidebarCollapsed, storageAvailable, invalidPreferences } = useUi()
  const narrow = useNarrow()
  const [navOpen, setNavOpen] = useState(false)
  const [searchOpen, setSearchOpen] = useState(false)
  const [notificationsOpen, setNotificationsOpen] = useState(false)
  const [agentOpen, setAgentOpen] = useState(false)
  const [collapsedGroups, setCollapsedGroups] = useState<Set<string>>(new Set())

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setSearchOpen(true)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  // navOpen 只在窄屏参与渲染（见 data-navopen、遮罩与侧栏条件），
  // 回到宽屏时无需再清理状态。

  if (session.isPending || (session.data && session.data.mode !== 'local' && !session.data.authenticated)) {
    return <main className="main__inner" style={{ maxWidth: '32rem', margin: 'var(--sp-6) auto' }}>
      <AccessPanel />
    </main>
  }

  return (
    <div
      className="shell"
      data-collapsed={!narrow && sidebarCollapsed}
      data-navopen={narrow ? navOpen : undefined}
    >
      <div className="brand">
        <span className="brand__mark" aria-hidden>
          JT
        </span>
        {!sidebarCollapsed ? (
          <span className="stack" style={{ gap: 0, minWidth: 0 }}>
            <span className="brand__name">JayTestPilot</span>
          </span>
        ) : null}
      </div>

      <Topbar
        narrow={narrow}
        onOpenSearch={() => setSearchOpen(true)}
        onOpenNotifications={() => setNotificationsOpen(true)}
        onOpenAgent={() => setAgentOpen(true)}
        onToggleNav={() => setNavOpen((v) => !v)}
      />

      {narrow && navOpen ? (
        <div className="nav__scrim" onClick={() => setNavOpen(false)} aria-hidden />
      ) : null}

      {!narrow || navOpen ? (
        <Sidebar
          collapsed={sidebarCollapsed}
          narrow={narrow}
          collapsedGroups={collapsedGroups}
          onToggleGroup={(id) =>
            setCollapsedGroups((prev) => {
              const next = new Set(prev)
              if (next.has(id)) next.delete(id)
              else next.add(id)
              return next
            })
          }
          onNavigate={() => narrow && setNavOpen(false)}
        />
      ) : null}

      <main className="main">
        {invalidPreferences && <div className="sessionbar" role="status">
          已清除损坏的浏览器偏好，请检查主题、项目与环境。
        </div>}
        {!storageAvailable ? (
          <div className="sessionbar" role="status">
            <Info size={13} aria-hidden style={{ flex: 'none' }} />
            浏览器本地存储不可用，主题、侧栏与当前项目仅在本次会话内保留，刷新后会重置。
          </div>
        ) : null}
        <div className="main__inner">
          <Outlet />
        </div>
      </main>

      {/* 条件挂载：关闭即卸载，重新打开时查询与光标都是初始状态。 */}
      {searchOpen ? <SearchPalette onClose={() => setSearchOpen(false)} /> : null}
      <NotificationsDrawer
        open={notificationsOpen}
        onClose={() => setNotificationsOpen(false)}
      />
      <AgentDrawer open={agentOpen} onClose={() => setAgentOpen(false)} />
    </div>
  )
}
