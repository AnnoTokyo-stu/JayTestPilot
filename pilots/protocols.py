"""Isolated, fixed-message loopback pilots. No user-supplied addresses or payloads."""

import socket
from contextlib import contextmanager
from socketserver import BaseRequestHandler, TCPServer
from threading import Condition, Thread

from websockets.exceptions import ConnectionClosed, ConnectionClosedOK
from websockets.sync.client import connect
from websockets.sync.server import serve

HOST = "127.0.0.1"
QUERY = b"GET"
ANSWER = b"COUNT 2"
TOPIC = b"\x00\x09jtp/count"
# MQTT 3.1.1, clean session, no credentials, one exact topic, QoS 0.
CONNECT = b"\x10\x0f\x00\x04MQTT\x04\x02\x00\x1e\x00\x03jtp"
CONNACK = b"\x20\x02\x00\x00"
SUBSCRIBE = b"\x82\x0e\x00\x01" + TOPIC + b"\x00"
SUBACK = b"\x90\x03\x00\x01\x00"
UNSUBSCRIBE = b"\xa2\x0d\x00\x02" + TOPIC
UNSUBACK = b"\xb0\x02\x00\x02"
DISCONNECT = b"\xe0\x00"


def publish(data):
    topic = b"\x00\x09jtp/query" if data == QUERY else TOPIC
    return b"\x30" + bytes([len(topic) + len(data)]) + topic + data


def require(condition):
    if not condition:
        raise ValueError("Unexpected protocol frame")


def receive(conn, expected):
    data = bytearray()
    while len(data) < len(expected):
        part = conn.recv(len(expected) - len(data))
        if not part:
            raise EOFError
        data.extend(part)
    require(data == expected)


class Sessions:
    def __init__(self, kind, case):
        self.kind, self.case = kind, case
        self.changed = Condition()
        self.active = self.subscriptions = self.opened = self.received = 0
        self.failed = False

    def handle(self, peer):
        mqtt = self.kind == "MQTT"
        ws = self.kind == "WEBSOCKET"
        subscribed = False
        with self.changed:
            self.active += 1
            self.opened += 1
            first = self.opened == 1
        try:
            if ws:
                require(peer.recv(timeout=8) == QUERY)
            else:
                peer.settimeout(8)
                if mqtt:
                    receive(peer, CONNECT)
                    peer.sendall(CONNACK)
                    receive(peer, SUBSCRIBE)
                    with self.changed:
                        self.subscriptions += 1
                    subscribed = True
                    peer.sendall(SUBACK)
                    receive(peer, publish(QUERY))
                else:
                    receive(peer, QUERY + b"\n")
            self.received += 1
            if self.case == "RECONNECT" and first:
                (peer.socket if ws else peer).shutdown(socket.SHUT_RDWR)
                return
            if self.case != "TIMEOUT":
                answer = b"INVALID" if self.case == "INVALID" else ANSWER
                if ws:
                    peer.send(answer)
                else:
                    peer.sendall(publish(answer) if mqtt else answer + b"\n")
            if mqtt:
                receive(peer, UNSUBSCRIBE)
                with self.changed:
                    self.subscriptions -= 1
                subscribed = False
                peer.sendall(UNSUBACK)
                receive(peer, DISCONNECT)
            elif ws:
                if self.case == "TIMEOUT":
                    try:
                        peer.recv(timeout=3)
                    except ConnectionClosedOK:
                        pass
                else:
                    peer.close()
            else:
                require(peer.recv(1) == b"")
        except (EOFError, OSError, ValueError, ConnectionClosed):
            self.failed = True
        finally:
            with self.changed:
                self.subscriptions -= int(subscribed)
                self.active -= 1
                self.changed.notify_all()


@contextmanager
def fixture(sessions):
    class Handler(BaseRequestHandler):
        def handle(self):
            sessions.handle(self.request)

    ws = sessions.kind == "WEBSOCKET"
    server = (serve(sessions.handle, HOST, 0, close_timeout=1, max_size=256)
              if ws else TCPServer((HOST, 0), Handler))
    with server:
        thread = Thread(target=server.serve_forever, kwargs={} if ws else {"poll_interval": 0.02})
        thread.start()
        try:
            yield server.socket.getsockname()
        finally:
            server.shutdown()
            thread.join()


def exchange(kind, address, timeout, events):
    if kind == "WEBSOCKET":
        with connect(f"ws://{HOST}:{address[1]}", proxy=None, open_timeout=1,
                     close_timeout=1, max_size=256) as ws:
            events.append("OPEN")
            ws.send(QUERY)
            events.append("TX")
            try:
                return ws.recv(timeout=timeout)
            except TimeoutError:
                ws.close()
                raise
    with socket.create_connection(address, timeout=1) as conn:
        events.append("OPEN")
        if kind == "TCP":
            conn.sendall(QUERY + b"\n")
            events.append("TX")
            conn.settimeout(timeout)
            with conn.makefile("rb") as stream:
                line = stream.readline(32)
                if not line:
                    raise EOFError
                require(line.endswith(b"\n"))
                return line[:-1]
        require(kind == "MQTT")
        conn.sendall(CONNECT)
        receive(conn, CONNACK)
        conn.sendall(SUBSCRIBE)
        receive(conn, SUBACK)
        events.append("SUBACK")
        conn.sendall(publish(QUERY))
        events.append("TX")
        conn.settimeout(timeout)
        try:
            header = conn.recv(1)
            if not header:
                raise EOFError
            require(header == b"\x30")
            receive(conn, bytes([len(TOPIC) + len(ANSWER)]) + TOPIC)
            payload = bytearray()
            while len(payload) < len(ANSWER):
                part = conn.recv(len(ANSWER) - len(payload))
                if not part:
                    raise EOFError
                payload.extend(part)
            value = bytes(payload)
        except TimeoutError:
            value = None
        conn.settimeout(1)
        conn.sendall(UNSUBSCRIBE)
        receive(conn, UNSUBACK)
        events.append("UNSUBACK")
        conn.sendall(DISCONNECT)
        if value is None:
            raise TimeoutError
        return value


def probe(kind, case, check, events, trace):
    sessions = Sessions(kind, case)
    try:
        with fixture(sessions) as address:
            for attempt in range(2):
                remaining = check()
                try:
                    value = exchange(kind, address, min(remaining, 0.25 if case == "TIMEOUT" else 1), events)
                except (ConnectionClosed, EOFError, ConnectionResetError):
                    if case != "RECONNECT" or attempt or events[-1:] != ["TX"]:
                        raise ValueError("Disconnected") from None
                    events.append("DROP")
                    continue
                except TimeoutError:
                    events.append("DEADLINE")
                    raise
                events.append("RX_OK" if value == ANSWER else "RX_BAD")
                require(value == ANSWER and attempt == int(case == "RECONNECT"))
                check()
                trace.extend(["OPENED", "OBSERVED"])
                return 2
    finally:
        with sessions.changed:
            drained = sessions.changed.wait_for(lambda: sessions.active == 0, timeout=2)
        if (drained and not sessions.failed and not sessions.subscriptions
                and sessions.opened == sessions.received == events.count("OPEN")):
            events.append("DRAINED")
            trace.append("CLEANED")
