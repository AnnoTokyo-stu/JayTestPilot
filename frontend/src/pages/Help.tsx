import { Link, useSearchParams } from 'react-router-dom'
import { findModule } from '../app/modules'
import { Card, PageHeader } from '../components/Primitives'

type Guide = {
  id: string; title: string; steps: string[]; route: string; action: string
  commands?: string; image?: string; caption?: string
}

const edition = '6.1'
const guides: Guide[] = [
  {
    id: 'setup', title: '安装与启动', route: '/projects', action: '创建项目与环境',
    steps: [
      '在 Linux x86-64 主机准备 Docker Engine、Compose 2.24.4 或以上版本、Bash、npm、curl、unzip 和 GNU coreutils。确认当前用户能访问 Docker 套接字。',
      '从仓库根目录依次执行下列命令。首次构建会下载依赖和模型，演示部署会启动合成服务。就绪检查返回 ready 为 true 后打开 http://127.0.0.1:8080。',
      '在「项目与环境」新建项目，选中后新建环境。填写环境名称和基础地址 http://sut-a:8001，在顶部确认项目和环境。示例文件位于仓库 tests/fixtures/phase5 目录。'
    ],
    commands: 'bash scripts/build-native-runners.sh\nexport JTP_PERF_ENABLED=true\nbash scripts/deploy-linux.sh up --demo\ncurl -fsS http://127.0.0.1:8080/readyz',
  },
  {
    id: 'postman', title: '导入 Postman 集合与变量', route: '/api/collections', action: '打开 Postman 集合',
    steps: [
      '选择 pass.postman_collection.json、环境 environment.json 和迭代数据 items.csv。环境中的 base 覆盖集合默认地址，示例的回环目标会转发到已选合成环境。',
      '在「请求与脚本」和「环境变量」中检查 JSON。只运行首个请求时填入序号 1，批量运行时留空。第二个请求依赖首个请求提取的 saved 值，单独调试前需提供初值。',
      '点击「兼容预检」。确认所选请求可运行后，点击「冻结并提交审批」。按下方审批步骤执行。正常集合应有 4 个样本，两个迭代的 status 和 same item 均通过。'
    ],
    image: 'postman', caption: '核对集合、环境和迭代数据，再检查预检结果。',
  },
  {
    id: 'jmeter', title: '导入 JMeter 计划与 CSV', route: '/ext/jmeter', action: '打开 JMeter 计划',
    steps: [
      '选择 pass.jmx 并绑定 items.csv。首行 sku 为列名，后两行分别为 alpha、beta。绑定的数据行数至少等于线程数乘以循环次数。',
      '点击「兼容预检」，核对 1 个线程、启动 1 秒、2 次循环和预计 2 个样本。缺少文件时重新绑定 CSV。第三方插件、动态函数和非标准线程组需要另行评估。',
      '确认超时后冻结、审批并启动。正常运行应有 2 个样本，错误率为 0。查看吞吐量和 P95 延迟，点击「下载 JTL」检查原始采样。'
    ],
    image: 'jmeter', caption: '计划参数和 CSV 绑定决定预计采样数。',
  },
  {
    id: 'run', title: '审批、启动和取消运行', route: '/system/access', action: '查看当前权限',
    steps: [
      '在对应资产页的「版本与运行记录」选择运行编号，展开「冻结输入与审批摘要」，核对目标环境、原始资产、数据和参数。审核人确认后点击「批准此版本」。',
      '操作员点击「启动运行」。排队或运行中可以取消。若同一项目已有 k6 或 JMeter 任务，请等它结束后再启动性能任务。',
      '环境或参数改变后，点击「载入为新版本」，重新预检并提交审批。若缺少操作按钮，先检查当前项目角色。'
    ],
  },
  {
    id: 'failure', title: '排查断言失败与下载证据', route: '/ext/jmeter', action: '查看运行记录',
    steps: [
      '使用 fail.jmx 和 items.csv 演练。运行后应看到 2 个样本失败。展开冻结输入，查找断言期望值 404；下载 JTL，核对 responseCode 为 200、success 为 false。',
      '集合可用 fail.postman_collection.json 演练。按迭代和请求序号定位第 2 个请求的 status 断言。下载报告，核对两轮实际 HTTP 状态码和失败项。',
      '若没有采样，先下载日志核对终态与清理结果。TIMEOUT 表示超时，NATIVE_RUNNER_ERROR 时检查对应执行器镜像和 Worker。保留运行编号，修正输入后提交新版本。'
    ],
    image: 'failure', caption: '失败记录下可下载 JTL、报告和日志，按运行编号回查。',
  },
  {
    id: 'protocols', title: '核对回环协议与清理结果', route: '/ext/protocols', action: '查看 TCP 试点',
    steps: [
      '页面支持 TCP 计数试点。WebSocket 和 MQTT 仅在本地命令行回环验证，不能连接真实业务端点。',
      '在试点记录中核对协议、场景与审批摘要。重连场景只允许重发一次只读请求，MQTT 需重新订阅。',
      '核对清理状态 VERIFIED 与事件 DRAINED。若清理未确认，先检查会话与订阅，再提交新任务。',
    ],
  },
  {
    id: 'review', title: '确认 Agent 评测与开放范围', route: '/ext/multi-agent', action: '查看协作评测',
    steps: [
      '单 Agent 是默认流程。多 Agent 协作处于预览阶段，离线固定响应仅用于验证评测流程。',
      '对照准确率、证据一致性、P95 和 Token 计量。回退也计入成本，缺少真实账单时不能判断实际费用。',
    ],
  },
]

