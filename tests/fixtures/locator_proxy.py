"""Test-only Juice Shop adapter for small, repeatable markup changes."""

import json
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODE = Path("/fixture-control/mode.txt")
SCRIPT_URL = "/__jtp_locator_fixture.js"
MODES = {"original", "login-renamed", "login-drift", "login-ambiguous", "add-renamed", "add-wrong",
         "input-moved", "input-missing", "input-ambiguous", "password-renamed", "link-renamed", "link-drift"}
VARIANTS = r"""
const observed = new MutationObserver(apply);
const modified = new WeakSet();
function apply() {
  const login = document.querySelector('#login-form button[type=submit]');
  if (mode.startsWith('login-') && login && !modified.has(login)) {
    modified.add(login);
    login.id = mode === 'login-drift' ? 'changed-again' : 'login-submit-v2';
    if (mode === 'login-ambiguous') {
      const copy = login.cloneNode(true);
      modified.add(copy);
      login.after(copy);
    }
  }
  if (mode.startsWith('add-')) {
    for (const button of document.querySelectorAll('app-product.product button.btn-basket')) {
      if (modified.has(button)) continue;
      modified.add(button);
      button.setAttribute('aria-label', 'Place in basket');
      button.querySelector('.mdc-button__label').textContent = ' Place in basket ';
      if (mode === 'add-wrong') {
        const peer = document.createElement('button');
        peer.type = 'button';
        peer.textContent = 'Add to Basket';
        button.after(peer);
      }
    }
  }
  const email = document.querySelector('#login-form input[name$=".email"]');
  if (mode.startsWith('input-') && email && !modified.has(email)) {
    modified.add(email);
    if (mode === 'input-missing') email.remove();
    if (mode === 'input-ambiguous') {
      const copy = email.cloneNode(true);
      copy.id = 'extra-email';
      modified.add(copy);
      email.after(copy);
    }
    if (mode === 'input-moved') {
      const field = email.closest('mat-form-field') || email.parentElement;
      const area = document.createElement('div');
      area.id = 'relocated-login-input';
      field.before(area);
      area.append(field);
      email.id = 'login-email-v2';
    }
  }
  const password = document.querySelector('#login-form input[type=password]');
  if (mode === 'password-renamed' && password && !modified.has(password)) {
    modified.add(password);
    password.id = 'login-password-v2';
  }
  const link = document.querySelector('#login-form a[href="#/forgot-password"]');
  if (mode.startsWith('link-') && link && !modified.has(link)) {
    modified.add(link);
    link.textContent = mode === 'link-renamed' ? 'Reset forgotten password' : 'Recover password';
  }
}
observed.observe(document.documentElement, {childList: true, subtree: true});
apply();
"""
HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailer", "transfer-encoding", "upgrade", "content-length",
}


class SyntheticProxy(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path == SCRIPT_URL:
            mode = MODE.read_text(encoding="utf-8-sig").strip() if MODE.exists() else "original"
            if mode not in MODES:
                self.send_error(500, "invalid fixture mode")
                return
            data = ("const mode = " + json.dumps(mode) + ";\n" + VARIANTS).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.forward()

    def forward(self):
        if not self.path.startswith("/") or self.path.startswith("//"):
            self.send_error(400)
            return
        client = HTTPConnection("locator-upstream", 3000, timeout=12)
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length) if length else None
            headers = {
                key: value for key, value in self.headers.items()
                if key.lower() not in HOP_HEADERS | {"accept-encoding"}
            }
            client.request(self.command, self.path, body, headers)
            reply = client.getresponse()
            data = reply.read()
            html = reply.status == 200 and "text/html" in reply.headers.get("Content-Type", "")
            if html:
                tag = f'<script src="{SCRIPT_URL}" defer></script>'.encode()
                data = data.replace(b"</head>", tag + b"</head>", 1)
        except (HTTPException, OSError, ValueError):
            self.send_error(502, "synthetic upstream unavailable")
            return
        finally:
            client.close()
        self.send_response(reply.status)
        for key, value in reply.getheaders():
            if key.lower() not in HOP_HEADERS | ({"cache-control", "etag"} if html else set()):
                self.send_header(key, value)
        if html:
            self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    do_POST = forward
    do_PUT = forward
    do_PATCH = forward
    do_DELETE = forward
    do_HEAD = forward
    do_OPTIONS = forward


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 3000), SyntheticProxy).serve_forever()
