"""Loopback only. No credentials accepted."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.path == "/chat/completions" and not self.headers.get(
            "Authorization"
        )
        assert data["thinking"] == {"type": "disabled"} and data["max_tokens"] == 256
        assert data["model"] == "deepseek-flash" and "max_completion_tokens" not in data
        mode = data["messages"][0]["content"]
        assert mode in {
            "success",
            "empty",
            "missing",
            "bad-count",
            "invalid",
            "timeout",
        }
        print("received", mode, flush=True)
        if mode == "timeout":
            Event().wait(16)
            return
        usage = {
            "prompt_tokens": 100,
            "prompt_cache_hit_tokens": 40,
            "prompt_cache_miss_tokens": 60,
            "completion_tokens": 20,
            "total_tokens": 120,
        }
        if mode == "bad-count":
            usage["prompt_cache_miss_tokens"] = 61
        result = {
            "id": "fixture-" + mode,
            "choices": [
                {"message": {"content": " " if mode == "empty" else "fixture OK"}}
            ],
        }
        if mode != "missing":
            result["usage"] = usage
        payload = b"not-json" if mode == "invalid" else json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 18703), Handler).serve_forever()
