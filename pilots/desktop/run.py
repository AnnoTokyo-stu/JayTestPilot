import json
import socket
import subprocess
import sys
import uuid
from pathlib import Path
from time import monotonic, sleep

BASE = Path(__file__).resolve().parent
IMAGE = "eclipse-mosquitto@sha256:fa12172a051310efe5bcb7a6a11b77bd5faacb82cbacd7742aa758bf024fd8e4"


def docker(*args):
    return subprocess.check_output(
        ["docker", *args], text=True, stderr=subprocess.STDOUT, timeout=35
    ).strip()


def listening(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def run(mode):
    name = "p708-" + uuid.uuid4().hex[:10]
    out = BASE.parents[1] / "artifacts" / "p708" / name
    out.mkdir(parents=True)
    print(mode, name, flush=True)
    config = out / "mosquitto.conf"
    config.write_text(
        "listener 1883\nallow_anonymous true\npersistence false\nlog_dest stdout\nlog_type all\nconnection_messages true\n",
        encoding="ascii",
    )
    ports = []
    cid = None
    with (out / "server.jsonl").open("w") as log:
        server = subprocess.Popen(
            [sys.executable, str(BASE / "endpoints.py")],
            stdin=subprocess.PIPE,
            stdout=log,
            text=True,
        )
        try:
            deadline = monotonic() + 8
            while not (out / "server.jsonl").stat().st_size:
                if monotonic() > deadline or server.poll() is not None:
                    raise RuntimeError("server startup failed")
                sleep(0.1)
            ready = json.loads((out / "server.jsonl").read_text().splitlines()[0])
            ports = [ready["tcp"], ready["ws"]]
            cid = docker(
                "run",
                "-d",
                "--name",
                name,
                "-p",
                "127.0.0.1::1883",
                "-v",
                f"{config}:/mosquitto/config/mosquitto.conf:ro",
                IMAGE,
            ).splitlines()[-1]
            port = int(docker("port", cid, "1883/tcp").split(":")[-1])
            ports.append(port)
            deadline = monotonic() + 15
            while "running" not in docker("logs", cid) or not listening(port):
                if monotonic() > deadline:
                    raise RuntimeError("broker readiness")
                sleep(0.2)
            result = subprocess.run(
                [
                    sys.executable,
                    str(BASE / "client.py"),
                    str(out),
                    *map(str, ports),
                    mode,
                ],
                timeout=50,
            )
            print("exit", result.returncode, flush=True)
        finally:
            server.communicate("\n", timeout=10)
            if cid:
                docker("stop", "-t", "3", cid)
                (out / "broker.log").write_text(docker("logs", cid))
                docker("rm", "-v", cid)
            state = dict(
                mode=mode,
                ports=ports,
                server=server.returncode,
                listeners=[p for p in ports if listening(p)],
                container=docker("ps", "-aq", "--filter", "name=^/" + name + "$"),
            )
            (out / "cleanup.json").write_text(json.dumps(state))
            if state["listeners"] or state["container"] or state["server"]:
                raise RuntimeError(state)
    if result.returncode != int(mode == "fault"):
        raise RuntimeError("unexpected client exit")
    if mode == "fault" and "Q17 TOTAL 299" not in (out / "client.jsonl").read_text():
        raise RuntimeError("unrelated failure")


if __name__ == "__main__":
    for mode in sys.argv[1:] or ["positive", "fault", "replay"]:
        run(mode)
