// Juice Shop v20.5.0 calls listen(port, callback) without a host.
const { Server } = require('node:net')
const listen = Server.prototype.listen
const fetch = globalThis.fetch

// The release probes optional external services during startup. This fixture has none.
globalThis.fetch = function (input, options) {
  const url = new URL(input instanceof Request ? input.url : input)
  if (url.origin !== 'http://127.0.0.1:' + process.env.PORT) {
    return Promise.reject(new Error('Outbound fetch disabled for the Juice Shop fixture'))
  }
  return fetch(input, { ...options, redirect: 'error' })
}

Server.prototype.listen = function (port, callback) {
  if (String(port) !== process.env.PORT || typeof callback !== 'function') {
    throw new Error('Unexpected Juice Shop listener signature')
  }
  return listen.call(this, Number(port), '127.0.0.1', callback)
}
