/*
 * 最近使用过的资产 ID。
 *
 * 后端对 documents / api-business-flows / preflight-runs / page-snapshots /
 * web-scripts / test-case-versions / plan-runs 只提供按 ID 查询，没有列表接口。
 * 为了让这些页面可用，这里只记录本次会话内创建或查看过的 ID 列表，作为导航书签。
 *
 * 只存 ID，不缓存任何业务内容：每次展示都重新向后端查询真实状态
 * （V1.0 §4.6：业务数据不得只保存在浏览器存储中）。用 sessionStorage，
 * 关闭标签页即清空。
 *
 * sessionStorage 本身就是组件之外的可变数据源，所以用 useSyncExternalStore
 * 订阅，而不是用 effect 把它同步进 state。
 */

import { useMemo, useSyncExternalStore } from 'react'

const PREFIX = 'jtp.recent.'
const LIMIT = 12
const EMPTY: string[] = []

const listeners = new Set<() => void>()
/** 快照缓存：内容未变时返回同一引用，否则 useSyncExternalStore 会无限重渲染。 */
const snapshots = new Map<string, string[]>()

function notify() {
  for (const listener of listeners) listener()
}

function subscribe(onChange: () => void): () => void {
  listeners.add(onChange)
  return () => listeners.delete(onChange)
}

function read(bucket: string): string[] {
  try {
    const raw = window.sessionStorage.getItem(PREFIX + bucket)
    if (!raw) return EMPTY
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return EMPTY
    return parsed.filter((x): x is string => typeof x === 'string')
  } catch {
    return EMPTY
  }
}

function write(bucket: string, ids: string[]) {
  try {
    window.sessionStorage.setItem(PREFIX + bucket, JSON.stringify(ids))
  } catch {
    /* 存储不可用时本次写入丢失，Shell 已提示"仅本次会话"。 */
  }
  snapshots.set(bucket, ids)
  notify()
}

function snapshot(bucket: string): string[] {
  const cached = snapshots.get(bucket)
  const fresh = read(bucket)
  if (cached && cached.length === fresh.length && cached.every((v, i) => v === fresh[i])) {
    return cached
  }
  snapshots.set(bucket, fresh)
  return fresh
}

/** `kind` 按资产种类隔离，并按项目分桶，避免跨项目串用 ID。 */
export function useRecentIds(kind: string, projectId: string | null) {
  const bucket = `${kind}.${projectId ?? 'none'}`
  const ids = useSyncExternalStore(
    subscribe,
    () => snapshot(bucket),
    () => EMPTY,
  )

  return useMemo(
    () => ({
      ids,

      remember(id: string) {
        if (!id) return
        const current = snapshot(bucket)
        // 已经在最前面时不写入：页面在 effect 里调用也不会造成渲染循环。
        if (current[0] === id) return
        write(bucket, [id, ...current.filter((x) => x !== id)].slice(0, LIMIT))
      },

      forget(id: string) {
        const current = snapshot(bucket)
        if (!current.includes(id)) return
        write(
          bucket,
          current.filter((x) => x !== id),
        )
      },

      clear() {
        if (snapshot(bucket).length === 0) return
        write(bucket, [])
      },
    }),
    [bucket, ids],
  )
}
