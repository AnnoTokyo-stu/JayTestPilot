import '@xyflow/react/dist/style.css'
import '../styles/graph.css'
/*
 * API 依赖图谱。
 * GET /api-dependencies/graph、POST /api-dependencies、POST /api-dependencies/{id}/review
 * 确认候选时后端检查循环依赖；审核结果写审计记录。
 */

import { useCallback, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react'
import { Plus, RefreshCw } from 'lucide-react'
import { apiDependencies } from '../api/services'
import type { ApiDependency, ApiOperationNode, DependencyType } from '../api/types'
import { errorText } from '../api/client'
import { findModule } from '../app/modules'
import { DataTable, type Column } from '../components/DataTable'
import { Drawer, Modal } from '../components/Overlay'
import { JsonField, SelectField, TextAreaField, isValidJson, parseJsonOr } from '../components/Form'
import { Card, DefList, IdChip, JsonBlock, PageHeader, Timestamp } from '../components/Primitives'
import { EmptyState, ErrorState, SkeletonRows } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/Toast'
import { RequireProject } from './Shared'

const MODULE = findModule('api.dependencies')!

const DEP_TYPES: DependencyType[] = ['TOKEN', 'RESPONSE_FIELD', 'PATH_PARAM', 'BUSINESS']

type OpNodeData = { op: ApiOperationNode }

function OperationNode({ data, selected }: NodeProps<Node<OpNodeData>>) {
  const { op } = data
  return (
    <div className="opnode" data-selected={selected}>
      <Handle type="target" position={Position.Left} />
      <div className="opnode__top">
        <span className="opnode__method">{op.method.toUpperCase()}</span>
        <span className="opnode__opid" title={op.operation_id}>
          {op.operation_id}
        </span>
      </div>
      <div className="opnode__path" title={op.path}>
        {op.path}
      </div>
      <Handle type="source" position={Position.Right} />
    </div>
  )
}

const NODE_TYPES = { operation: OperationNode }

/**
 * 按依赖深度分层：入度为 0 的操作在第 0 层，其余取上游最大层 + 1。
 * 后端不返回布局信息，这里只做确定性的分层排布。
 */
function layout(nodes: ApiOperationNode[], edges: ApiDependency[]) {
  const depth = new Map<string, number>(nodes.map((n) => [n.id, 0]))
  const active = edges.filter((e) => e.status !== 'REJECTED')

  // 节点数有限（实测 6 个），迭代 nodes.length 轮足以收敛，并天然截断环。
  for (let i = 0; i < nodes.length; i += 1) {
    let changed = false
    for (const e of active) {
      const from = depth.get(e.source_endpoint_id)
      const to = depth.get(e.target_endpoint_id)
      if (from === undefined || to === undefined) continue
      if (to < from + 1) {
        depth.set(e.target_endpoint_id, from + 1)
        changed = true
      }
    }
    if (!changed) break
  }

  const perLayer = new Map<number, number>()
  return nodes.map((n) => {
    const d = depth.get(n.id) ?? 0
    const idx = perLayer.get(d) ?? 0
    perLayer.set(d, idx + 1)
    return {
      id: n.id,
      type: 'operation',
      position: { x: d * 320, y: idx * 112 },
      data: { op: n },
      draggable: true,
    } satisfies Node<OpNodeData>
  })
}

export function ApiDependenciesPage() {
  return (
    <>
      <PageHeader module={MODULE} />
      <RequireProject>{({ projectId }) => <Body projectId={projectId} />}</RequireProject>
    </>
  )
}

function Body({ projectId }: { projectId: string }) {
  const toast = useToast()
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [proposeOpen, setProposeOpen] = useState(false)
  const [reviewTarget, setReviewTarget] = useState<ApiDependency | null>(null)

  const graphQuery = useQuery({
    queryKey: ['api-dep-graph', projectId],
    queryFn: () => apiDependencies.graph(projectId),
  })

  // 从同一份响应派生，保证引用稳定，下游 memo 不会每次渲染都失效。
  const { nodes, edges } = useMemo(
    () => ({ nodes: graphQuery.data?.nodes ?? [], edges: graphQuery.data?.edges ?? [] }),
    [graphQuery.data],
  )
  const nodeById = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes])

  // 布局由图数据确定性推导，不用 state 同步，避免级联渲染。
  const flowNodes = useMemo(() => layout(nodes, edges), [nodes, edges])

  const selectedEdgeId = params.get('edge')
  const selectedNodeId = params.get('node')
  const selectedEdge = edges.find((e) => e.id === selectedEdgeId) ?? null
  const selectedNode = selectedNodeId ? nodeById.get(selectedNodeId) : null

  const flowEdges: Edge[] = useMemo(
    () =>
      edges.map((e) => ({
        id: e.id,
        source: e.source_endpoint_id,
        target: e.target_endpoint_id,
        label: e.dependency_type,
        data: { status: e.status },
        selected: e.id === selectedEdgeId,
        markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14 },
      })),
    [edges, selectedEdgeId],
  )

  const propose = useMutation({
    mutationFn: (body: Parameters<typeof apiDependencies.propose>[0]) =>
      apiDependencies.propose(body),
    onSuccess: (d) => {
      toast.success(`依赖候选已提交：${d.id}`)
      void qc.invalidateQueries({ queryKey: ['api-dep-graph'] })
      setProposeOpen(false)
      setParams({ edge: d.id })
    },
    onError: (e) => toast.error(errorText(e)),
  })

  const review = useMutation({
    mutationFn: (vars: {
      id: string
      decision: 'CONFIRMED' | 'REJECTED'
      note?: string | null
    }) =>
      apiDependencies.review(vars.id, projectId, {
        decision: vars.decision,
        note: vars.note ?? null,
      }),
    onSuccess: (d) => {
      toast.success(
        d.status === 'CONFIRMED' ? '依赖已确认，可用于业务流' : '依赖已驳回，记录保持可追溯',
      )
      void qc.invalidateQueries({ queryKey: ['api-dep-graph'] })
      setReviewTarget(null)
    },
    onError: (e) => toast.error(errorText(e)),
  })

  function opLabel(id: string): string {
    const op = nodeById.get(id)
    return op ? `${op.method.toUpperCase()} ${op.path}` : id
  }

  const edgeColumns: Column<ApiDependency>[] = [
    {
      key: 'status',
      header: '状态',
      sortable: true,
      text: (e) => e.status,
      render: (e) => <StatusBadge status={e.status} />,
    },
    {
      key: 'source',
      header: '上游操作',
      sortable: true,
      text: (e) => opLabel(e.source_endpoint_id),
      render: (e) => <code className="small mono">{opLabel(e.source_endpoint_id)}</code>,
    },
    {
      key: 'target',
      header: '下游操作',
      sortable: true,
      text: (e) => opLabel(e.target_endpoint_id),
      render: (e) => <code className="small mono">{opLabel(e.target_endpoint_id)}</code>,
    },
    {
      key: 'type',
      header: '类型',
      sortable: true,
      text: (e) => e.dependency_type,
      render: (e) => <span className="chip">{e.dependency_type}</span>,
    },
    {
      key: 'mapping',
      header: '映射',
      text: (e) => JSON.stringify(e.mapping),
      render: (e) => (
        <code className="small mono truncate" style={{ maxWidth: 260, display: 'block' }}>
          {Object.entries(e.mapping)
            .map(([k, v]) => `${k} ← ${v}`)
            .join('；') || '—'}
        </code>
      ),
    },
    {
      key: 'origin',
      header: '来源',
      sortable: true,
      text: (e) => e.source,
      render: (e) => (
        <span className={`badge ${e.source === 'AI_SUGGESTED' ? 'badge--warning' : ''}`}>
          {e.source}
        </span>
      ),
    },
    {
      key: 'reviewed',
      header: '审核人',
      optional: true,
      text: (e) => e.reviewed_by ?? '',
      render: (e) =>
        e.reviewed_by ? (
          <span className="stack" style={{ gap: 0 }}>
            <span className="small">{e.reviewed_by}</span>
            <Timestamp value={e.reviewed_at} />
          </span>
        ) : (
          <span className="muted micro">未审核</span>
        ),
    },
    {
      key: 'actions',
      header: '',
      align: 'right',
      render: (e) =>
        e.status === 'PROPOSED' ? (
          <button
            type="button"
            className="btn btn--sm btn--primary"
            onClick={(ev) => {
              ev.stopPropagation()
              setReviewTarget(e)
            }}
          >
            审核
          </button>
        ) : (
          <button
            type="button"
            className="btn btn--sm"
            onClick={(ev) => {
              ev.stopPropagation()
              setParams({ edge: e.id })
            }}
          >
            详情
          </button>
        ),
    },
  ]

  const proposed = edges.filter((e) => e.status === 'PROPOSED').length
  const confirmed = edges.filter((e) => e.status === 'CONFIRMED').length

  const onNodesChange = useCallback(() => {
    /* 位置由 React Flow 内部维护；本页不持久化布局。 */
  }, [])

  return (
    <>
      <div className="grid grid--kpi">
        <Card>
          <div className="kpi__label">操作节点</div>
          <div className="kpi__value">{graphQuery.isPending ? '—' : nodes.length}</div>
          <div className="kpi__note">节点的 api_spec_id 固定所属规格修订</div>
        </Card>
        <Card>
          <div className="kpi__label">已确认依赖</div>
          <div className="kpi__value">{graphQuery.isPending ? '—' : confirmed}</div>
          <div className="kpi__note">只有已确认依赖可供业务流引用</div>
        </Card>
        <Card>
          <div className="kpi__label">待确认候选</div>
          <div className="kpi__value">{graphQuery.isPending ? '—' : proposed}</div>
          <div className="kpi__note">OpenAPI 显式链接与 MCP 建议默认待审核</div>
        </Card>
      </div>

      <Card
        title="依赖图"
        hint="实线为已确认，虚线为待确认，浅虚线为已驳回。点击边查看映射与审核记录。"
        actions={
          <>
            <button type="button" className="btn btn--sm" onClick={() => void graphQuery.refetch()}>
              <RefreshCw size={13} aria-hidden /> 刷新
            </button>
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setProposeOpen(true)}
              disabled={nodes.length < 2}
              title={nodes.length < 2 ? '至少需要两个操作资产' : undefined}
            >
              <Plus size={13} aria-hidden /> 提交候选
            </button>
          </>
        }
      >
        {graphQuery.error ? (
          <ErrorState error={graphQuery.error} onRetry={() => void graphQuery.refetch()} />
        ) : graphQuery.isPending ? (
          <SkeletonRows rows={6} />
        ) : nodes.length === 0 ? (
          <EmptyState
            title="还没有操作资产"
            message="先在「API 规格与接口资产」页导入 OpenAPI，解析出操作后依赖图才有节点。"
          />
        ) : (
          <div className="graph">
            <ReactFlow
              nodes={flowNodes}
              edges={flowEdges}
              nodeTypes={NODE_TYPES}
              onNodesChange={onNodesChange}
              onNodeClick={(_, n) => setParams({ node: n.id })}
              onEdgeClick={(_, e) => setParams({ edge: e.id })}
              fitView
              minZoom={0.3}
              maxZoom={1.6}
              proOptions={{ hideAttribution: false }}
            >
              <Background gap={18} size={1} />
              <Controls showInteractive={false} />
            </ReactFlow>
          </div>
        )}
      </Card>

      <Card title="依赖候选与审核" hint="人工确认后才供业务流使用；驳回记录保持可追溯。" padded={false}>
        <DataTable
          rows={edges}
          columns={edgeColumns}
          rowKey={(e) => e.id}
          loading={graphQuery.isPending}
          error={graphQuery.error}
          onRetry={() => void graphQuery.refetch()}
          searchPlaceholder="按操作、类型或状态过滤"
          selectedKey={selectedEdgeId}
          onRowClick={(e) => setParams({ edge: e.id })}
          emptyMessage="该项目还没有依赖记录。导入含显式响应链接的 OpenAPI 会自动创建候选。"
        />
      </Card>

      {/* 边详情 */}
      <Drawer
        open={Boolean(selectedEdge)}
        onClose={() => setParams({})}
        title="依赖详情"
        subtitle={selectedEdge ? selectedEdge.dependency_type : undefined}
        footer={
          selectedEdge?.status === 'PROPOSED' ? (
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => setReviewTarget(selectedEdge)}
            >
              审核该候选
            </button>
          ) : undefined
        }
      >
        {selectedEdge ? (
          <div className="stack">
            <DefList
              items={[
                ['依赖 ID', <IdChip key="a" value={selectedEdge.id} />],
                ['状态', <StatusBadge key="s" status={selectedEdge.status} />],
                ['类型', selectedEdge.dependency_type],
                [
                  '上游操作',
                  <code key="su" className="mono small">
                    {opLabel(selectedEdge.source_endpoint_id)}
                  </code>,
                ],
                [
                  '下游操作',
                  <code key="tg" className="mono small">
                    {opLabel(selectedEdge.target_endpoint_id)}
                  </code>,
                ],
                ['候选来源', selectedEdge.source],
                ['来源引用', selectedEdge.source_ref],
                ['审核人', selectedEdge.reviewed_by],
                ['审核时间', <Timestamp key="t" value={selectedEdge.reviewed_at} />],
                ['审核备注', selectedEdge.review_note],
              ]}
            />
            <JsonBlock
              value={selectedEdge.mapping}
              label="映射 mapping（目标字段 ← 源表达式）"
            />
          </div>
        ) : null}
      </Drawer>

      {/* 节点详情 */}
      <Drawer
        open={Boolean(selectedNode)}
        onClose={() => setParams({})}
        title="操作资产"
        subtitle={selectedNode ? selectedNode.operation_id : undefined}
      >
        {selectedNode ? (
          <div className="stack">
            <DefList
              items={[
                ['资产 ID', <IdChip key="a" value={selectedNode.id} />],
                ['所属规格', <IdChip key="s" value={selectedNode.api_spec_id} />],
                ['操作 ID', selectedNode.operation_id],
                ['方法', selectedNode.method.toUpperCase()],
                ['路径', <code key="p" className="mono">{selectedNode.path}</code>],
              ]}
            />
            <div className="stack stack--tight">
              <strong className="small">相关依赖</strong>
              {edges.filter(
                (e) =>
                  e.source_endpoint_id === selectedNode.id ||
                  e.target_endpoint_id === selectedNode.id,
              ).length === 0 ? (
                <span className="muted small">该操作还没有依赖关系。</span>
              ) : (
                edges
                  .filter(
                    (e) =>
                      e.source_endpoint_id === selectedNode.id ||
                      e.target_endpoint_id === selectedNode.id,
                  )
                  .map((e) => (
                    <div className="row row--between" key={e.id}>
                      <code className="small mono truncate">
                        {e.source_endpoint_id === selectedNode.id
                          ? `→ ${opLabel(e.target_endpoint_id)}`
                          : `← ${opLabel(e.source_endpoint_id)}`}
                      </code>
                      <StatusBadge status={e.status} />
                    </div>
                  ))
              )}
            </div>
          </div>
        ) : null}
      </Drawer>

      <ProposeModal
        open={proposeOpen}
        onClose={() => setProposeOpen(false)}
        nodes={nodes}
        pending={propose.isPending}
        onSubmit={(body) => propose.mutate({ ...body, project_id: projectId })}
      />

      <ReviewModal
        dep={reviewTarget}
        onClose={() => setReviewTarget(null)}
        pending={review.isPending}
        onSubmit={(decision, note) =>
          reviewTarget && review.mutate({ id: reviewTarget.id, decision, note })
        }
      />
    </>
  )
}

