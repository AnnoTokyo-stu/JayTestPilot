'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const {once} = require('node:events')
const {Server} = require('ws')
const {run} = require('./worker')
const image = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
const build = 'b'.repeat(64)
for (const mode of ['pass','logout','version','build','dirty','cancel','reset','missing','timeout','mismatch','replay','rejected']) {
  test(mode, async t => {
    const server = new Server({host:'127.0.0.1',port:0})
    t.after(() => {
      for (const socket of server.clients) socket.terminate()
      server.close()
    })
    await once(server, 'listening')
    let count = mode === 'dirty' ? 1 : 0
    const taps = []
    const meta = {testLogin: mode !== 'logout', version: mode === 'version' ? 'old' : 'cart-v1',
      build: mode === 'build' ? 'a'.repeat(64) : build}
    server.on('connection', socket => socket.on('message', raw => {
      const {id,method,params} = JSON.parse(raw)
      let result = {}
      switch (method) {
        case 'Tool.getInfo': result.SDKVersion = '3.1.0'; break
        case 'App.getCurrentPage': result = {pageId:1,path:'pages/pilot/cart',query:{}}; break
        case 'Page.getData': result.data = meta; break
        case 'Page.getElement':
          if (mode === 'missing' && params.selector === '#add') {
            socket.send(JSON.stringify({id,error:{message:'missing'}}))
            return
          }
          result = {elementId:params.selector,tagName:'view'}; break
        case 'Element.getDOMProperties': result.properties = [String(count)]; break
        case 'Element.tap':
          taps.push(params.elementId)
          if (params.elementId === '#reset' && mode !== 'reset') count = 0
          if (params.elementId === '#add') {
            if (mode === 'timeout') return
            if (mode !== 'mismatch' || !count) count++
          }
          break
        case 'App.captureScreenshot': result.data = image; break
        default: assert.fail(method)
      }
      socket.send(JSON.stringify({id,result}))
    }))
    let submissions = 0
    const body = await run(async (action, data) => {
      if (action === 'claim') return {digest:'d',approved_digest:'d',scenario:{
        kind:'WECHAT',timeout_seconds:mode === 'timeout' ? 2 : 10,
        wechat:{version:'cart-v1',package_sha256:build,recording:['INCREMENTED','INCREMENTED']}}}
      if (action === 'lease') return {state:'RUNNING',cancel_requested:mode === 'cancel' && count === 1}
      assert.equal(action,'complete')
      if (mode === 'rejected' && ++submissions === 1) {
        assert.equal(data.screenshot_b64,image)
        throw Object.assign(Error('Rejected'),{status:400})
      }
      return data
    },server.address().port)
    if (['logout','version','build','dirty'].includes(mode)) {
      assert.deepEqual(taps,[])
      assert.equal(body.outcome,'DRIVER_ERROR')
      assert.equal(body.cleanup,'UNCONFIRMED')
      assert.equal(body.screenshot_b64,undefined)
      return
    }
    assert.equal(taps.at(-1),'#reset')
    assert.equal(body.cleanup,['reset','timeout'].includes(mode) ? 'UNCONFIRMED' : 'VERIFIED')
    if (mode !== 'reset') assert.equal(count,0)
    if (mode === 'rejected') {
      assert.equal(submissions,2)
      assert.equal(body.outcome,'DRIVER_ERROR')
      assert.equal(body.observed_count,undefined)
      assert.equal(body.screenshot_b64,undefined)
    } else if (mode === 'cancel') {
      assert.deepEqual(taps,['#add','#reset'])
      assert.equal(body.outcome,'CANCELLED')
    } else if (mode === 'missing') assert.equal(body.outcome,'DRIVER_ERROR')
    else if (mode === 'timeout') assert.equal(body.outcome,'TIMEOUT')
    else {
      assert.equal(body.outcome,'OBSERVED')
      assert.equal(body.observed_count,mode === 'mismatch' ? 1 : 2)
      assert.equal(body.screenshot_b64,image)
      assert.equal(body.device_sha256,build)
    }
  })
}
