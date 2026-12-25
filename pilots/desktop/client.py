"""Loopback-only desktop acceptance client."""

import ctypes
import json
import queue
import socket
import sys
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt
from PIL import ImageGrab
from websockets.exceptions import ConnectionClosedOK, ConnectionClosedError
from websockets.sync.client import connect

HOST = "127.0.0.1"


def check(actual, expected):
    if actual != expected:
        raise ValueError(f"expected {expected!r}, actual {actual!r}")


def tcp_case(port, report):
    for frame, answer in [
        (b"Q17 ORDER 42\n", b"Q17 TOTAL 298\n"),
        (b"Q17 ORDER", b"ERR TRUNCATED\n"),
        (b"Q18 WAIT\n", None),
    ]:
        with socket.create_connection((HOST, port), timeout=3) as sock:
            sock.sendall(frame)
            if not answer:
                sock.settimeout(0.6)
                try:
                    sock.recv(1)
                except TimeoutError:
                    report("TCP", "Timeout at 600 ms | peer closed by client")
                    continue
                raise ValueError("missing timeout")
            sock.shutdown(socket.SHUT_WR)
            with sock.makefile("rb") as stream:
                result = stream.readline(128)
                check(result, answer)
                check(stream.read(1), b"")
            report(
                "TCP", f"{len(frame)} B -> {len(result)} B | {result.decode().strip()}"
            )


def ws_case(port, report):
    url = f"ws://{HOST}:{port}"
    with connect(url, proxy=None, open_timeout=4, close_timeout=3) as ws:
        ws.send("subscribe 42")
        events = [ws.recv(timeout=3) for _ in range(2)]
        check(events, ["1 paid", "2 shipped"])
        report("WS", " / ".join(events))
        ws.send("unsubscribe 42")
        check(ws.recv(timeout=3), "unsubscribed")
        ws.send("emit")
        check(ws.recv(timeout=3), "emitted")
        try:
            ws.recv(timeout=3)
        except ConnectionClosedOK:
            check(ws.close_code, 1000)
            report("WS", "No event after unsubscribe | close 1000")
        else:
            raise ValueError("unexpected delivery")
    with connect(url, proxy=None, open_timeout=4, close_timeout=3) as ws:
        ws.send("interrupt")
        try:
            ws.recv(timeout=3)
        except ConnectionClosedError:
            check(ws.close_code, 4001)
            report("WS", "Controlled interruption | close 4001")
        else:
            raise ValueError("missing close")


def mqtt_case(port, run, report):
    topic = f"jtp/{run}/test"
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, client_id=run, clean_session=True
    )
    messages = queue.Queue()
    acks = queue.Queue()
    client.on_connect = lambda c, u, f, r, p: acks.put(
        ("connect", f.session_present, r.value)
    )
    client.on_subscribe = lambda c, u, i, r, p: acks.put(("subscribe", i, r[0].value))
    client.on_unsubscribe = lambda c, u, i, r, p: acks.put(("unsubscribe", i))
    client.on_message = lambda c, u, m: messages.put((m.topic, m.payload, m.mid))
    for attempt in range(2):
        client.connect(HOST, port, keepalive=10)
        client.loop_start()
        try:
            check(acks.get(timeout=4), ("connect", False, 0))
            if attempt:
                report("MQTT", "Reconnect | session present = false")
                continue
            code, mid = client.subscribe(topic, 1)
            check(code, 0)
            check(acks.get(timeout=4), ("subscribe", mid, 1))
            for index in (1, 2):
                if index == 2:
                    code, mid = client.unsubscribe(topic)
                    check(code, 0)
                    check(acks.get(timeout=4), ("unsubscribe", mid))
                body = f"order:42:event:{index}".encode()
                pub = client.publish(topic, body, qos=1, retain=False)
                pub.wait_for_publish(timeout=4)
                check(pub.is_published(), True)
                if index == 1:
                    dest, payload, delivery = messages.get(timeout=4)
                    check((dest, payload), (topic, b"order:42:event:1"))
                    check(delivery > 0, True)
                    report("MQTT", f"Event 1 | PUBACK {pub.mid} | delivery {delivery}")
                else:
                    try:
                        messages.get(timeout=1)
                    except queue.Empty:
                        report(
                            "MQTT",
                            f"UNSUBACK {mid} | PUBACK {pub.mid} | 0 events in 1 s",
                        )
                    else:
                        raise ValueError("delivery after unsubscribe")
        finally:
            client.disconnect()
            client.loop_stop()


def main(out, tcp, ws, broker, scenario):
    window = tk.Tk()
    window.title("JayTestPilot   /   Order replay")
    window.configure(bg="#102238")
    window.geometry("740x620+40+40")
    tk.Label(
        window,
        text="ORDER 42    /    " + out.name + "    /    " + scenario.upper(),
        bg="#102238",
        fg="#9ce6dc",
        font=("Segoe UI", 14, "bold"),
    ).pack(pady=14)
    panel = tk.Text(
        window, bg="#162f4b", fg="white", font=("Consolas", 11), bd=0, padx=14, pady=12
    )
    panel.pack(fill="both", expand=True, padx=18)
    result = 1

    def report(event, message):
        with (out / "client.jsonl").open("a", encoding="utf8") as file:
            print(
                json.dumps(
                    dict(
                        at=datetime.now(timezone.utc).isoformat(),
                        event=event,
                        message=message,
                    )
                ),
                file=file,
            )
        panel.insert("end", f"{event:<8} {message}\n\n")
        window.update_idletasks()

    def replay():
        nonlocal result
        button.configure(state="disabled")
        try:
            tcp_case(tcp, report)
            ws_case(ws, report)
            mqtt_case(broker, out.name, report)
            # Deliberately incorrect business expectation only in the fault run.
            with socket.create_connection((HOST, tcp), timeout=3) as sock:
                sock.sendall(b"Q17 ORDER 42\n")
                with sock.makefile("rb") as stream:
                    total = stream.readline(128).decode().strip()
                check(
                    total, "Q17 TOTAL 299" if scenario == "fault" else "Q17 TOTAL 298"
                )
            report("PASS", "Order total 298 | all checks passed")
            result = 0
        except Exception as exc:
            report("FAIL", f"{type(exc).__name__}: {exc}")
        button.configure(
            text="FAILED" if result else "PASSED",
            disabledforeground="white",
            bg="#ac3844" if result else "#08796a",
        )
        panel.see("end")
        window.after_idle(capture)

    def capture():
        nonlocal result
        try:
            window.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
            if not hwnd:
                raise RuntimeError("Missing test HWND")
            shot = ImageGrab.grab(window=hwnd)
            shot.save(out / ("failure.png" if result else "pass.png"))
        except Exception:
            result = 2
            raise
        finally:
            window.destroy()

    button = tk.Button(
        window, text="Replay order", command=replay, font=("Segoe UI", 12, "bold")
    )
    button.pack(fill="x", padx=18, pady=14)
    window.wait_visibility()
    window.after_idle(button.invoke)
    window.mainloop()
    return result


if __name__ == "__main__":
    folder, tcp, ws, mqtt_port, mode = sys.argv[1:]
    sys.exit(main(Path(folder), int(tcp), int(ws), int(mqtt_port), mode))
