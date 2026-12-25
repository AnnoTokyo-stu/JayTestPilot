/*
 * 当前时间。
 *
 * 预检与 Web 脚本的审批有 30 分钟有效期，界面需要据此禁用审批与执行入口。
 * 直接在渲染里调用 Date.now() 是不纯读取，所以把时钟当成外部可变数据源，
 * 用 useSyncExternalStore 订阅。快照按 TICK_MS 取整，保证同一时间窗内读数稳定。
 */

import { useSyncExternalStore } from 'react'

const TICK_MS = 15_000

function subscribe(onChange: () => void): () => void {
  const timer = window.setInterval(onChange, TICK_MS)
  return () => window.clearInterval(timer)
}

function snapshot(): number {
  return Math.floor(Date.now() / TICK_MS) * TICK_MS
}

function serverSnapshot(): number {
  return 0
}

/** 取整到 15 秒的当前时间戳，过期判断随之自动刷新。 */
export function useNow(): number {
  return useSyncExternalStore(subscribe, snapshot, serverSnapshot)
}

/** `expiresAt` 已过期则返回 true；缺省值视为未过期。 */
export function useExpired(expiresAt: string | null | undefined): boolean {
  const now = useNow()
  if (!expiresAt) return false
  const at = Date.parse(expiresAt)
  return Number.isFinite(at) && at < now
}
