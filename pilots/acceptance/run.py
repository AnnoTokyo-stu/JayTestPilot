import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path("pilots/recovery").resolve()))
import drill as d

b = sys.argv[1]
i = int(b[-1])
s = d.src
d.names[s] = "jtp-p710-" + b
d.home = Path(os.environ["LOCALAPPDATA"]) / "jtp-p710" / b
d.out = Path("artifacts/p710") / b
d.ports[s] = 18100 + i


def dc(*args, **kw):
    return d.run(
        "compose",
        "-p",
        d.names[s],
        "--env-file",
        d.home / "source.env",
        "-f",
        "infrastructure/compose/compose.yaml",
        "-f",
        "infrastructure/compose/deploy.yaml",
        "-f",
        "pilots/recovery/compose.yaml",
        "-f",
        "pilots/acceptance/compose.yaml",
        *args,
        **kw,
    )


d.dc = lambda side, *a, **kw: dc(*a, **kw)


def credentials(role):
    f = d.home / (role + ".token")
    if not f.exists():
        f.write_text(secrets.token_hex(32))
    return f.read_text()


def config(projects):
    grants = [
        {
            "actor": "dr-admin",
            "role": "admin",
            "sha256": d.digest(credentials("source").encode()),
        }
    ]
    if projects:
        for role in ["operator", "reviewer", "viewer"]:
            grants.append(
                {
                    "actor": role,
                    "role": role,
                    "projects": projects,
                    "sha256": d.digest(credentials(role).encode()),
                }
            )
    f = d.home / "source.env"
    lines = [
        x
        for x in f.read_text().splitlines()
        if not x.startswith("JayTestPilot_ACCESS_GRANTS=")
    ]
    f.write_text(
        "\n".join(lines) + "\nJayTestPilot_ACCESS_GRANTS='" + json.dumps(grants) + "'\n"
    )


def main(action):
    if action == "init":
        d.home.mkdir(parents=True)
        d.out.mkdir(parents=True)
        lines = {
            k: secrets.token_hex(24)
            for k in ["POSTGRES_PASSWORD", "SUT_A_ORDER_TOKEN", "SUT_B_ORDER_TOKEN"]
        }
        lines.update(
            JTP_DASHBOARD_PORT=d.ports[s],
            JTP_DOCKER_SOCKET_GID=0,
            JayTestPilot_ACCESS_MODE="token",
        )
        for j, k in enumerate(["DR_NET", "DR_API_NET", "DR_WEB_NET", "DR_B_NET"]):
            lines[k] = f"10.247.{90 + i}.{16 * j}/28"
        (d.home / "source.env").write_text(
            "".join(f"{k}={v}\n" for k, v in lines.items())
        )
        config([])
        dc("config", "--quiet")
        assert not dc("ps", "-aq", stdout=subprocess.PIPE).stdout.strip()
        d.up(s, "postgres", "redis")
        d.blank(s)
        dc("run", "--rm", "--no-deps", "-T", "api", "alembic", "upgrade", "head")
        d.up(s, "api", "worker", "dashboard", "sut-a", "ui-sut")
        dc("ps", "--format", "{{.Service}} {{.Status}}")
        d.write(
            d.out / "ready.json",
            d.requests.get(
                d.endpoint(s).split("/api/")[0] + "/readyz", timeout=10
            ).json(),
        )
    elif action == "perf":
        path = d.home / "source.env"
        if "JTP_PERF_ENABLED=true" not in path.read_text():
            with path.open("a") as writer:
                writer.write("JTP_PERF_ENABLED=true\n")
        d.up(s, "api", "worker")
    elif action == "stop":
        config([])
        d.up(s, "api")
        for key in ("operator", "reviewer", "viewer"):
            assert (
                d.requests.get(
                    d.endpoint(s) + "/projects",
                    headers={"Authorization": "Bearer " + credentials(key)},
                    timeout=10,
                ).status_code
                == 401
            )
        print("operator reviewer viewer revoked (401)")
        dc("stop")
        assert not dc("ps", "-q", stdout=subprocess.PIPE).stdout.strip()
        print("no running services")
    else:
        if action == "roles":
            config(
                d.read(d.out / "prepare.json")["projects"]
                + [d.read(d.out / "plan.json")["project_id"]]
            )
            d.up(s, "api")
            return
        payload = {
            k: credentials(k) for k in ["source", "operator", "reviewer", "viewer"]
        }
        if (d.out / "prepare.json").exists():
            payload.update(d.read(d.out / "prepare.json"))
        data = d.run(
            "run",
            "--rm",
            "-i",
            "--network",
            d.names[s] + "_internal",
            "-e",
            "PYTHONPATH=/app:/app/backend",
            "-e",
            "JayTestPilot_SUT_A_BASE_URL=http://sut-a:8001",
            "-v",
            str(Path("pilots/acceptance/business.py").resolve()) + ":/business.py:ro",
            "jtp-p703-tests",
            "python",
            "/business.py",
            action,
            input=json.dumps(payload).encode(),
            stdout=subprocess.PIPE,
        ).stdout
        d.write(d.out / (action + ".json"), json.loads(data.splitlines()[-1]))


if __name__ == "__main__":
    main(sys.argv[2])
