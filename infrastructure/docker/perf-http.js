import { check } from 'k6'
import http from 'k6/http'

const config = JSON.parse(__ENV.JTP_SCENARIO)
const origin = __ENV.JTP_ORIGIN

function bounded(key, min, max) {
  const number = config[key]
  if (!Number.isInteger(number) || number < min || number > max) {
    throw new Error('Invalid scenario field: ' + key)
  }
  return number
}

if (!['http://sut-a:8001', 'http://sut-b:8001'].includes(origin) &&
    !/^http:\/\/pilot-[a-z0-9-]+:[0-9]{1,5}$/.test(origin)) {
  throw new Error('Invalid Runner origin')
}
const expected = config.expected_status
if (![200, 404].includes(expected) || !Number.isFinite(config.max_error_rate)
    || config.max_error_rate < 0 || config.max_error_rate > 1) {
  throw new Error('Invalid scenario threshold')
}

export const options = {
  discardResponseBodies: true,
  summaryTrendStats: ['p(95)'],
  scenarios: {
    synthetic: {
      executor: 'constant-arrival-rate',
      rate: bounded('rate', 1, 10),
      timeUnit: '1s',
      duration: String(bounded('seconds', 2, 60)) + 's',
      preAllocatedVUs: bounded('vus', 1, 5),
      maxVUs: bounded('vus', 1, 5),
      gracefulStop: '0s',
    },
  },
  thresholds: {
    http_req_duration: ['p(95)<=' + bounded('p95_ms', 1, 5000)],
    http_req_failed: ['rate<=' + config.max_error_rate],
    checks: ['rate==1'],
    http_reqs: ['count>0'],
  },
}

http.setResponseCallback(http.expectedStatuses(expected))

export default function () {
  const response = http.get(origin + '/openapi.json', { redirects: 0, timeout: '1s' })
  console.log('JTP_SAMPLE ' + JSON.stringify([Date.now(), response.timings.duration, response.status]))
  check(response, { 'approved HTTP status': (item) => item.status === expected })
}

export function handleSummary(data) {
  const metrics = data.metrics
  const values = (name) => metrics[name]?.values || {}
  const thresholds = Object.fromEntries(Object.keys(options.thresholds).map((name) => [
    name, metrics[name]?.thresholds || {},
  ]))
  const result = {
    requests: values('http_reqs').count ?? 0,
    requests_per_second: values('http_reqs').rate ?? 0,
    p95_ms: values('http_req_duration')['p(95)'] ?? null,
    error_rate: values('http_req_failed').rate ?? null,
    failed_requests: values('http_req_failed').passes ?? 0,
    checks: values('checks'),
    dropped_iterations: values('dropped_iterations').count ?? 0,
    thresholds,
  }
  return { stdout: 'JTP_PERF ' + JSON.stringify(result) + '\n' }
}