export function HelpPage() {
  const [params, setParams] = useSearchParams()
  const query = params.get('q') ?? ''
  const outdated = params.has('v') && params.get('v') !== edition
  const words = query.toLowerCase().trim().split(/\s+/)
  const matches = guides.filter(guide => {
    const text = [guide.title, ...guide.steps, guide.commands, guide.caption].join(' ').toLowerCase()
    return words.every(word => text.includes(word))
  })
  const active = matches.find(item => item.id === params.get('topic')) ?? matches[0]
  return <>
    <PageHeader module={findModule('workbench.help')!} />
    <div className="help-layout">
      <nav aria-label="帮助目录" className="stack stack--tight">
        <span className="small muted" role="status">帮助版本 {edition} · {matches.length} 篇</span>
        <input className="input" type="search" aria-label="搜索帮助" placeholder="搜索帮助，如 CSV、断言"
          value={query} onChange={e => setParams({ v: edition, q: e.target.value }, { replace: true })} />
        {matches.map(item => <Link key={item.id} aria-current={item === active ? 'page' : undefined}
          to={'/help?' + new URLSearchParams({ v: edition, q: query, topic: item.id })}>{item.title}</Link>)}
      </nav>
      {active ? <Card title={active.title} actions={<Link to={active.route}>{active.action}</Link>}>
        {outdated && <p role="status">链接中的帮助版本不可用，当前显示版本 {edition}。</p>}
        <ol className="help-steps">{active.steps.map((step, i) => <li key={step}>{step}
          {active.commands && i === 1 && <pre>{active.commands}</pre>}
        </li>)}</ol>
        {active.image && <figure key={active.id} className="help-figure">
          <a href={'/guide-images/' + active.image + '.png'} target="_blank" rel="noreferrer">
            <img src={'/guide-images/' + active.image + '.png'} alt={active.caption} />
          </a>
          <figcaption className="small muted">{active.caption} 点击图片查看原图。</figcaption>
        </figure>}
      </Card> : <Card title="没有匹配的帮助文章">
        <button className="btn" onClick={() => setParams({})}>清除搜索</button>
      </Card>}
    </div>
  </>
}