function ProposeModal({
  open,
  onClose,
  nodes,
  pending,
  onSubmit,
}: {
  open: boolean
  onClose: () => void
  nodes: ApiOperationNode[]
  pending: boolean
  onSubmit: (body: {
    source_endpoint_id: string
    target_endpoint_id: string
    dependency_type: DependencyType
    mapping: Record<string, string>
    source_ref?: string | null
  }) => void
}) {
  const [source, setSource] = useState('')
  const [target, setTarget] = useState('')
  const [type, setType] = useState<DependencyType>('RESPONSE_FIELD')
  const [mapping, setMapping] = useState('{\n  "path.orderId": "$response.body#/id"\n}')

  const options = nodes.map((n) => ({
    value: n.id,
    label: `${n.method.toUpperCase()} ${n.path} · ${n.operation_id}`,
  }))

  const sameNode = source && target && source === target
  const ok = source && target && !sameNode && isValidJson(mapping, false)

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="提交依赖候选"
      subtitle="候选默认为待确认状态，需人工审核后才能在业务流中使用。"
      width="min(640px, 100%)"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={!ok || pending}
            onClick={() =>
              onSubmit({
                source_endpoint_id: source,
                target_endpoint_id: target,
                dependency_type: type,
                mapping: parseJsonOr<Record<string, string>>(mapping, {}),
              })
            }
          >
            {pending ? '提交中…' : '提交候选'}
          </button>
        </>
      }
    >
      <SelectField
        label="上游操作（提供数据）"
        required
        value={source}
        onChange={setSource}
        options={options}
        placeholder="选择上游操作版本"
      />
      <SelectField
        label="下游操作（消费数据）"
        required
        value={target}
        onChange={setTarget}
        options={options}
        placeholder="选择下游操作版本"
        error={sameNode ? '上游与下游不能是同一个操作' : null}
      />
      <SelectField
        label="依赖类型"
        required
        value={type}
        onChange={(v) => setType(v as DependencyType)}
        options={DEP_TYPES.map((t) => ({ value: t, label: t }))}
      />
      <JsonField
        label="映射 mapping"
        required
        value={mapping}
        onChange={setMapping}
        rows={6}
        hint='键是下游字段位置（path.参数名 / query.参数名 / header.名称 / body.字段名），值是上游表达式，例如 "$response.body#/id"。'
      />
    </Modal>
  )
}

