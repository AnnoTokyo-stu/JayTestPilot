import { lazy, Suspense } from 'react'
import { createBrowserRouter } from 'react-router-dom'
import { AppShell } from '../shell/AppShell'
import { MODULES } from './modules'
import { NotFoundPage, RoadmapPage } from '../pages/Shared'
import { WorkbenchPage } from '../pages/Workbench'

const HelpPage = lazy(() => import('../pages/Help').then(m => ({ default: m.HelpPage })))
const AndroidPage = lazy(() => import('../pages/Pilot').then(m => ({ default: m.AndroidPage })))
const TcpPage = lazy(() => import('../pages/Pilot').then(m => ({ default: m.TcpPage })))
const ProjectsPage = lazy(() => import('../pages/Projects').then(m => ({ default: m.ProjectsPage })))
const DocumentsPage = lazy(() => import('../pages/Documents').then(m => ({ default: m.DocumentsPage })))
const CoveragePage = lazy(() => import('../pages/Requirements').then(m => ({ default: m.CoveragePage })))
const RequirementsPage = lazy(() => import('../pages/Requirements').then(m => ({ default: m.RequirementsPage })))
const CasesPage = lazy(() => import('../pages/Cases').then(m => ({ default: m.CasesPage })))
const ApiSpecsPage = lazy(() => import('../pages/ApiSpecs').then(m => ({ default: m.ApiSpecsPage })))
const ApiDependenciesPage = lazy(() => import('../pages/ApiDependencies').then(m => ({ default: m.ApiDependenciesPage })))
const ApiFlowsPage = lazy(() => import('../pages/ApiFlows').then(m => ({ default: m.ApiFlowsPage })))
const ApiFixturesPage = lazy(() => import('../pages/ApiFixtures').then(m => ({ default: m.ApiFixturesPage })))
const WebSnapshotsPage = lazy(() => import('../pages/WebSnapshots').then(m => ({ default: m.WebSnapshotsPage })))
const WebScriptsPage = lazy(() => import('../pages/WebScripts').then(m => ({ default: m.WebScriptsPage })))
const SuitesPage = lazy(() => import('../pages/Suites').then(m => ({ default: m.SuitesPage })))
const PlansPage = lazy(() => import('../pages/Plans').then(m => ({ default: m.PlansPage })))
const ExecTasksPage = lazy(() => import('../pages/ExecTasks').then(m => ({ default: m.ExecTasksPage })))
const RunDetailPage = lazy(() => import('../pages/RunDetail').then(m => ({ default: m.RunDetailPage })))
const AgentTasksPage = lazy(() => import('../pages/AgentTasks').then(m => ({ default: m.AgentTasksPage })))
const IntegrationsPage = lazy(() => import('../pages/Integrations').then(m => ({ default: m.IntegrationsPage })))
const AccessPage = lazy(() => import('../pages/Settings').then(m => ({ default: m.AccessPage })))
const SettingsPage = lazy(() => import('../pages/Settings').then(m => ({ default: m.SettingsPage })))
const KnowledgeLibraryPage = lazy(() => import('../pages/KnowledgeLibrary').then(m => ({ default: m.KnowledgeLibraryPage })))
const SkillsPage = lazy(() => import('../pages/Skills').then(m => ({ default: m.SkillsPage })))
const EvaluationPage = lazy(() => import('../pages/Evaluation').then(m => ({ default: m.EvaluationPage })))
const QualityTrendsPage = lazy(() => import('../pages/QualityTrends').then(m => ({ default: m.QualityTrendsPage })))
const ModelCallsPage = lazy(() => import('../pages/ModelCalls').then(m => ({ default: m.ModelCallsPage })))
const ModelConfigPage = lazy(() => import('../pages/ModelConfig').then(m => ({ default: m.ModelConfigPage })))
const CiIntegrationPage = lazy(() => import('../pages/CiIntegration').then(m => ({ default: m.CiIntegrationPage })))
const DefectsPage = lazy(() => import('../pages/Defects').then(m => ({ default: m.DefectsPage })))
const CollectionsPage = lazy(() => import('../pages/NativeAssets').then(m => ({ default: m.CollectionsPage })))
const JmeterPage = lazy(() => import('../pages/NativeAssets').then(m => ({ default: m.JmeterPage })))
const PerformancePage = lazy(() => import('../pages/Performance').then(m => ({ default: m.PerformancePage })))
const CollaborationPage = lazy(() => import('../pages/Collaboration').then(m => ({ default: m.CollaborationPage })))

/** 已实现的页面组件按模块 id 注册；未注册的模块一律渲染路线图页。 */
const PAGES: Record<string, React.ComponentType> = {
  'workbench.overview': WorkbenchPage,
  'workbench.help': HelpPage,
  'ext.app': AndroidPage,
  'ext.protocols': TcpPage,
  'project.list': ProjectsPage,
  'design.documents': DocumentsPage,
  'design.requirements': RequirementsPage,
  'design.cases': CasesPage,
  'api.specs': ApiSpecsPage,
  'api.dependencies': ApiDependenciesPage,
  'api.flows': ApiFlowsPage,
  'api.fixtures': ApiFixturesPage,
  'web.snapshots': WebSnapshotsPage,
  'web.scripts': WebScriptsPage,
  'manage.suites': SuitesPage,
  'manage.plans': PlansPage,
  'manage.coverage': CoveragePage,
  'exec.tasks': ExecTasksPage,
  'exec.run': RunDetailPage,
  'exec.trends': QualityTrendsPage,
  'ai.models': ModelCallsPage,
  'ai.model-config': ModelConfigPage,
  'ai.agent': AgentTasksPage,
  'ai.knowledge': KnowledgeLibraryPage,
  'ai.skills': SkillsPage,
  'ai.evaluation': EvaluationPage,
  'system.integrations': IntegrationsPage,
  'system.cicd': CiIntegrationPage,
  'ext.defects': DefectsPage,
  'api.collections': CollectionsPage,
  'ext.jmeter': JmeterPage,
  'ext.perf': PerformancePage,
  'ext.multiagent': CollaborationPage,
  'system.settings': SettingsPage,
  'system.access': AccessPage,
}

export const router = createBrowserRouter([
  {
    path: '/',
    element: <AppShell />,
    children: [
      ...MODULES.map((m) => {
        const Page = PAGES[m.id]
        return {
          // createBrowserRouter 的子路由不要前导斜杠
          path: m.route === '/' ? undefined : m.route.replace(/^\//, ''),
          index: m.route === '/' ? true : undefined,
          element: Page ? (
            <Suspense fallback={<p role="status">正在加载{m.title}…</p>}><Page /></Suspense>
          ) : <RoadmapPage module={m} />,
          errorElement: <section role="alert">
            <h1>{m.title}加载失败</h1>
            <button type="button" className="btn" onClick={() => window.location.reload()}>重新加载</button>
          </section>,
        }
      }),
      { path: '*', element: <NotFoundPage /> },
    ],
  },
])
