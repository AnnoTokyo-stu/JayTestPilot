"""Local W3C bridge for the approved counter fixture on disposable simulators."""

import base64
import json
import plistlib
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from time import monotonic
from urllib.request import ProxyHandler, Request, build_opener
from xml.etree import ElementTree

from pilots.runner import PACKAGE, Android, Cancelled, DriverError, NoRedirect

ELEMENT = "element-6066-11e4-a52e-4f735466cecf"
ERRORS = (OSError, ValueError, DriverError, KeyError, TypeError, IndexError,
          ElementTree.ParseError, subprocess.SubprocessError)


def identifier(value):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
        raise DriverError("Invalid driver identifier")
    return value


def reserve(pool, platform):
    # Exclusive creation also fences a crashed Worker until an operator checks the device.
    for slot in json.loads(pool.read_text(encoding="utf-8-sig")):
        if slot["platform"] != platform:
            continue
        key = sha256(identifier(slot["serial"]).lower().encode()).hexdigest()
        lock = pool.parent / (key + ".busy")
        try:
            lock.touch(exist_ok=False)
        except FileExistsError:
            continue
        return slot, lock, key
    raise DriverError("No available simulator")


class Session:
    def __init__(self, port):
        if type(port) is not int or not 1024 <= port <= 65535:
            raise DriverError("Invalid local port")
        self.url = f"http://127.0.0.1:{port}/session"
        self.http = build_opener(ProxyHandler({}), NoRedirect())
        self.opened = False

    def send(self, path, timeout, data=None, method=None):
        request = Request(self.url + path, method=method, headers={"Content-Type": "application/json"},
                          data=None if data is None else json.dumps(data).encode())
        with self.http.open(request, timeout=timeout) as response:
            return json.loads(response.read(4 * 1024 * 1024))["value"]

    def start(self, platform, serial, check):
        android = platform == "ANDROID"
        caps = {
            "platformName": "Android" if android else "iOS",
            "appium:automationName": "UiAutomator2" if android else "XCUITest",
            "appium:udid": serial, "appium:noReset": True, "appium:newCommandTimeout": 45,
        }
        if android:
            caps.update({"appium:appPackage": PACKAGE, "appium:appActivity": ".CounterActivity"})
        else:
            caps["appium:bundleId"] = PACKAGE
        result = self.send("", check(), {"capabilities": {"alwaysMatch": caps}})
        self.url += "/" + identifier(result["sessionId"])
        self.opened = True

    def panel(self, platform):
        # Avoid clock, battery and notifications in the approved visual baseline.
        locator = ({"using": "id", "value": "android:id/content"} if platform == "ANDROID"
                   else {"using": "accessibility id", "value": "Counter panel"})
        target = self.send("/element", 3, locator)
        return self.send("/element/" + identifier(target[ELEMENT]) + "/screenshot", 4)

    def count(self, check):
        root = ElementTree.fromstring(self.send("/source", check()))
        for node in root.iter():
            for attr in ("text", "label", "value"):
                if match := re.fullmatch(r"Count: (\d+)", node.get(attr, "")):
                    return int(match[1])
        raise DriverError("Counter absent")

    def play(self, plan, trace, check):
        if self.count(check) != 0:
            raise DriverError("Initial value is not zero")
        trace.append("OPENED")
        for step in plan["recording"]:
            if step != "INCREMENTED":
                raise DriverError("Unexpected action")
            target = self.send("/element", check(), {"using": "accessibility id", "value": "Increment counter"})
            self.send("/element/" + identifier(target[ELEMENT]) + "/click", check(), {})
            trace.append(step)
        count = self.count(check)
        trace.append("OBSERVED")
        return count


def ios_digest(app):
    digest = sha256()
    for item in sorted(app.rglob("*")):
        if item.is_symlink():
            raise DriverError("Unexpected symbolic link")
        if item.is_file():
            digest.update(item.relative_to(app).as_posix().encode() + b"\0")
            digest.update(sha256(item.read_bytes()).digest())
    return digest.hexdigest()


