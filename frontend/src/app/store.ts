/*
 * UI 状态。只保存主题、侧栏偏好、当前项目与环境等非敏感偏好；
 * Secret、Token、Cookie 与模型 API Key 一律不写入 localStorage（V1.0 §4.6）。
 *
 * 存储不可用时（隐私模式、配额耗尽）回退为内存状态，并通过 storageAvailable 让
 * 界面显示"仅本次会话"，不静默失败。
 */

import { create } from 'zustand'

export type Theme = 'light' | 'dark'

const KEYS = {
  theme: 'jtp.theme',
  sidebar: 'jtp.sidebar',
  project: 'jtp.project',
  env: 'jtp.environment',
  operator: 'jtp.operator',
} as const

function probeStorage(): boolean {
  try {
    const probe = '__jtp_probe__'
    window.localStorage.setItem(probe, '1')
    window.localStorage.removeItem(probe)
    return true
  } catch {
    return false
  }
}

let storageAvailable = probeStorage()
let invalidPreferences = false

function read(key: string): string | null {
  if (!storageAvailable) return null
  try {
    const value = window.localStorage.getItem(key)
    if (value !== null && ((key === KEYS.theme && !['light', 'dark'].includes(value)) ||
      (key === KEYS.sidebar && !['0', '1'].includes(value)) ||
      (key === KEYS.project && !/^proj_[a-zA-Z0-9_-]+$/.test(value)) ||
      (key === KEYS.env && !/^env_[a-zA-Z0-9_-]+$/.test(value)))) {
      invalidPreferences = true
      window.localStorage.removeItem(key)
      return null
    }
    return value
  } catch {
    storageAvailable = false
    return null
  }
}

function write(key: string, value: string | null) {
  if (!storageAvailable) return
  try {
    if (value === null) window.localStorage.removeItem(key)
    else window.localStorage.setItem(key, value)
  } catch {
    storageAvailable = false
    useUi.setState({ storageAvailable: false })
  }
}

function initialTheme(): Theme {
  const stored = read(KEYS.theme)
  if (stored === 'light' || stored === 'dark') return stored
  // 首次进入参考系统偏好；用户主动选择后以用户设置为准（V1.0 §4.7.3）。
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme
}

export interface UiState {
  theme: Theme
  sidebarCollapsed: boolean
  projectId: string | null
  environmentId: string | null
  /** 审批人标识。阶段 1 为本地单用户模式，不做身份认证。 */
  operator: string
  storageAvailable: boolean
  invalidPreferences: boolean

  setTheme: (theme: Theme) => void
  toggleTheme: () => void
  setSidebarCollapsed: (collapsed: boolean) => void
  toggleSidebar: () => void
  setProject: (projectId: string | null) => void
  setEnvironment: (environmentId: string | null) => void
  setOperator: (operator: string) => void
}

export const useUi = create<UiState>((set, get) => ({
  theme: initialTheme(),
  sidebarCollapsed: read(KEYS.sidebar) === '1',
  projectId: read(KEYS.project),
  environmentId: read(KEYS.project) ? read(KEYS.env) : null,
  operator: read(KEYS.operator) || 'local-operator',
  storageAvailable,
  invalidPreferences,

  setTheme: (theme) => {
    applyTheme(theme)
    write(KEYS.theme, theme)
    set({ theme })
  },

  toggleTheme: () => get().setTheme(get().theme === 'light' ? 'dark' : 'light'),

  setSidebarCollapsed: (collapsed) => {
    write(KEYS.sidebar, collapsed ? '1' : '0')
    set({ sidebarCollapsed: collapsed })
  },

  toggleSidebar: () => get().setSidebarCollapsed(!get().sidebarCollapsed),

  setProject: (projectId) => {
    write(KEYS.project, projectId)
    // 切换项目后环境必须重选，避免跨项目引用导致 403 PROJECT_SCOPE_MISMATCH。
    write(KEYS.env, null)
    set({ projectId, environmentId: null })
  },

  setEnvironment: (environmentId) => {
    write(KEYS.env, environmentId)
    set({ environmentId })
  },

  setOperator: (operator) => {
    write(KEYS.operator, operator)
    set({ operator })
  },
}))
