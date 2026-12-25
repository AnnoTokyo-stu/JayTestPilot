// Only for the isolated locator acceptance stack. Implements the existing login contract.
const fs = require('node:fs')
const http = require('node:http')
http.createServer((req, res) => {
  if (req.method === 'POST' && req.url === '/api/Users') {
    res.writeHead(201)
    return res.end('{}')
  }
  let site = 'books', mode = 'original'
  if (fs.existsSync('/control/layout')) [site, mode] = fs.readFileSync('/control/layout','utf8').trim().split(' ')
  const books = site === 'books'
  const key = mode === 'original' ? 'loginButton' : books ? 'reserve' : 'park'
  const button = '<button type="submit" data-testid="entry" id="' + key + '">' +
    (books ? 'Reader access' : 'Driver access') + '</button>'
  const inputs = '<input id="email" type="email"><input id="password" type="password">'
  const submit = mode === 'missing' ? '' : button + (mode === 'duplicate' ? button : '')
  res.setHeader('Content-Type', 'text/html; charset=utf-8')
  res.end(`<!doctype html><title>OWASP Juice Shop</title>
    <style>body{margin:8%;font:20px sans-serif;background:${books?'#fff6ec':'#e1f5ff'}}
    input,button{display:block;padding:14px;margin:10px}</style>
    <button id="navbarAccount" onclick="menu.hidden=false">Account</button>
    <div role="menuitem" id="menu" hidden>Log in</div>
    <main id="login-form">
      ${books ? '<article><h1>Library</h1>'+inputs+'<footer>'+submit+'</footer></article>'
        : '<section><h1>Parking</h1><div>'+inputs+submit+'</div></section>'}
    </main>
    <p id="error" hidden>Invalid email or password.</p>
    <script>
      for(const button of document.querySelectorAll('button[type=submit]')) {
        button.onclick=()=>{if(document.querySelector('#password').value) document.querySelector('#error').hidden=false}
      }
    </script>` + ['Close Welcome Banner','dismiss cookie message','X'].map(name =>
      '<button aria-label="'+name+'" onclick="this.remove()">Close</button>').join(''))
}).listen(3000)
