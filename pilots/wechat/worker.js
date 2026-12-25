'use strict'
const automator = require('miniprogram-automator')

function requireStep(value) {
  if (!value) throw Error('Unexpected pilot state')
}

async function run(call, port) {
  requireStep(Number.isInteger(port) && port >= 1024 && port <= 65535)
  const row = await call('claim', {})
  const start = Date.now()
  const {wechat, kind, timeout_seconds} = row.scenario
  let expired = false
  const deadline = start + timeout_seconds * 1000
  const trace = []
  const body = {trace, outcome: 'DRIVER_ERROR', cleanup: 'UNCONFIRMED'}
  let app, page, armed = false
  let stage = 'approval'
  async function bounded(op, end = deadline) {
    const remaining = end - Date.now()
    if (remaining <= 0) throw Error('Deadline')
    let timer
    try {
      return await Promise.race([op(), new Promise((_, reject) => {
        timer = setTimeout(() => {
          expired = true
          reject(Error('Deadline'))
        }, remaining)
      })])
    } finally {
      clearTimeout(timer)
    }
  }
  async function check() {
    const lease = await bounded(() => call('lease'))
    if (lease.cancel_requested) {
      body.outcome = 'CANCELLED'
      throw Error('Cancelled')
    }
    requireStep(lease.state === 'RUNNING')
  }
  async function identity() {
    const current = await app.currentPage()
    requireStep(current && current.path === 'pages/pilot/cart' && (!page || current.id === page.id))
    const meta = await current.data('pilot')
    requireStep(meta && meta.version === wechat.version && meta.build === wechat.package_sha256 &&
      meta.testLogin === true)
    return current
  }
  async function count() {
    const value = await (await page.$('#count')).text()
    requireStep(/^(0|[1-9][0-9]?|100)$/.test(value))
    return Number(value)
  }
  try {
    requireStep(kind === 'WECHAT' && wechat && row.digest && row.digest === row.approved_digest)
    await check()
    stage = 'connect'
    app = await bounded(() => automator.connect({wsEndpoint: 'ws://127.0.0.1:' + port}))
    stage = 'page/version/login'
    page = await bounded(identity)
    body.device_sha256 = wechat.package_sha256
    stage = 'initial cart'
    requireStep(await bounded(count) === 0)
    armed = true
    trace.push('OPENED')
    for (const step of wechat.recording) {
      stage = 'add ' + trace.length
      requireStep(step === 'INCREMENTED')
      await check()
      await bounded(identity)
      const button = await bounded(() => page.$('#add'))
      await bounded(() => button.tap())
      trace.push(step)
    }
    stage = 'observe'
    await check()
    await bounded(identity)
    const observed = await bounded(count)
    stage = 'screenshot'
    const image = await bounded(() => app.screenshot())
    requireStep(typeof image === 'string' && image.startsWith('iVBORw0KGgo') &&
      Buffer.byteLength(image, 'base64') <= 2097152)
    body.screenshot_b64 = image
    body.observed_count = observed
    body.outcome = 'OBSERVED'
    trace.push('OBSERVED')
  } catch {
    if ((expired || Date.now() >= deadline) && body.outcome !== 'CANCELLED') body.outcome = 'TIMEOUT'
    console.error('WeChat pilot:', stage, body.outcome)
  } finally {
    const end = Date.now() + 5000
    let reset = false
    try {
      if (armed) {
        await bounded(identity, end)
        const clear = await bounded(() => page.$('#reset'), end)
        await bounded(() => clear.tap(), end)
        reset = await bounded(count, end) === 0
      }
    } catch { console.error('WeChat pilot: reset failed') }
    if (app) {
      try {
        await bounded(() => app.disconnect(), Date.now() + 1500)
        if (reset && body.outcome !== 'TIMEOUT') {
          trace.push('CLEANED')
          body.cleanup = 'VERIFIED'
        }
      } catch { console.error('WeChat pilot: disconnect failed') }
    }
  }
  body.elapsed_ms = Math.min(120000, Date.now() - start)
  try {
    return await call('complete', body)
  } catch (error) {
    if (error.status !== 400 || !body.screenshot_b64) throw error
    console.error('WeChat pilot: evidence rejected')
    delete body.screenshot_b64
    delete body.observed_count
    body.outcome = 'DRIVER_ERROR'
    return call('complete', body)
  }
}

async function main() {
  const {JTP_API, JTP_PROJECT, JTP_RUN, JTP_TOKEN, JTP_WECHAT_PORT} = process.env
  const origin = new URL(JTP_API)
  requireStep(origin.origin === JTP_API && (origin.protocol === 'https:' ||
    (origin.protocol === 'http:' && origin.hostname === '127.0.0.1')))
  requireStep(/^proj_[a-zA-Z0-9]+$/.test(JTP_PROJECT) && /^pilot_[a-zA-Z0-9]+$/.test(JTP_RUN) && JTP_TOKEN)
  const prefix = JTP_API + '/api/v1/synthetic-pilot-worker/' + JTP_RUN + '/'
  const result = await run(async (action, body) => {
    const response = await fetch(prefix + action + '?project_id=' + JTP_PROJECT, {
      redirect: 'error', signal: AbortSignal.timeout(5000), method: body ? 'POST' : 'GET',
      headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + JTP_TOKEN},
      body: JSON.stringify(body)
    })
    if (!response.ok) throw Object.assign(Error('Worker request failed'), {status: response.status})
    return response.json()
  }, Number(JTP_WECHAT_PORT))
  console.log(result.state, result.result?.reason, result.result?.cleanup)
  return result.state === 'SUCCEEDED' ? 0 : 1
}

module.exports = {run}
if (require.main === module) main().then(code => process.exit(code), () => {
  console.error('WeChat worker failed. Check lease and fixture before reuse.')
  process.exit(2)
})
