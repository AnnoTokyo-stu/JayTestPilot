/* 页面共用的上下文守卫与缺省页。 */

import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { FolderKanban, Server } from 'lucide-react'
import { useUi } from '../app/store'
import { Card } from '../components/Primitives'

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

/** 未匹配路由。 */
export function NotFoundPage() {
  return (
    <Card>
      <div className="state">
        <span className="state__title">页面不存在</span>
        <span className="state__msg">请检查地址，或从工作台选择其他功能。</span>
        <Link to="/" className="btn btn--sm btn--primary">
          回到工作台
        </Link>
      </div>
    </Card>
  )
}