class IOS:
    def __init__(self, config):
        self.serial = config["serial"]
        self.app = Path(config["app"])
        if not self.app.is_dir() or self.app.suffix != ".app":
            raise DriverError("Expected simulator app")
        info = plistlib.loads((self.app / "Info.plist").read_bytes())
        if info["CFBundleIdentifier"] != PACKAGE or ios_digest(self.app) != config["digest"]:
            raise DriverError("Unexpected simulator package")
        devices = json.loads(self.command("list", "devices", "booted", "--json"))["devices"]
        if not any(d["udid"] == self.serial and d["name"] == "JayTestPilotP4"
                   for group in devices.values() for d in group):
            raise DriverError("Dedicated simulator required")

    def command(self, *args):
        return subprocess.run(["xcrun", "simctl", *args], timeout=10, check=True, capture_output=True).stdout

    def present(self):
        data = self.command("listapps", self.serial)
        try:
            apps = plistlib.loads(data)
        except plistlib.InvalidFileException:
            # simctl may emit an OpenStep property list instead of XML.
            converted = subprocess.run(
                ["/usr/bin/plutil", "-convert", "xml1", "-o", "-", "--", "-"],
                input=data, check=True, timeout=10, capture_output=True,
            )
            apps = plistlib.loads(converted.stdout)
        if not isinstance(apps, dict):
            raise DriverError("Cannot verify installed applications")
        return PACKAGE in apps

    def install(self):
        self.command("install", self.serial, str(self.app))

    def cleanup(self):
        self.command("uninstall", self.serial, PACKAGE)
        return not self.present()


class Emulator(Android):
    def present(self):
        packages = self.command("shell", "pm", "list", "packages", PACKAGE)
        return f"package:{PACKAGE}".encode() in packages.splitlines()

    def install(self):
        if not self.command("install", str(self.apk), timeout=25).strip().endswith(b"Success"):
            raise DriverError("Install failed")
        self.installed = True

    def cleanup(self):
        self.command("uninstall", PACKAGE)
        return not self.present()


def prepare(slot, plan, config):
    if slot["platform"] == "IOS":
        return IOS({**slot, "digest": plan["package_sha256"]})
    return Emulator({**config, "JTP_ANDROID_SERIAL": slot["serial"], "JTP_ANDROID_APK": slot["app"],
                     "JTP_ANDROID_APK_SHA256": plan["package_sha256"]})


def replay(client, row, config):
    scenario = row["scenario"]
    plan = scenario["appium"]
    start = monotonic()
    trace = []
    body = {"outcome": "DRIVER_ERROR", "trace": trace, "cleanup": "UNCONFIRMED"}
    attempted = opened = False
    driver = lock = None

    def check():
        lease = client.call("lease")
        if lease["cancel_requested"]:
            raise Cancelled
        if lease["state"] != "RUNNING":
            raise DriverError("Lease expired")
        left = scenario["timeout_seconds"] - (monotonic() - start)
        if left <= 0:
            raise TimeoutError
        return left

    try:
        check()
        slot, lock, key = reserve(Path(config["JTP_DEVICE_POOL"]), scenario["kind"])
        body["device_sha256"] = key
        driver = Session(slot["port"])
        device = prepare(slot, plan, config)
        if device.present():
            raise DriverError("Fixture already installed")
        check()
        attempted = True
        device.install()
        check()
        opened = True
        driver.start(scenario["kind"], slot["serial"], check)
        count = driver.play(plan, trace, check)
        body.update(outcome="OBSERVED", observed_count=count)
    except Cancelled:
        body["outcome"] = "CANCELLED"
    except (TimeoutError, subprocess.TimeoutExpired):
        body["outcome"] = "TIMEOUT"
    except ERRORS:
        pass
    finally:
        closed = not opened
        if driver and driver.opened:
            try:
                encoded = driver.panel(scenario["kind"])
                photo = base64.b64decode(encoded, validate=True)
                if len(photo) <= 2 * 1024 * 1024 and photo.startswith(b"\x89PNG\r\n\x1a\n"):
                    body["screenshot_b64"] = encoded
            except ERRORS:
                pass
            try:
                driver.send("", 5, method="DELETE")
                closed = True
            except ERRORS:
                pass
        try:
            if attempted and device.cleanup() and closed:
                trace.append("CLEANED")
                body["cleanup"] = "VERIFIED"
            if lock and (not attempted or body["cleanup"] == "VERIFIED"):
                lock.unlink()
        except ERRORS:
            pass
    body["elapsed_ms"] = min(120000, round((monotonic() - start) * 1000))
    return client.call("complete", body)
