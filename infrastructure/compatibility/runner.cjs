// Only an approved manifest reaches stdin. Export numeric evidence, never response bodies.
const http = require('node:http')
const fs = require('node:fs')
const { execFile } = require('node:child_process')
const execute = require('node:util').promisify(execFile)

async function collection(job) {
  const newman = require('newman')
  const data = JSON.parse(job.source)
  if (job.index !== null) data.item = [data.item[job.index]]
  const summary = await new Promise((resolve, reject) => {
    newman.run({
      collection: data, environment: job.environment, iterationData: job.rows,
      ignoreRedirects: true, timeoutRequest: 5000, timeoutScript: 1500,
      reporters: [], silent: true
    }, (error, result) => error ? reject(error) : resolve(result.run))
  })
  const steps = summary.executions.map((entry, index) => ({
    request: job.index ?? index % data.item.length,
    iteration: entry.cursor.iteration,
    status: entry.response?.code ?? 0,
    elapsed: entry.response?.responseTime ?? 0,
    assertions: (entry.assertions ?? []).map(assertion => ({
      name: assertion.assertion, passed: !assertion.error
    }))
  }))
  const complete = steps.length === job.rows.length * data.item.length
  const failed = summary.failures.length + Number(!complete || steps.some(step => !step.status))
  return {steps, failed, samples: steps.length, assertions: summary.stats.assertions.total}
}

async function plan(job) {
  fs.writeFileSync('test.jmx', job.source)
  if (job.csv) fs.writeFileSync(job.filename, job.csv)
  await execute(process.env.JAVA_BIN, [
    '-Xms32m', '-Xmx192m', '-XX:ActiveProcessorCount=1', '-Djava.awt.headless=true',
    '-Duser.home=/tmp', '-jar', '/opt/jmeter/bin/ApacheJMeter.jar',
    '-n', '-t', 'test.jmx', '-l', 'result.jtl', '-j', 'jmeter.log',
    '-Jjmeter.save.saveservice.assertion_results_failure_message=false',
    '-Jjmeter.save.saveservice.url=false', '-Jjmeter.save.saveservice.response_message=false',
    '-Jjmeter.save.saveservice.thread_name=false', '-Jjmeter.save.saveservice.label=false'
  ])
  const [header, ...lines] = fs.readFileSync('result.jtl', 'utf8').trim().split(/\r?\n/)
  const keys = header.split(',')
  const fields = ['timeStamp', 'elapsed', 'responseCode', 'success']
  const rows = lines.map(line => {
    const cells = line.split(',')
    const values = fields.map(key => cells[keys.indexOf(key)])
    if (!/^\d+,\d+,\d{3},(true|false)$/.test(values.join(','))) throw Error('Invalid sample')
    return values.join(',')
  })
  return {jtl: [fields.join(','), ...rows].join('\n') + '\n'}
}

// Preserve the approved loopback address in the original JMX. Forward only to the selected SUT.
function forward(origin) {
  return http.createServer((req, res) => {
    if (!['GET', 'HEAD'].includes(req.method)) { res.writeHead(405); res.end(); return }
    const upstream = http.request(origin + req.url, {method: req.method, headers: req.headers.authorization
      ? {authorization: req.headers.authorization} : {}}, response => {
      res.writeHead(response.statusCode, {'content-type': 'application/json'})
      response.pipe(res)
    })
    upstream.on('error', () => { res.writeHead(502); res.end() })
    upstream.end()
  })
}

require('node:readline').createInterface({input: process.stdin}).once('line', async line => {
  const job = JSON.parse(line)
  const server = forward(job.origin)
  server.listen(18975, '127.0.0.1', async () => {
    try {
      const result = await (job.kind === 'postman' ? collection(job) : plan(job))
      process.stdout.write('JTP_RESULT ' + JSON.stringify(result) + '\n', () => process.exit(0))
    } catch {
      process.exit(1)
    }
  })
})
