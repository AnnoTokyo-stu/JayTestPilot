"""P7-06 isolated local pilot. No arbitrary APK, device commands or screenshots."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree

PKG = "org.jaytestpilot.counterpilot"
ROOT = Path(__file__).resolve().parents[2] / "artifacts/p706"
APK = ROOT / "panel/counter.apk"
SHA = "ffaf75bc618e37998d125e78f44c09f93d69bd73d920de3ea9d9d29060c4b044"
SDK = Path(os.environ.get("ANDROID_HOME", "."))
ADB = SDK / "platform-tools/adb.exe"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def command(*args):
    result = subprocess.run(args, capture_output=True, timeout=45, check=False)
    require(result.returncode == 0, "Device or SDK command failed")
    return result.stdout


def select(mode):
    if mode == "usb":
        serial = command(ADB, "-d", "get-serialno").decode().strip()
        require(
            re.fullmatch(r"[\w-]+", serial) and not serial.startswith("emulator-"),
            "USB phone required",
        )
        return serial
    require(re.fullmatch(r"mumu:[1-9]\d{0,4}", mode), "Select mumu:PORT or usb")
    serial = "127.0.0.1:" + mode.split(":")[1]
    require(
        serial.encode() + b"\tdevice" in command(ADB, "devices").splitlines(),
        "Connect MuMu first",
    )
    return serial


def check_apk():
    require(hashlib.sha256(APK.read_bytes()).hexdigest() == SHA, "Unapproved build")
    info = command(SDK / "build-tools/36.0.0/aapt.exe", "dump", "badging", APK)
    require(
        info.startswith(
            f"package: name='{PKG}' versionCode='2' versionName='1.1'".encode()
        ),
        "Wrong package",
    )
    require(
        b"application-debuggable" in info and b"uses-permission:" not in info,
        "Unexpected manifest",
    )


def controls(xml):
    nodes = list(ElementTree.fromstring(xml).iter("node"))
    require(nodes and all(n.get("package") == PKG for n in nodes), "Unexpected window")
    labels = [
        n.get("text", "")
        for n in nodes
        if re.fullmatch(r"Count: \d+", n.get("text", ""))
    ]
    require(len(labels) == 1, "Ambiguous counter")
    points = {}
    for key in ("Increment", "Reset"):
        targets = [
            n
            for n in nodes
            if n.get("content-desc") == key + " counter"
            and n.get("enabled") == "true"
            and n.get("clickable") == "true"
        ]
        require(len(targets) == 1, "Ambiguous control")
        rect = re.fullmatch(
            r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", targets[0].get("bounds", "")
        )
        require(rect, "Missing coordinates")
        a, b, c, d = map(int, rect.groups())
        require(c > a and d > b, "Invalid button")
        points[key] = (str((a + c) // 2), str((b + d) // 2))
    return int(labels[0].split()[1]), points


def sample_path(path):
    return re.fullmatch(
        rf"/data/app/(?:~~[\w+=-]+/)?{re.escape(PKG)}-[\w+=-]+/base\.apk", path
    )


def execute(mode, action):
    check_apk()
    serial = select(mode)

    def adb(*args):
        return command(ADB, "-s", serial, *args)

    def shell(*args):
        return adb("shell", *args).decode().strip()

    if mode == "usb":
        require(
            shell("getprop", "ro.kernel.qemu") != "1"
            and shell("getprop", "ro.boot.qemu") != "1",
            "Virtual device",
        )
    user = shell("am", "get-current-user")
    require(user.isdecimal(), "Cannot determine user")
    key = hashlib.sha256((mode.split(":")[0] + serial + user).encode()).hexdigest()[:16]
    lease = ROOT / (key + ".lease")
    run = ROOT / ("run-" + uuid4().hex[:10])
    run.mkdir()
    record = {
        "device": key,
        "kind": mode.split(":")[0],
        "android": shell("getprop", "ro.build.version.release"),
        "package": PKG,
        "version": "1.1",
        "sha256": SHA,
        "action": action,
        "events": [],
    }

    def log(event):
        record["events"].append(event)
        (run / "events.json").write_text(json.dumps(record, indent=2))
        print(run.name, event, flush=True)

    def present():
        lines = shell("pm", "list", "packages", "-u", PKG).splitlines()
        require(
            all(s.startswith("package:") for s in lines), "Package list unavailable"
        )
        return "package:" + PKG in lines

    def owner():
        require(
            lease.exists() and lease.read_text() == SHA and present(),
            "No matching installation",
        )
        path = shell("pm", "path", "--user", user, PKG).removeprefix("package:")
        require(sample_path(path), "Unexpected path")
        require(shell("sha256sum", path).split()[0] == SHA, "Installed APK mismatch")

    def launch():
        shell("am", "start", "-W", "--user", user, "-n", PKG + "/.CounterActivity")

    def state():
        if mode == "usb":
            data = adb("shell", "-tt", "uiautomator", "dump", "/dev/tty")
        else:
            data = adb("exec-out", "uiautomator", "dump", "/dev/stdout")
            if b"Segmentation fault" in data:
                log(
                    "MuMu dump process fault; requiring complete XML and validated controls"
                )
        start = data.find(b"<hierarchy")
        end = data.find(b"</hierarchy>")
        require(start >= 0 and end > start, "No UI tree")
        return controls(data[start : end + 12])

    def step(count, button=None):
        actual, points = state()
        log(f"count={actual}")
        require(actual == count, "Unexpected count")
        if button:
            focus = [
                s
                for s in shell("dumpsys", "window").splitlines()
                if "mCurrentFocus=" in s
            ]
            require(
                len(focus) == 1
                and PKG + "/" in focus[0]
                and shell("am", "get-current-user") == user,
                "Focus changed",
            )
            shell("input", "tap", *points[button])
            log(button)
        return actual

    log("begin")
    try:
        if action == "install":
            require(
                not present() and not lease.exists(),
                "Existing package or lease; refusing replacement",
            )
            require(
                b"Success" in adb("install", "--user", user, str(APK)),
                "Install rejected",
            )
            lease.write_text(SHA)
            owner()
            launch()
            step(0)
        elif action == "cleanup":
            owner()
            require(
                b"Success" in adb("uninstall", "--user", user, PKG),
                "Uninstall rejected",
            )
            require(not present(), "Removal unconfirmed")
            lease.unlink()
        else:
            owner()
            launch()
            step(0, "Increment")
            if action == "cancel":
                step(1, "Reset")
                step(0)
                log("cancelled after first step")
                return
            step(1, "Increment")
            step(2)
            shell("am", "force-stop", "--user", user, PKG)
            launch()
            observed = step(2)
            expected = 3 if action == "fault" else 2
            if observed != expected:
                png = adb(
                    "exec-out", "run-as", PKG, "--user", user, "cat", "files/panel.png"
                )
                require(
                    png.startswith(b"\x89PNG\r\n\x1a\n")
                    and png.endswith(b"IEND\xaeB\x60\x82"),
                    "No sample-only PNG",
                )
                (run / "failure.png").write_bytes(png)
            log(f"expected={expected} actual={observed}")
            step(2, "Reset")
            step(0)
            require(observed == expected, "Controlled assertion failure")
        log("passed")
    except (
        RuntimeError,
        OSError,
        subprocess.SubprocessError,
        ElementTree.ParseError,
        ValueError,
        IndexError,
    ) as exc:
        log(
            "failed: "
            + (str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__)
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("device", help="usb or mumu:PORT")
    parser.add_argument(
        "action", choices=["install", "play", "cancel", "fault", "replay", "cleanup"]
    )
    options = parser.parse_args()
    execute(options.device, options.action)
