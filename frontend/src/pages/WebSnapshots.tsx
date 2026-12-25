/*
 * Page Snapshot 与 Locator 检查。
 * POST /page-snapshots（异步，202）、GET /page-snapshots/{id}
 *
 * 后端无快照列表接口；本页按 ID 查询，并把本次会话内发起或查看过的 ID 作为书签。
 * 请求体按 OpenAPI 的 SnapshotCreate：candidates 是「候选名 → Locator」的对象，
 * 最多 10 项，且不接受 url 字段（additionalProperties=false）。
 * 响应按本机实测：控件与候选校验结果都在 detail 里。
 * 唯一（count === 1）且 verified 的候选才能用于生成脚本。
 */

import { useEffect, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { Camera, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { snapshots as snapshotApi } from '../api/services'
import type { CandidateResult, Locator, LocatorStrategy } from '../api/types'
import { errorText } from '../api/client'
import { findModule } from '../app/modules'
import { useRecentIds } from '../app/recent'
import { useUi } from '../app/store'
import { useEnvironmentsQuery } from '../shell/ContextPickers'
import { DataTable, type Column } from '../components/DataTable'
import { Modal } from '../components/Overlay'
import { SelectField, TextField } from '../components/Form'
import { LookupPanel } from '../components/LookupPanel'
import { Card, DefList, IdChip, JsonBlock, PageHeader, Timestamp } from '../components/Primitives'
import { EmptyState, ErrorState, GapNotice, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/Toast'
import { RequireProject } from './Shared'
import { LocatorCheckSummary } from './WebLocator'

const MODULE = findModule('web.snapshots')!

const PENDING = new Set(['QUEUED', 'RUNNING', 'PENDING', 'FINALIZING'])

const STRATEGIES: LocatorStrategy[] = ['css', 'testid', 'label', 'text', 'role', 'placeholder']

/** 后端 SnapshotCreate.candidates 上限 10 项。 */
const MAX_CANDIDATES = 10

/**
 * 后端为页面内置了若干目标名，候选名与之冲突时返回
 * 400 VALIDATION_ERROR "snapshot candidate names collide with built-in targets"。
 * 下列名称按本机实测会被拒绝，界面提前拦住以免白跑一次采集。
 */
const RESERVED_NAMES = new Set(['email', 'password', 'submit'])

interface CandidateRow extends CandidateResult {
  key: string
}

export function WebSnapshotsPage() {
  return (
    <>
      <PageHeader module={MODULE} />
      <RequireProject>{({ projectId }) => <Body projectId={projectId} />}</RequireProject>
    </>
  )
}

function Body({ projectId }: { projectId: string }) {
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const [createOpen, setCreateOpen] = useState(false)
  const recent = useRecentIds('snapshots', projectId)

  const snapshotId = params.get('snapshot')

  const query = useQuery({
    queryKey: ['snapshot', snapshotId, projectId],
    queryFn: () => snapshotApi.get(snapshotId!, projectId),
    enabled: Boolean(snapshotId),
    // 采集是异步任务，未到终态时按固定间隔轮询，到终态即停。
    refetchInterval: (q) => {
      const s = q.state.data?.status.toUpperCase()
      return s && PENDING.has(s) ? 2500 : false
    },
  })

  useEffect(() => {
    if (query.data) recent.remember(query.data.id)
  }, [query.data, recent])

  const create = useMutation({
    mutationFn: (body: { environment_id: string; candidates?: Record<string, Locator> }) =>
      snapshotApi.create({ ...body, project_id: projectId }),
    onSuccess: ({ data }) => {
      toast.success(`采集任务已创建：${data.id}`)
      setCreateOpen(false)
      setParams({ snapshot: data.id })
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const snap = query.data
  const inFlight = snap ? PENDING.has(snap.status.toUpperCase()) : false
  const candidateMap = snap?.detail?.candidates ?? {}
  const candidates: CandidateRow[] = Object.entries(candidateMap).map(([key, v]) => ({ key, ...v }))
  const controls = snap?.detail?.controls ?? []

  const candidateColumns: Column<CandidateRow>[] = [
    {
      key: 'name',
      header: '候选名',
      sortable: true,
      text: (c) => c.key,
      render: (c) => <code className="small mono">{c.key}</code>,
    },
    {
      key: 'count',
      header: '匹配数',
      align: 'right',
      sortable: true,
      text: (c) => String(c.count).padStart(5, '0'),
      render: (c) => {
        const bad = c.count !== 1
        return (
          <span
            className="tabular small"
            style={{
              color: bad ? 'var(--status-danger)' : undefined,
              fontWeight: bad ? 'var(--fw-semibold)' : undefined,
            }}
          >
            {c.count}
          </span>
        )
      },
    },
    {
      key: 'usable',
      header: '可用于脚本',
      sortable: true,
      text: (c) => (c.verified ? '1' : '0'),
      render: (c) =>
        c.verified ? (
          <StatusBadge status="PASSED" title="唯一且命中控件" />
        ) : (
          <span className="badge badge--danger">
            {c.count === 0 ? '零匹配' : c.count > 1 ? '多匹配' : '未通过校验'}
          </span>
        ),
    },
    {
      key: 'element',
      header: '命中控件',
      render: (c) =>
        c.element ? (
          <span className="stack" style={{ gap: 0, minWidth: 0 }}>
            <span className="small truncate">
              {c.element.label || c.element.text || c.element.placeholder || '（无文本）'}
            </span>
            <code className="muted micro truncate">
              {c.element.tag}
              {c.element.id ? `#${c.element.id}` : ''}
              {c.element.type ? `[type=${c.element.type}]` : ''}
            </code>
          </span>
        ) : (
          <span className="muted micro">未命中</span>
        ),
    },
  ]

  return (
    <>
      <GapNotice items={MODULE.restGaps ?? []} />

      <LookupPanel
        kind="snapshots"
        projectId={projectId}
        label="Page Snapshot"
        placeholder="web_…"
        hint="采集是异步任务，未到终态时本页会自动轮询。"
        activeId={snapshotId}
        onPick={(id) => setParams({ snapshot: id })}
      >
        <button
          type="button"
          className="btn btn--sm btn--primary"
          onClick={() => setCreateOpen(true)}
        >
          <Camera size={13} aria-hidden /> 采集快照
        </button>
      </LookupPanel>

      {!snapshotId ? (
        <Card>
          <EmptyState
            title="先采集或查询快照"
            message="快照记录页面控件，并校验 Locator 候选的唯一性与可操作性。歧义需要人工补充范围。"
            action={
              <button
                type="button"
                className="btn btn--sm btn--primary"
                onClick={() => setCreateOpen(true)}
              >
                采集快照
              </button>
            }
          />
        </Card>
      ) : snap?.locator_check ? (
        <Card title="定位检查快照">
          <LocatorCheckSummary snapshot={snap} />
        </Card>
      ) : (
        <>
          <Card
            title="快照详情"
            hint="Web Runner 只访问环境允许的主机；本机合成 SUT 为 Compose 内网的 http://ui-sut:3000。"
            actions={
              <button type="button" className="btn btn--sm" onClick={() => void query.refetch()}>
                <RefreshCw size={13} aria-hidden /> {inFlight ? '轮询中…' : '刷新'}
              </button>
            }
          >
            {query.error ? (
              <ErrorState error={query.error} onRetry={() => void query.refetch()} />
            ) : query.isPending ? (
              <SkeletonRows rows={5} />
            ) : snap ? (
              <div className="stack">
                <DefList
                  items={[
                    ['快照 ID', <IdChip key="a" value={snap.id} />],
                    ['状态', <StatusBadge key="s" status={snap.status} />],
                    [
                      '关联任务',
                      snap.task_id ? (
                        <IdChip
                          key="t"
                          value={snap.task_id}
                          href={`/exec/tasks?task=${snap.task_id}`}
                        />
                      ) : null,
                    ],
                    ['环境', <IdChip key="e" value={snap.environment_id} />],
                    ['环境快照', <IdChip key="es" value={snap.environment_snapshot_id} />],
                    [
                      '页面地址',
                      snap.detail?.url ? (
                        <code key="u" className="mono small">
                          {snap.detail.url}
                        </code>
                      ) : null,
                    ],
                    ['采集到的控件数', controls.length],
                    ['候选数', candidates.length],
                    [
                      '原因码',
                      snap.reason_code ? (
                        <code key="r" className="chip">
                          {snap.reason_code}
                        </code>
                      ) : null,
                    ],
                    ['有效期至', <Timestamp key="x" value={snap.expires_at} />],
                  ]}
                />
                {inFlight ? (
                  <div className="row" style={{ gap: 'var(--sp-2)' }}>
                    <span className="spinner" aria-hidden />
                    <span className="small muted">采集进行中，页面每 2.5 秒自动刷新一次。</span>
                  </div>
                ) : null}
              </div>
            ) : (
              <EmptyState title="未找到快照" />
            )}
          </Card>

          {candidates.length > 0 ? (
            <Card
              title="Locator 候选校验"
              hint="唯一（匹配数为 1）且命中控件的候选才能用于生成脚本；多匹配或零匹配需人工补充范围。"
              padded={false}
            >
              <DataTable
                rows={candidates}
                columns={candidateColumns}
                rowKey={(c) => c.key}
                searchPlaceholder="按候选名或控件文本过滤"
                emptyMessage="没有候选记录。"
              />
            </Card>
          ) : snap && !inFlight ? (
            <Card title="Locator 候选校验">
              <EmptyState
                title="本次采集没有候选校验结果"
                message="创建快照时在 candidates 里提交待校验的 Locator，后端会返回各自的匹配数与命中控件。"
              />
            </Card>
          ) : null}

          {controls.length > 0 ? (
            <Card title="页面控件" hint="后端采集到的可操作控件清单，用于确认 Locator 的落点。">
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>标签</th>
                      <th>id</th>
                      <th>type</th>
                      <th>可访问名称 / 文本</th>
                    </tr>
                  </thead>
                  <tbody>
                    {controls.map((c, i) => (
                      <tr key={`${c.tag ?? 'el'}-${c.id ?? ''}-${i}`}>
                        <td>
                          <span className="chip">{c.tag ?? '—'}</span>
                        </td>
                        <td>
                          {c.id ? <code className="small mono">{c.id}</code> : <span className="muted micro">—</span>}
                        </td>
                        <td className="small">{c.type || <span className="muted micro">—</span>}</td>
                        <td className="small">
                          {c.label || c.text || c.placeholder || <span className="muted micro">—</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          ) : null}

          {snap ? (
            <Card>
              <details>
                <summary className="small muted" style={{ cursor: 'pointer' }}>
                  查看后端原始响应
                </summary>
                <div style={{ marginTop: 'var(--sp-3)' }}>
                  <JsonBlock value={snap} />
                </div>
              </details>
            </Card>
          ) : null}
        </>
      )}

      <CreateSnapshotModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        pending={create.isPending}
        onSubmit={(body) => create.mutate(body)}
      />
    </>
  )
}

interface CandidateDraft {
  name: string
  strategy: LocatorStrategy
  value: string
  /**
   * `role` 策略的可访问名称，提交到 `Locator.name`。后端对 role 候选要求精确可访问名称，
   * 缺失时返回 400 VALIDATION_ERROR（`role candidates require an exact accessible name`）。
   */
  accessibleName: string
}

/** 新增一行候选的初始值。 */
const EMPTY_DRAFT: CandidateDraft = { name: '', strategy: 'css', value: '', accessibleName: '' }

function CreateSnapshotModal({
  open,
  onClose,
  pending,
  onSubmit,
}: {
  open: boolean
  onClose: () => void
  pending: boolean
  onSubmit: (body: { environment_id: string; candidates?: Record<string, Locator> }) => void
}) {
  const { projectId, environmentId } = useUi()
  const envQuery = useEnvironmentsQuery(projectId)
  const [envId, setEnvId] = useState(environmentId ?? '')
  const [drafts, setDrafts] = useState<CandidateDraft[]>([])

  const filled = drafts.filter((d) => d.name.trim() && d.value.trim())
  const duplicate = new Set(filled.map((d) => d.name.trim())).size !== filled.length
  const incomplete = drafts.some((d) => (d.name.trim() === '') !== (d.value.trim() === ''))
  const reserved = filled.filter((d) => RESERVED_NAMES.has(d.name.trim().toLowerCase()))
  // role 候选必须带可访问名称，否则后端直接拒绝整个请求。
  const roleMissing = filled.filter(
    (d) => d.strategy === 'role' && d.accessibleName.trim() === '',
  )
  const ok =
    Boolean(envId) &&
    !duplicate &&
    !incomplete &&
    reserved.length === 0 &&
    roleMissing.length === 0

  function patch(index: number, next: Partial<CandidateDraft>) {
    setDrafts((prev) => prev.map((d, i) => (i === index ? { ...d, ...next } : d)))
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="采集 Page Snapshot"
      subtitle="只对已授权环境采集。采集是异步任务，创建后返回快照 ID。"
      width="min(720px, 100%)"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={!ok || pending}
            title={
              ok
                ? undefined
                : reserved.length > 0
                  ? `候选名与后端内置目标冲突：${reserved.map((d) => d.name.trim()).join('、')}`
                  : roleMissing.length > 0
                    ? `role 候选缺少可访问名称：${roleMissing.map((d) => d.name.trim()).join('、')}`
                    : duplicate
                      ? '候选名不能重复'
                      : incomplete
                        ? '候选名与取值需同时填写'
                        : '请选择环境'
            }
            onClick={() =>
              onSubmit({
                environment_id: envId,
                ...(filled.length > 0
                  ? {
                      candidates: Object.fromEntries(
                        filled.map((d) => [
                          d.name.trim(),
                          {
                            strategy: d.strategy,
                            value: d.value.trim(),
                            // 只有 role 策略提交 name，其它策略不带该字段。
                            ...(d.strategy === 'role'
                              ? { name: d.accessibleName.trim() }
                              : {}),
                          },
                        ]),
                      ),
                    }
                  : {}),
              })
            }
          >
            {pending ? '提交中…' : '开始采集'}
          </button>
        </>
      }
    >
      <SelectField
        label="目标环境"
        required
        value={envId}
        onChange={setEnvId}
        placeholder="选择环境"
        options={(envQuery.data?.items ?? []).map((e) => ({
          value: e.id,
          label: `${e.name} · ${e.base_url}`,
        }))}
        hint="采集页面由环境的基础地址决定，后端不接受在请求里指定其它地址。"
      />

      <div className="stack stack--tight" style={{ marginTop: 'var(--gap-form-group)' }}>
        <div className="row row--between">
          <strong className="small">待校验的 Locator 候选（{filled.length} / {MAX_CANDIDATES}）</strong>
          <button
            type="button"
            className="btn btn--sm"
            disabled={drafts.length >= MAX_CANDIDATES}
            onClick={() => setDrafts((p) => [...p, { ...EMPTY_DRAFT }])}
          >
            <Plus size={13} aria-hidden /> 添加候选
          </button>
        </div>

        {drafts.length === 0 ? (
          <EmptyState
            title="可以不提交候选"
            message="不提交时后端只采集控件清单（内置目标仍会校验）。提交候选会额外返回每个候选的匹配数与命中控件，最多 10 项。"
            action={
              <button
                type="button"
                className="btn btn--sm"
                onClick={() => setDrafts([{ ...EMPTY_DRAFT }])}
              >
                添加第一个候选
              </button>
            }
          />
        ) : (
          drafts.map((d, i) => (
            <div
              className="stack stack--tight"
              key={i}
              style={{
                padding: 'var(--sp-3)',
                border: '1px solid var(--border-default)',
                borderRadius: 'var(--radius-control)',
                background: 'var(--bg-inset)',
              }}
            >
              <div className="row" style={{ gap: 'var(--sp-3)', alignItems: 'flex-end' }}>
                <div style={{ flex: '0 1 170px' }}>
                  <TextField
                    label={`候选名 #${i + 1}`}
                    mono
                    value={d.name}
                    onChange={(v) => patch(i, { name: v })}
                    placeholder="login_button"
                    error={
                      RESERVED_NAMES.has(d.name.trim().toLowerCase())
                        ? '该名称是后端内置目标，会被拒绝'
                        : null
                    }
                  />
                </div>
                <div style={{ flex: '0 1 140px' }}>
                  <SelectField
                    label="策略"
                    value={d.strategy}
                    onChange={(v) =>
                      patch(i, {
                        strategy: v as LocatorStrategy,
                        // 切换到非 role 策略时清掉可访问名称，避免提交多余字段。
                        ...(v === 'role' ? {} : { accessibleName: '' }),
                      })
                    }
                    options={STRATEGIES.map((x) => ({ value: x, label: x }))}
                  />
                </div>
                <div style={{ flex: '1 1 200px' }}>
                  <TextField
                    label={d.strategy === 'role' ? '角色取值 role' : '取值'}
                    mono
                    value={d.value}
                    onChange={(v) => patch(i, { value: v })}
                    placeholder={
                      d.strategy === 'css'
                        ? '#loginButton'
                        : d.strategy === 'role'
                          ? 'button'
                          : 'add-to-cart'
                    }
                  />
                </div>
                <button
                  type="button"
                  className="btn btn--sm btn--ghost"
                  aria-label={`删除候选 ${i + 1}`}
                  onClick={() => setDrafts((p) => p.filter((_, j) => j !== i))}
                >
                  <Trash2 size={13} aria-hidden />
                </button>
              </div>

              {d.strategy === 'role' ? (
                <TextField
                  label="可访问名称 name"
                  required
                  value={d.accessibleName}
                  onChange={(v) => patch(i, { accessibleName: v })}
                  placeholder="登录"
                  error={
                    d.name.trim() && d.value.trim() && d.accessibleName.trim() === ''
                      ? 'role 候选必须提交精确的可访问名称，否则后端返回 400 VALIDATION_ERROR'
                      : null
                  }
                  hint="提交到 Locator.name，要与控件的可访问名称完全一致；只有 role 策略需要它。"
                />
              ) : null}
            </div>
          ))
        )}
      </div>
    </Modal>
  )
}