function ReviewModal({
  dep,
  onClose,
  pending,
  onSubmit,
}: {
  dep: ApiDependency | null
  onClose: () => void
  pending: boolean
  onSubmit: (decision: 'CONFIRMED' | 'REJECTED', note: string | null) => void
}) {
  const [note, setNote] = useState('')

  if (!dep) return null

  return (
    <Modal
      open
      onClose={onClose}
      title="审核依赖候选"
      subtitle="确认时后端会检查循环依赖；两种结论都会写入审计记录。"
      footer={
        <>
          <button type="button" className="btn btn--sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn--sm btn--danger"
            disabled={pending}
            onClick={() => onSubmit('REJECTED', note.trim() || null)}
          >
            驳回
          </button>
          <button
            type="button"
            className="btn btn--sm btn--primary"
            disabled={pending}
            onClick={() => onSubmit('CONFIRMED', note.trim() || null)}
          >
            {pending ? '提交中…' : '确认'}
          </button>
        </>
      }
    >
      <DefList
        items={[
          ['依赖 ID', <code key="a" className="mono micro">{dep.id}</code>],
          ['类型', dep.dependency_type],
          ['候选来源', dep.source],
          [
            '映射',
            <code key="m" className="mono micro">
              {JSON.stringify(dep.mapping)}
            </code>,
          ],
        ]}
      />
      <div style={{ marginTop: 'var(--gap-form-group)' }}>
        <TextAreaField
          label="审核备注"
          value={note}
          onChange={setNote}
          rows={3}
          hint="可选。建议写明确认依据或驳回原因。"
        />
      </div>
    </Modal>
  )
}
