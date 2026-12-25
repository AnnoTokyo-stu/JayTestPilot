import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { request } from '../api/client'
import { findModule } from '../app/modules'
import { Card, DefList, PageHeader } from '../components/Primitives'
import { EmptyState, ErrorState, LoadingState } from '../components/States'
import { StatusBadge } from '../components/StatusBadge'
import { RequireProject } from './Shared'

type Build = {
  id: string
  platform: 'github' | 'jenkins'
  pipeline: string
  build: string
  attempt: number
  status: 'PENDING' | 'PASSED' | 'FAILED' | 'CANCELLED' | 'ERROR'
  commit: string
  build_url: string
  evidence_url: string | null
  run_id: string | null
  updated_at: string
  junit: { tests: number; failures: number; errors: number; skipped: number } | null
}

function BuildList({ projectId }: { projectId: string }) {
  const [page, setPage] = useState(1)
  const query = useQuery({
    queryKey: ['ci-builds', projectId, page],
    queryFn: () => request<{ items: Build[]; has_more: boolean }>('/ci-builds', {
      query: { project_id: projectId, page },
    }),
  })
  return <Card title="外部构建">
    {query.error ? <ErrorState error={query.error} onRetry={() => void query.refetch()} />
      : !query.data ? <LoadingState />
        : query.data.items.length === 0 ? <EmptyState title="暂无构建回传" />
          : <div className="stack">
            {query.data.items.map((build) => <section key={build.id} className="stack stack--tight">
              <div className="row">
                {build.status === 'PENDING' ? <span className="small">待回传</span>
                  : <StatusBadge status={build.status} />}
                <a className="soft-wrap" href={build.build_url} target="_blank" rel="noreferrer">
                  {build.pipeline} #{build.build} · 第 {build.attempt} 次
                </a>
              </div>
              <p className="small muted">{build.platform === 'github' ? 'GitHub Actions' : 'Jenkins'}
                {' · '}{new Date(build.updated_at).toLocaleString('zh-CN')}{' · '}
                <code>{build.commit.slice(0, 12)}</code>
              </p>
              {build.junit && <p className="small">测试 {build.junit.tests} 项，失败 {build.junit.failures} 项，
                错误 {build.junit.errors} 项，跳过 {build.junit.skipped} 项</p>}
              <div className="row">
                {build.evidence_url && <a href={build.evidence_url} target="_blank" rel="noreferrer">构建证据</a>}
                {build.run_id && <Link to={`/exec/runs/${build.run_id}?project=${projectId}`}>关联运行</Link>}
              </div>
            </section>)}
            {(page > 1 || query.data.has_more) && <div className="row">
              <button type="button" className="btn" disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</button>
              <button type="button" className="btn" disabled={!query.data.has_more} onClick={() => setPage(page + 1)}>下一页</button>
            </div>}
          </div>}
  </Card>
}

export function CiIntegrationPage() {
  return <>
    <PageHeader module={findModule('system.cicd')!} />
    <RequireProject>{({ projectId }) => <BuildList key={projectId} projectId={projectId} />}</RequireProject>
    <Card title="运行验收">
      <p className="small">在可访问 Docker 的 Linux 检出中执行。</p>
      <pre className="soft-wrap">bash scripts/ci-check.sh{'\n'}bash scripts/ci-acceptance.sh</pre>
    </Card>
    <Card title="流水线入口">
      <DefList items={[
        ['GitHub Actions', <code>.github/workflows/ci.yml</code>],
        ['Jenkins', <code>Jenkinsfile</code>],
        ['运行证据', <code>artifacts/ci/run-*</code>],
        ['REST 与 MCP 契约', <code>contracts/openapi.json · contracts/mcp-tools.json</code>],
      ]} />
    </Card>
  </>
}
