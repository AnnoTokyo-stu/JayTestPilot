/* 页面共用的上下文守卫与路线图页。 */

import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { FolderKanban, Map, Server } from 'lucide-react'
import { useUi } from '../app/store'
import type { ModuleDefinition } from '../app/modules'
import { MODULES, STATUS_LABEL } from '../app/modules'
import { Card, PageHeader } from '../components/Primitives'
import { GapNotice } from '../components/States'

/** 需要项目作用域的页面统一用它兜底，避免向后端发缺少 project_id 的请求。 */
export function RequireProject({
  children,
  needEnvironment,
}: {
  children: (ctx: { projectId: string; environmentId: string | null }) => ReactNode
  needEnvironment?: boolean
}) {
  const { projectId, environmentId } = useUi()

  if (!projectId) {
    return (
      <Card>
        <div className="state">
          <span className="state__icon" aria-hidden>
            <FolderKanban size={20} />
          </span>
          <span className="state__title">请先选择项目</span>
          <span className="state__msg">
            在顶部选择项目，或先创建一个项目。
          </span>
          <Link to="/projects" className="btn btn--sm">
            前往项目与环境页
          </Link>
        </div>
      </Card>
    )
  }

  if (needEnvironment && !environmentId) {
    return (
      <Card>
        <div className="state">
          <span className="state__icon" aria-hidden>
            <Server size={20} />
          </span>
          <span className="state__title">请先选择环境</span>
          <span className="state__msg">
            本页需要环境上下文才能发起任务。请用顶部的环境选择器指定环境，或先在项目与环境页新建一个。
          </span>
          <Link to="/projects" className="btn btn--sm">
            管理环境
          </Link>
        </div>
      </Card>
    )
  }

  return <>{children({ projectId, environmentId })}</>
}

/** PLANNED 模块的统一路线图页：展示目标、阶段与依赖，不伪造功能（V1.0 §3.4）。 */
export function RoadmapPage({ module }: { module: ModuleDefinition }) {
  const sameGroup = MODULES.filter(
    (m) => m.group === module.group && m.id !== module.id && !m.hidden,
  )

  return (
    <>
      <PageHeader module={module} />

      <Card>
        <div className="state">
          <span className="state__icon" aria-hidden>
            <Map size={20} />
          </span>
          <span className="state__title">暂未开放执行</span>
          <span className="state__msg">接入前需准备小程序项目访问权限和微信开发者工具。</span>
        </div>
      </Card>

      {module.restGaps && module.restGaps.length > 0 ? (
        <GapNotice items={module.restGaps} title="依赖与前置条件" />
      ) : null}

      {sameGroup.length > 0 ? (
        <Card title="同组其它模块" hint="已开放的模块可以直接使用。">
          <div className="stack stack--tight">
            {sameGroup.map((m) => (
              <div className="row row--between" key={m.id}>
                <Link to={m.route}>{m.title}</Link>
                <span className="row" style={{ gap: 'var(--sp-2)' }}>
                  <span
                    className={`badge badge--${
                      m.status === 'ACTIVE' ? 'success' : m.status === 'PREVIEW' ? 'accent' : 'info'
                    }`}
                  >
                    {STATUS_LABEL[m.status]}
                  </span>
                </span>
              </div>
            ))}
          </div>
        </Card>
      ) : null}
    </>
  )
}

/** 未匹配路由。 */
export function NotFoundPage() {
  return (
    <Card>
      <div className="state">
        <span className="state__title">页面不存在</span>
        <span className="state__msg">该路径不在模块注册表中。</span>
        <Link to="/" className="btn btn--sm btn--primary">
          回到工作台
        </Link>
      </div>
    </Card>
  )
}
