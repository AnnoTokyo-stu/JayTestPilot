"""Run a fixed, approved synthetic pilot with an isolated emulator or loopback TCP fixture."""

import argparse
import base64
import json
import os
import re
import socket
import subprocess
from hashlib import sha256
from pathlib import Path
from socketserver import StreamRequestHandler, ThreadingTCPServer
from threading import Thread
from time import monotonic
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from xml.etree import ElementTree

PACKAGE = "org.jaytestpilot.counterpilot"
AVD = "JayTestPilotP4"


class Cancelled(Exception):
    pass


class DriverError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PilotClient:
    def __init__(self, origin, project, run_id, token):
        parsed = urlsplit(origin)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password
                or parsed.path not in {"", "/"} or parsed.query or parsed.fragment
                or (parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "::1", "localhost"})):
            raise ValueError("Use HTTPS for pilot API or a local loopback endpoint")
        if not re.fullmatch(r"proj_[a-zA-Z0-9]+", project) or not re.fullmatch(r"pilot_[a-zA-Z0-9]+", run_id):
            raise ValueError("Invalid pilot context")
        self.url = f"{origin.rstrip('/')}/api/v1/synthetic-pilot-worker/{run_id}"
        self.query = urlencode({"project_id": project})
        self.headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def call(self, action, body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = Request(f"{self.url}/{action}?{self.query}", data=data, headers=self.headers)
        with self.opener.open(request, timeout=5) as response:
            return json.load(response)


class CounterProtocol(StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(2)
        count = 0
        for _ in range(4):
            message = self.rfile.readline(8)
            if message == b"INC\n":
                count += 1
            elif message != b"GET\n":
                break
            self.wfile.write(f"COUNT {count}\n".encode())


def tcp_counter(check, trace):
    with ThreadingTCPServer(("127.0.0.1", 0), CounterProtocol) as fixture:
        thread = Thread(target=fixture.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            with socket.create_connection(fixture.server_address, timeout=1) as conn, conn.makefile("rb") as wire:
                trace.append("OPENED")
                for command in (b"INC\n", b"INC\n", b"GET\n"):
                    conn.settimeout(min(1, check()))
                    conn.sendall(command)
                    value = re.fullmatch(rb"COUNT (\d{1,3})\n", wire.readline(16))
                    if not value:
                        raise DriverError("Invalid synthetic response")
                    trace.append("OBSERVED" if command == b"GET\n" else "INCREMENTED")
                return int(value[1])
        finally:
            fixture.shutdown()
            thread.join()
            trace.append("CLEANED")


class Android:
    def __init__(self, config):
        self.serial = config["JTP_ANDROID_SERIAL"]
        if not re.fullmatch(r"emulator-\d+", self.serial):
            raise DriverError("Select the dedicated Android emulator")
        self.adb = [config.get("JTP_ANDROID_ADB", "adb"), "-s", self.serial]
        self.apk = Path(config["JTP_ANDROID_APK"])
        if sha256(self.apk.read_bytes()).hexdigest() != config["JTP_ANDROID_APK_SHA256"]:
            raise DriverError("Synthetic APK does not match its frozen SHA-256")
        if self.command("emu", "avd", "name").splitlines()[0].decode().strip() != AVD:
            raise DriverError("The emulator must be reserved for the pilot")
        self.xml = "/data/local/tmp/jtp-pilot-view.xml"
        self.installed = False

    def command(self, *args, timeout=8, allow_failure=False):
        process = subprocess.run([*self.adb, *args], capture_output=True, timeout=timeout, check=False)
        if process.returncode and not allow_failure:
            raise DriverError("ADB command did not succeed")
        return process.stdout

    def view(self, check):
        self.command("shell", "uiautomator", "dump", self.xml, timeout=check())
        display = self.command("shell", "cat", self.xml, timeout=check())
        return list(ElementTree.fromstring(display).iter("node"))

    def count(self, layout):
        for node in layout:
            if match := re.fullmatch(r"Count: (\d+)", node.get("text", "")):
                return int(match[1])
        raise DriverError("Synthetic counter is absent")

    def run(self, check, trace):
        if self.command("shell", "pm", "path", PACKAGE, timeout=check(), allow_failure=True).startswith(b"package:"):
            raise DriverError("Test APK already installed on the device")
        self.installed = True
        self.command("install", str(self.apk), timeout=check())
        self.command("shell", "am", "start", "-W", "-n", f"{PACKAGE}/.CounterActivity", timeout=check())
        layout = self.view(check)
        if self.count(layout) != 0:
            raise DriverError("Synthetic counter initial state is not zero")
        trace.append("OPENED")
        button = next((node for node in layout if node.get("content-desc") == "Increment counter"), None)
        if button is None:
            raise DriverError("Increment control is absent")
        coordinates = [int(value) for value in re.findall(r"\d+", button.get("bounds", ""))]
        x, y = (coordinates[0] + coordinates[2]) // 2, (coordinates[1] + coordinates[3]) // 2
        for _ in range(2):
            self.command("shell", "input", "tap", str(x), str(y), timeout=check())
            trace.append("INCREMENTED")
        self.command("shell", "am", "force-stop", PACKAGE, timeout=check())
        self.command("shell", "am", "start", "-W", "-n", f"{PACKAGE}/.CounterActivity", timeout=check())
        count = self.count(self.view(check))
        trace.append("OBSERVED")
        return count

    def screenshot(self):
        photo = self.command("exec-out", "screencap", "-p", timeout=3)
        return photo if len(photo) <= 2 * 1024 * 1024 and photo.startswith(bytes.fromhex("89504e470d0a1a0a")) else None

    def cleanup(self):
        if self.installed:
            self.command("shell", "am", "force-stop", PACKAGE, timeout=3, allow_failure=True)
            self.command("uninstall", PACKAGE, timeout=7, allow_failure=True)
            self.command("shell", "rm", "-f", self.xml, timeout=3)
            result = self.command("shell", "pm", "list", "packages", PACKAGE, timeout=3)
            return f"package:{PACKAGE}".encode() not in result.splitlines()
        return False


def execute(client, config):
    row = client.call("claim", {})
    scenario = row["scenario"]
    if scenario.get("appium"):
        from pilots.mobile import replay

        return replay(client, row, config)
    start = monotonic()
    trace = []
    events = []
    android = None
    observed = screenshot = None

    def check():
        lease = client.call("lease")
        if lease["cancel_requested"]:
            raise Cancelled
        if lease["state"] != "RUNNING":
            raise DriverError("Pilot lease is closed")
        duration = scenario["timeout_seconds"] - (monotonic() - start)
        if duration <= 0:
            raise TimeoutError
        return duration

    try:
        if scenario["kind"] == "WECHAT":
            raise DriverError("Use the dedicated WeChat runner")
        if scenario.get("protocol_case"):
            from pilots.protocols import probe

            observed = probe(scenario["kind"], scenario["protocol_case"], check, events, trace)
        elif scenario["kind"] == "ANDROID":
            android = Android(config)
            observed = android.run(check, trace)
        else:
            observed = tcp_counter(check, trace)
        outcome = "OBSERVED"
    except Cancelled:
        outcome = "CANCELLED"
    except (TimeoutError, subprocess.TimeoutExpired):
        outcome = "TIMEOUT"
    except (DriverError, OSError, ValueError, KeyError, IndexError, ElementTree.ParseError):
        outcome = "DRIVER_ERROR"
    finally:
        if android is not None and android.installed:
            try:
                if outcome != "OBSERVED" or observed != scenario["expected_count"]:
                    screenshot = android.screenshot()
            except (DriverError, OSError, subprocess.TimeoutExpired):
                pass
            try:
                if android.cleanup():
                    trace.append("CLEANED")
            except (DriverError, OSError, subprocess.TimeoutExpired):
                pass
    body = {"outcome": outcome, "observed_count": observed, "trace": trace,
            "elapsed_ms": min(round((monotonic() - start) * 1000), 120_000),
            "cleanup": "VERIFIED" if trace[-1:] == ["CLEANED"] else "UNCONFIRMED"}
    if scenario.get("protocol_case"):
        body["events"] = events
    if screenshot:
        body["screenshot_b64"] = base64.b64encode(screenshot).decode("ascii")
    return client.call("complete", body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_id")
    parser.add_argument("run_id")
    args = parser.parse_args()
    api = PilotClient(os.environ["JTP_PILOT_API"], args.project_id, args.run_id, os.environ["JTP_PILOT_WORKER_TOKEN"])
    print(json.dumps(execute(api, os.environ), ensure_ascii=False))


if __name__ == "__main__":
    main()
