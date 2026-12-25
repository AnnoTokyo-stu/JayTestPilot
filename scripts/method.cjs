// Adapter-level test. Both the target and the forwarder are inside one offline container.
const http = require('node:http')
const fs = require('node:fs')
const {execFile} = require('node:child_process')
const [kind, method, route] = process.argv.slice(2)
const origin = 'http://127.0.0.1:18977'
const port = route === 'direct' ? 18977 : 18975
const observed = []
const target = http.createServer((req, res) => {
  observed.push([req.method, req.url])
  res.writeHead(200, {'content-type':'application/json'})
  res.end('{}')
})
const job = {kind, origin, index:null, rows:[{sku:'alpha'},{sku:'beta'}]}
if (kind === 'jmeter') {
  job.source = fs.readFileSync('/samples/pass.jmx','utf8')
    .replace('>GET<', '>'+method+'<').replace('>18975<','>'+port+'<')
  job.filename = 'items.csv'
  job.csv = fs.readFileSync('/samples/items.csv','utf8')
} else {
  const doc = JSON.parse(fs.readFileSync('/samples/pass.postman_collection.json','utf8'))
  doc.item.length = 1
  doc.item[0].request.method = method
  // Keep the status assertion. A HEAD response cannot supply JSON for extraction.
  doc.item[0].event[0].script.exec.length = 1
  job.source = JSON.stringify(doc)
  job.environment = {values:[{key:'base',value:'http://127.0.0.1:'+port}]}
}
target.listen(18977, '127.0.0.1', () => {
  const child = execFile(process.execPath,['/opt/runner.cjs'],{timeout:45000},(error, stdout) => {
    target.close()
    if(error || !stdout.startsWith('JTP_RESULT ')) throw error || Error('Runner returned no result')
    const result = JSON.parse(stdout.slice('JTP_RESULT '.length))
    const statusChecks = kind === 'jmeter'
      ? result.jtl.split('\n').filter(row=>row.endsWith(',200,true')).length
      : result.steps.filter(step=>step.status===200 && step.assertions[0]?.passed).length
    const valid = statusChecks===2 && observed.length===2 && observed.every(([actual,path],i)=>
      actual===method && path==='/items/'+job.rows[i].sku)
    console.log(JSON.stringify({kind,route,method,observed,statusChecks,methodAndPathMatch:valid,steps:result.steps,jtl:result.jtl}))
    process.exitCode = valid ? 0 : 1
  })
  child.stdin.end(JSON.stringify(job)+'\n')
})
