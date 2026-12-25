/*
 * 状态标签。后端状态同时用颜色、图标与文字表达，深色主题下不依赖颜色（V1.0 §4.7.2）。
 */

import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  CircleDashed,
  Clock,
  HelpCircle,
  Hourglass,
  Loader2,
  MinusCircle,
  ShieldCheck,
  XCircle,
} from 'lucide-react'
import type { ComponentType } from 'react'

type Tone = 'success' | 'danger' | 'warning' | 'info' | 'accent' | 'neutral'

interface Spec {
  tone: Tone
  label: string
  Icon: ComponentType<{ size?: number | string; 'aria-hidden'?: boolean }>
}

/** 后端实际出现过的状态值。未知值回退为中性标签并原样显示，不猜测语义。 */
const SPECS: Record<string, Spec> = {
  // 任务与运行
  SUCCEEDED: { tone: 'success', label: '已成功', Icon: CheckCircle2 },
  PASSED: { tone: 'success', label: '通过', Icon: CheckCircle2 },
  FAILED: { tone: 'danger', label: '失败', Icon: XCircle },
  CANCELLED: { tone: 'warning', label: '已取消', Icon: Ban },
  CANCELLING: { tone: 'warning', label: '取消中', Icon: Ban },
  SKIPPED: { tone: 'neutral', label: '已跳过', Icon: MinusCircle },
  RUNNING: { tone: 'info', label: '执行中', Icon: Loader2 },
  QUEUED: { tone: 'info', label: '排队中', Icon: Hourglass },
  PENDING: { tone: 'warning', label: '待处理', Icon: Clock },
  PENDING_APPROVAL: { tone: 'warning', label: '待审批', Icon: ShieldCheck },
  PENDING_REVIEW: { tone: 'warning', label: '待审核', Icon: ShieldCheck },
  BLOCKED: { tone: 'danger', label: '被阻止', Icon: AlertTriangle },
  TIMED_OUT: { tone: 'danger', label: '超时', Icon: AlertTriangle },

  // 审批与审核
  PLAN_APPROVED: { tone: 'success', label: '已批准计划复用', Icon: ShieldCheck },
  APPROVED: { tone: 'success', label: '已批准', Icon: ShieldCheck },
  CONFIRMED: { tone: 'success', label: '已确认', Icon: CheckCircle2 },
  REVIEWED: { tone: 'success', label: '已审核', Icon: CheckCircle2 },
  REJECTED: { tone: 'danger', label: '已驳回', Icon: XCircle },
  PROPOSED: { tone: 'warning', label: '待确认', Icon: CircleDashed },
  STALE: { tone: 'warning', label: '已失效', Icon: AlertTriangle },
  UNAVAILABLE: { tone: 'neutral', label: '不可用', Icon: MinusCircle },
  DRAFT: { tone: 'neutral', label: '草稿', Icon: CircleDashed },
  INDEX_READY: { tone: 'success', label: '已索引', Icon: CheckCircle2 },
  KNOWLEDGE_DRAFT: { tone: 'warning', label: '待审核', Icon: ShieldCheck },
  PUBLISHED: { tone: 'success', label: '已发布', Icon: CheckCircle2 },
  SUPERSEDED: { tone: 'neutral', label: '历史版本', Icon: Clock },
  WITHDRAWN: { tone: 'neutral', label: '已撤回', Icon: MinusCircle },

  // 证据与清理
  COMPLETE: { tone: 'success', label: '完整', Icon: CheckCircle2 },
  PARTIAL: { tone: 'warning', label: '不完整', Icon: AlertTriangle },
  MISSING: { tone: 'danger', label: '缺失', Icon: XCircle },
  CLEANED: { tone: 'success', label: '已清理', Icon: CheckCircle2 },
  LEAKED: { tone: 'danger', label: '有残留', Icon: AlertTriangle },
  OBSERVED: { tone: 'info', label: '已观测', Icon: CheckCircle2 },
  UNKNOWN: { tone: 'warning', label: '未明', Icon: HelpCircle },
  NONE: { tone: 'neutral', label: '无', Icon: MinusCircle },

  // 项目与环境
  ACTIVE: { tone: 'success', label: '启用', Icon: CheckCircle2 },
  DISABLED: { tone: 'neutral', label: '停用', Icon: MinusCircle },
  ARCHIVED: { tone: 'neutral', label: '已归档', Icon: MinusCircle },
}

export function statusTone(status: string | null | undefined): Tone {
  if (!status) return 'neutral'
  return SPECS[status.toUpperCase()]?.tone ?? 'neutral'
}

export function StatusBadge({
  status,
  title,
}: {
  status: string | null | undefined
  title?: string
}) {
  if (!status) return <span className="muted micro">—</span>
  const key = status.toUpperCase()
  const spec = SPECS[key]
  const tone = spec?.tone ?? 'neutral'
  const Icon = spec?.Icon ?? HelpCircle
  // 未登记的状态原样显示原始值，避免把未知语义翻译错。
  const label = spec ? spec.label : status

  return (
    <span className={`badge badge--${tone}`} title={title ?? status}>
      <span className="badge__icon" aria-hidden>
        <Icon size={12} />
      </span>
      {label}
      {spec && spec.label !== status ? (
        <span className="visually-hidden">（后端状态 {status}）</span>
      ) : null}
    </span>
  )
}
