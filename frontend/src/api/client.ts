/*
 * 统一 API Client。组件不得自行拼接后端 URL（V1.0 §4.6）。
 * 开发期由 Vite 代理把 `/api/v1` 转到 FastAPI；生产构建由部署层反向代理同源路径。
 * 后端错误统一为 {"error": {code, message, request_id, details}}。
 */

export const API_BASE = '/api/v1'

export interface ApiErrorBody {
  code: string
  message: string
  request_id?: string | null
  details?: unknown
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly requestId: string | null
  readonly details: unknown

  constructor(status: number, body: ApiErrorBody) {
    super(body.message || `HTTP ${status}`)
    this.name = 'ApiError'
    this.status = status
    this.code = body.code || `HTTP_${status}`
    this.requestId = body.request_id ?? null
    this.details = body.details ?? null
  }
}

/** 网络层失败（代理未起、后端未运行、超时），与后端返回的业务错误区分开。 */
export class TransportError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'TransportError'
  }
}

export interface Page<T> {
  items: T[]
  page: number
  page_size: number
  total: number
}

type Query = Record<string, string | number | boolean | null | undefined>

export function buildPath(path: string, query?: Query): string {
  if (!query) return API_BASE + path
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(query)) {
    if (v === null || v === undefined || v === '') continue
    sp.set(k, String(v))
  }
  const qs = sp.toString()
  return API_BASE + path + (qs ? `?${qs}` : '')
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  query?: Query
  body?: unknown
  headers?: Record<string, string>
  /** 期望纯文本响应（脚本下载等）。 */
  asText?: boolean
  signal?: AbortSignal
}

async function parseError(res: Response): Promise<never> {
  let body: ApiErrorBody = { code: `HTTP_${res.status}`, message: res.statusText }
  try {
    const raw: unknown = await res.json()
    if (raw && typeof raw === 'object') {
      const envelope = (raw as { error?: unknown }).error
      if (envelope && typeof envelope === 'object') {
        body = envelope as ApiErrorBody
      } else if ('detail' in raw) {
        // FastAPI 的 422 校验错误不走统一信封。
        body = {
          code: 'VALIDATION_ERROR',
          message: '请求参数校验失败',
          details: (raw as { detail: unknown }).detail,
        }
      }
    }
  } catch {
    /* 响应不是 JSON，保留默认信封。 */
  }
  throw new ApiError(res.status, body)
}

export async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const { method = 'GET', query, body, headers = {}, asText = false, signal } = opts

  const init: RequestInit = { method, headers: { ...headers }, signal }
  if (body !== undefined) {
    init.body = JSON.stringify(body)
    ;(init.headers as Record<string, string>)['Content-Type'] = 'application/json'
  }
  if (!asText) {
    ;(init.headers as Record<string, string>).Accept = 'application/json'
  }

  let res: Response
  try {
    res = await fetch(buildPath(path, query), init)
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new TransportError(
      '无法连接后端 API。请确认 FastAPI 已在 127.0.0.1:8000 运行，且开发代理可用。',
    )
  }

  if (!res.ok) await parseError(res)
  if (res.status === 204) return undefined as T
  if (asText) return (await res.text()) as T
  const text = await res.text()
  return (text ? JSON.parse(text) : undefined) as T
}

/** 需要读取 HTTP 状态码来区分语义的场景（幂等首次 202 / 重复 200）。 */
export async function requestWithStatus<T>(
  path: string,
  opts: RequestOptions = {},
): Promise<{ status: number; data: T }> {
  const { method = 'GET', query, body, headers = {}, signal } = opts
  const init: RequestInit = {
    method,
    headers: { Accept: 'application/json', ...headers },
    signal,
  }
  if (body !== undefined) {
    init.body = JSON.stringify(body)
    ;(init.headers as Record<string, string>)['Content-Type'] = 'application/json'
  }

  let res: Response
  try {
    res = await fetch(buildPath(path, query), init)
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new TransportError(
      '无法连接后端 API。请确认 FastAPI 已在 127.0.0.1:8000 运行，且开发代理可用。',
    )
  }

  if (!res.ok) await parseError(res)
  const text = await res.text()
  return { status: res.status, data: (text ? JSON.parse(text) : undefined) as T }
}

export function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    const rid = err.requestId ? `（request_id ${err.requestId}）` : ''
    return `${err.code}: ${err.message}${rid}`
  }
  if (err instanceof TransportError) return err.message
  if (err instanceof Error) return err.message
  return String(err)
}

export function errorCode(err: unknown): string | null {
  return err instanceof ApiError ? err.code : null
}

/**
 * 幂等键。后端要求 `POST /tasks`、`/test-runs`、`/plan-runs`、
 * `/web-scripts/{id}/runs` 带 `Idempotency-Key`：同键同请求返回同一 task_id，
 * 同键异请求返回 409 IDEMPOTENCY_CONFLICT。
 */
export function newIdempotencyKey(prefix = 'dash'): string {
  const rand =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : Math.random().toString(36).slice(2) + Date.now().toString(36)
  return `${prefix}-${rand}`
}
