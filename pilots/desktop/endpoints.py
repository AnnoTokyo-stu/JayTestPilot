"""Standalone order fixtures. No client code or shared assertion data."""

import json
import socketserver
import threading
from datetime import datetime, timezone

from websockets.sync.server import serve


def record(event, **data):
    print(
        json.dumps(
            dict(at=datetime.now(timezone.utc).isoformat(), event=event, **data)
        ),
        flush=True,
    )


class Orders(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(4)
        line = self.rfile.readline(128)
        record("frame", size=len(line), body=line.decode())
        try:
            if line == b"Q17 ORDER 42\n":
                self.wfile.write(b"Q17 TOTAL 298\n")
                record("sent", size=14, total=298)
            elif not line.endswith(b"\n"):
                self.wfile.write(b"ERR TRUNCATED\n")
                record("rejected", cause="truncated")
            elif line == b"Q18 WAIT\n":
                record("wait")
                record("peer_eof", closed=not self.connection.recv(1))
        finally:
            record("tcp_close")


def events(ws):
    try:
        command = ws.recv(timeout=4)
        record("command", body=command)
        if command == "interrupt":
            ws.close(4001, "maintenance")
            return
        if command != "subscribe 42":
            ws.close(1008)
            return
        subscribers = {ws}

        def emit(item):
            for peer in subscribers:
                peer.send(item)
            record(
                "sent" if subscribers else "suppressed",
                body=item,
                subscribers=len(subscribers),
            )

        for item in ["1 paid", "2 shipped"]:
            emit(item)
        if ws.recv(timeout=4) == "unsubscribe 42":
            subscribers.remove(ws)
            record("unsubscribed", order=42)
            ws.send("unsubscribed")
            if ws.recv(timeout=4) == "emit":
                emit("3 delivered")
                ws.send("emitted")
        ws.close(1000)
    finally:
        record("ws_close", code=ws.close_code)


if __name__ == "__main__":
    with (
        socketserver.TCPServer(("127.0.0.1", 0), Orders) as tcp,
        serve(events, "127.0.0.1", 0) as ws,
    ):
        threads = [threading.Thread(target=s.serve_forever) for s in (tcp, ws)]
        for thread in threads:
            thread.start()
        record("ready", tcp=tcp.server_address[1], ws=ws.socket.getsockname()[1])
        input()
        for server in (tcp, ws):
            server.shutdown()
        for thread in threads:
            thread.join()
    record("stopped")
