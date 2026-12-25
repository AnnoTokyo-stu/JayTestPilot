type Props = { source: string; change: (source: string) => void }

export function JmeterEditor({ source, change }: Props) {
  const doc = new DOMParser().parseFromString(source, 'application/xml')
  if (doc.querySelector('parsererror') || doc.documentElement.tagName !== 'jmeterTestPlan') {
    return <p role="alert">无法读取 JMX，请检查 XML 格式。</p>
  }
  const groups = Array.from(doc.querySelectorAll('ThreadGroup'))
  const save = () => change(new XMLSerializer().serializeToString(doc))
  function field(parent: Element, name: string, label: string, min: number, max: number) {
    const prop = parent.querySelector(`[name="${name}"]`)
    if (!prop) return null
    return <label key={name}>{label}<input className="input" type="number" min={min} max={max}
      value={prop.textContent ?? ''} onChange={event => {
        prop.textContent = event.target.value
        save()
      }} /></label>
  }
  return <section className="stack">
    <p className="small">每次修改都需要重新预检和审批。持续时间是上限，任一组未完成预计采样会判为失败。</p>
    {groups.map((group, i) => {
      const tree = group.nextElementSibling
      const scheduler = group.querySelector('[name="ThreadGroup.scheduler"]')
      const scheduled = scheduler?.textContent === 'true'
      return <fieldset className="stack" key={i}>
        <legend>线程组 {i + 1} · {group.getAttribute('testname')}</legend>
        <div className="row">
          {field(group, 'ThreadGroup.num_threads', '线程数', 1, 5)}
          {field(group, 'ThreadGroup.ramp_time', '启动秒数', 0, 30)}
          {field(group, 'LoopController.loops', '循环次数', 1, 200)}
          <label><input type="checkbox" checked={scheduled} onChange={e => {
            for (const [name, value] of Object.entries({
              scheduler: String(e.target.checked), delay: '0', duration: e.target.checked ? '10' : '0',
            })) {
              const key = 'ThreadGroup.' + name
              const node = group.querySelector(`[name="${key}"]`) ??
                doc.createElement(name === 'scheduler' ? 'boolProp' : 'stringProp')
              node.setAttribute('name', key)
              node.textContent = value
              group.appendChild(node)
            }
            save()
          }} />启用调度</label>
          {scheduled && field(group, 'ThreadGroup.delay', '延迟秒数', 0, 30)}
          {scheduled && field(group, 'ThreadGroup.duration', '持续秒数', 1, 60)}
        </div>
        {tree && field(tree, 'ConstantTimer.delay', '固定等待毫秒', 0, 1000)}
        {Array.from(tree?.querySelectorAll('HTTPSamplerProxy') ?? []).map((sampler, index) => {
          const path = sampler.querySelector('[name="HTTPSampler.path"]')
          return path && <label key={index}>{sampler.getAttribute('testname')} 请求路径
            <input className="input" value={path.textContent ?? ''} onChange={e => {
              path.textContent = e.target.value
              save()
            }} /></label>
        })}
      </fieldset>
    })}
    <a className="btn" download="review.jmx"
      href={'data:application/xml;charset=utf-8,' + encodeURIComponent(source)}>下载编辑后 JMX</a>
    <details><summary>查看原始计划</summary><pre>{source}</pre></details>
  </section>
}
