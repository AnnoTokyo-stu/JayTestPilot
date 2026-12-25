"""Local P7-05 drill. Only new project names and blank restore targets."""

import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import requests

batch = sys.argv[1]
if not re.fullmatch(r"[a-z0-9]{6,15}", batch):
    raise ValueError("use a fresh alphanumeric batch")
home = Path(os.environ["LOCALAPPDATA"]) / "jtp-p705" / batch
out = Path("artifacts/p705") / batch
save = home / "backup"
src, dst = "source", "restore"
names = {side: f"jtp-p705-{batch}-{side}" for side in [src, dst]}
ports = {src: 18086, dst: 18085}
db = ["-U", "JayTestPilot", "-d", "JayTestPilot"]
env = os.environ.copy()
for key in list(env):
    if key.upper().startswith(
        ("JTP_", "JAYTESTPILOT_", "DR_", "COMPOSE_", "SUT_", "POSTGRES_")
    ):
        del env[key]


def now():
    return datetime.now(UTC).isoformat()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def run(*args, **kwargs):
    cmd = ["docker", *map(str, args)]
    return subprocess.run(cmd, check=True, env=env, timeout=300, **kwargs)


def dc(side, *args, **kwargs):
    return run(
        "compose",
        "-p",
        names[side],
        "--env-file",
        home / (side + ".env"),
        "-f",
        "infrastructure/compose/compose.yaml",
        "-f",
        "infrastructure/compose/deploy.yaml",
        "-f",
        "pilots/recovery/compose.yaml",
        *args,
        **kwargs,
    )


def sql(side, stmt):
    return (
        dc(
            side,
            "exec",
            "-T",
            "postgres",
            "psql",
            "-X",
            "-v",
            "ON_ERROR_STOP=1",
            *db,
            "-Atc",
            stmt,
            stdout=subprocess.PIPE,
        )
        .stdout.decode()
        .strip()
    )


def blank(side):
    count = sql(
        side, "SELECT count(*) FROM pg_class WHERE relnamespace='public'::regnamespace"
    )
    if count != "0":
        raise RuntimeError("refused non-empty database")
    write(
        out / (side + "-blank.json"),
        {"at": now(), "project": names[side], "public_relations": int(count)},
    )


def up(side, *services):
    dc(side, "up", "-d", "--wait", "--no-build", "--wait-timeout", "125", *services)


def init():
    home.mkdir(parents=True, exist_ok=False)
    out.mkdir(parents=True, exist_ok=False)
    base = int(os.getenv("DR_NET_BASE", "75"))
    if not 0 <= base <= 254:
        raise ValueError("invalid network range")
    for side, octet in [(src, base), (dst, base + 1)]:
        token = secrets.token_hex(32)
        (home / (side + ".token")).write_text(token)
        grants = [
            {"actor": "dr-admin", "role": "admin", "sha256": digest(token.encode())}
        ]
        lines = {
            k: secrets.token_hex(24)
            for k in ["POSTGRES_PASSWORD", "SUT_A_ORDER_TOKEN", "SUT_B_ORDER_TOKEN"]
        }
        lines.update(
            JTP_DASHBOARD_PORT=ports[side],
            JTP_DOCKER_SOCKET_GID="0",
            JayTestPilot_ACCESS_MODE="token",
            JayTestPilot_ACCESS_GRANTS="'" + json.dumps(grants) + "'",
        )
        for i, k in enumerate(["DR_NET", "DR_API_NET", "DR_WEB_NET", "DR_B_NET"]):
            lines[k] = f"10.247.{octet}.{16 * i}/28"
        (home / (side + ".env")).write_text(
            "".join(f"{k}={v}\n" for k, v in lines.items())
        )
        dc(side, "config", "--quiet")
        if dc(side, "ps", "-aq", stdout=subprocess.PIPE).stdout.strip():
            raise RuntimeError("project already exists")
    dc(src, "build", "sut-a", stdout=subprocess.PIPE)
    up(src, "postgres", "redis")
    blank(src)
    dc(src, "run", "--rm", "--no-deps", "-T", "api", "alembic", "upgrade", "head")
    up(src, "api", "dashboard", "worker", "sut-a", "ui-sut")
    dc(src, "ps", "--format", "{{.Service}} {{.Status}} {{.Ports}}")


def seed():
    if (out / "samples.json").exists():
        raise RuntimeError("this batch is already seeded")
    data = run(
        "run",
        "--rm",
        "-i",
        "--network",
        names[src] + "_internal",
        "-e",
        "PYTHONPATH=/app:/app/backend",
        "-e",
        "JayTestPilot_SUT_A_BASE_URL=http://sut-a:8001",
        "-v",
        str(Path("pilots/recovery/seed.py").resolve()) + ":/seed.py:ro",
        "jtp-p703-tests",
        "python",
        "/seed.py",
        input=(home / "source.token").read_bytes(),
        stdout=subprocess.PIPE,
    )
    rows = [
        json.loads(line) for line in data.stdout.splitlines() if line.startswith(b"{")
    ]
    assert len(rows) == 2
    write(out / "samples.json", rows)
    print(rows)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def fetch(session, method, url, expected=200, **kwargs):
    response = session.request(method, url, timeout=15, allow_redirects=False, **kwargs)
    if response.status_code != expected:
        raise RuntimeError(f"{method} {url} {response.status_code} expected {expected}")
    return response


def endpoint(side):
    return f"http://127.0.0.1:{ports[side]}/api/v1"


def login(side):
    s = requests.Session()
    s.trust_env = False
    base = endpoint(side)
    fetch(s, "GET", base.removesuffix("/api/v1") + "/readyz")
    fetch(s, "GET", base + "/projects", 401)
    s.headers["Sec-Fetch-Site"] = "same-origin"
    token = (home / (side + ".token")).read_text()
    if side == dst:
        stale = (home / "source.token").read_text()
        fetch(
            s,
            "POST",
            base + "/access/session",
            401,
            headers={"Authorization": "Bearer " + stale},
        )
    fetch(
        s,
        "POST",
        base + "/access/session",
        204,
        headers={"Authorization": "Bearer " + token},
    )
    info = fetch(s, "GET", base + "/access/session").json()
    assert (
        info["authenticated"]
        and info["mode"] == "token"
        and info["actor"] == "dr-admin"
    )
    return s


def check(side, folder):
    from io import BytesIO
    from zipfile import ZipFile

    folder.mkdir(parents=True, exist_ok=True)
    base = endpoint(side)
    samples = read(out / "samples.json")
    s = login(side)

    def get(path, project):
        return fetch(s, "GET", base + path, params={"project_id": project})

    order = samples[0]["order"]
    review = get("/preflight-runs/" + order["preflight_id"], order["project_id"]).json()
    assert (
        review["approval_status"] == "APPROVED" and review["digest"] == order["digest"]
    )
    proof = {
        "preflight": order,
        "approved": review["approval_status"],
        "runs": [],
        "attachments": [],
    }
    for sample in samples:
        project = sample.get("project", order["project_id"])
        path = "/test-runs/" + sample["run"]
        result = get(path, project).json()
        assert (
            result["run_id"] == sample["run"]
            and result["evidence_status"] == "COMPLETE"
        )
        if sample.get("reason"):
            assert (
                result["reason_code"] == sample["reason"]
                and result["approval_digest"] == sample["digest"]
            )
        else:
            assert [r["http_status"] for r in result["steps"]] == [
                200,
                201,
                200,
                200,
                409,
                200,
                200,
            ]
        evidence = get(path + "/evidence/" + result["evidence"]["id"], project).json()
        encoded = json.dumps(
            evidence["content"],
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode()
        assert digest(encoded) == evidence["sha256"]
        proof["runs"].append(
            {
                "run": sample["run"],
                "evidence_sha256": digest(encoded),
                "steps": [r["status"] for r in result["steps"]],
            }
        )
        for item in result.get("attachments", []):
            url = path + "/attachments/" + item["id"]
            blob = get(url, project).content
            assert digest(blob) == item["sha256"]
            if item["kind"] == "SCREENSHOT":
                assert blob.startswith(b"\x89PNG")
                name = "failure.png"
            else:
                assert item["kind"] == "PLAYWRIGHT_TRACE"
                assert get(url + "/timeline", project).json()["total"] > 0
                with ZipFile(BytesIO(blob)) as z:
                    assert z.testzip() is None and z.namelist()
                name = "trace.zip"
            if side == dst:
                assert (save / name).read_bytes() == blob
            (folder / name).write_bytes(blob)
            proof["attachments"].append(
                {
                    "file": name,
                    "id": item["id"],
                    "sha256": digest(blob),
                    "bytes": len(blob),
                }
            )
    proof["attachments"].sort(key=lambda a: a["file"])
    assert {a["file"] for a in proof["attachments"]} == {"failure.png", "trace.zip"}
    write(folder / "checks.json", proof)
    return proof


def snapshot(side):
    tables = sql(
        side,
        "select tablename from pg_tables where schemaname='public' order by tablename",
    ).splitlines()
    assert all(re.fullmatch("[a-z0-9_]+", name) for name in tables)
    query = " union all ".join(
        f"""select '{name}',count(*),encode(sha256(convert_to(coalesce(string_agg(h,'' order by h),''),'UTF8')),'hex')
        from (select encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex') h from public."{name}" t) q"""
        for name in tables
    )
    rows = {}
    for line in sql(side, query).splitlines():
        name, count, sha = line.split("|")
        rows[name] = {"count": int(count), "sha256": sha}
    assert len(rows) == len(tables) and rows["task_approvals"]["count"] >= 2
    return {
        "migration": sql(
            side, "select version_num from alembic_version order by version_num"
        ),
        "tables": rows,
        "sequences": sql(
            side,
            "select sequencename,last_value from pg_sequences where schemaname='public' order by 1",
        ),
    }


def image_ids(side):
    result = {}
    for service in [
        "api",
        "dashboard",
        "worker",
        "postgres",
        "redis",
        "sut-a",
        "ui-sut",
    ]:
        value = run(
            "inspect",
            "--format",
            "{{.Image}}",
            names[side] + "-" + service + "-1",
            stdout=subprocess.PIPE,
        )
        result[service] = value.stdout.decode().strip()
    return result


def marker(name):
    s = login(src)
    data = fetch(
        s, "POST", endpoint(src) + "/projects", 201, json={"name": batch + "-" + name}
    ).json()
    return {"id": data["id"], "name": data["name"], "acknowledged": now()}


def marker_present(side, item):
    if not re.fullmatch("proj_[a-zA-Z0-9]+", item["id"]):
        raise ValueError("invalid marker")
    return (
        sql(side, "select name from projects where id='" + item["id"] + "'")
        == item["name"]
    )


def files(folder):
    return {
        file.name: {"bytes": file.stat().st_size, "sha256": digest(file.read_bytes())}
        for file in sorted(folder.iterdir())
        if file.is_file() and file.name != "manifest.json"
    }


def backup():
    if not (out / "samples.json").is_file():
        raise RuntimeError("seed the source before backup")
    save.mkdir(exist_ok=False)
    dc(src, "stop", "worker")
    assert (
        sql(
            src,
            "select count(*) from agent_tasks where status not in ('SUCCEEDED','FAILED','CANCELLED','TIMEOUT')",
        )
        == "0"
    )
    write(save / "images.json", image_ids(src))
    write(
        save / "settings.json",
        {
            "access_mode": "token",
            "ports": ports,
            "projects": names,
            "model_enabled": False,
            "worker_concurrency": 1,
            "compose_sha256": digest(Path("pilots/recovery/compose.yaml").read_bytes()),
        },
    )
    start = time.monotonic()
    before = marker("before")
    acknowledged = time.monotonic()
    assert marker_present(src, before)
    check(src, save)
    write(save / "source.json", snapshot(src))
    with (save / "database.dump").open("xb") as f:
        dc(src, "exec", "-T", "postgres", "pg_dump", *db, "-Fc", stdout=f)
    with (save / "database.dump").open("rb") as f:
        toc = dc(
            src,
            "exec",
            "-T",
            "postgres",
            "pg_restore",
            "--list",
            stdin=f,
            stdout=subprocess.PIPE,
        ).stdout
        assert b"TABLE DATA public execution_attachments" in toc
    manifest = files(save)
    write(save / "manifest.json", manifest)
    write(out / "manifest.json", manifest)
    for name in ("source.json", "images.json", "checks.json", "settings.json"):
        write(out / name, read(save / name))
    backup_seconds = time.monotonic() - start
    post = marker("after")
    assert marker_present(src, post)
    incident = time.monotonic()
    event = {
        "batch": batch,
        "before": before,
        "post": post,
        "backup_s": round(backup_seconds, 3),
        "interruption": now(),
        "rpo_s": round(incident - acknowledged, 3),
        "incident_clock": incident,
    }
    write(out / "incident.json", event)
    dc(src, "stop", "dashboard", "api", "sut-a", "ui-sut", "redis", "postgres")
    assert not dc(src, "ps", "-q", stdout=subprocess.PIPE).stdout.strip()
    return event


def restore(event):
    stages = {}

    def mark(step):
        stages[step] = round(time.monotonic() - event["incident_clock"], 3)
        print(step, stages[step])
        write(out / "progress.json", stages)

    mark("source_down")
    if not files(save) == read(save / "manifest.json") == read(out / "manifest.json"):
        raise RuntimeError("backup checksum mismatch")
    if dc(dst, "ps", "-aq", stdout=subprocess.PIPE).stdout.strip():
        raise RuntimeError("target must be new")
    if run(
        "volume",
        "ls",
        "-q",
        "--filter",
        "label=com.docker.compose.project=" + names[dst],
        stdout=subprocess.PIPE,
    ).stdout.strip():
        raise RuntimeError("target volume already exists")
    mark("backup_verified")
    up(dst, "postgres")
    blank(dst)
    mark("empty_confirmed")
    with (save / "database.dump").open("rb") as f:
        dc(
            dst,
            "exec",
            "-T",
            "postgres",
            "pg_restore",
            *db,
            "--no-owner",
            "--no-privileges",
            "--exit-on-error",
            "--single-transaction",
            stdin=f,
        )
    mark("database_restored")
    after = snapshot(dst)
    write(out / "restored.json", after)
    assert after == read(save / "source.json"), "logical table digest mismatch"
    assert marker_present(dst, event["before"]) and not marker_present(
        dst, event["post"]
    )
    mark("all_tables_verified")
    up(dst, "redis", "api", "dashboard", "worker", "sut-a", "ui-sut")
    mark("services_ready")
    assert image_ids(dst) == read(save / "images.json")
    assert check(dst, out / "download") == read(save / "checks.json")
    mark("evidence_reopened")
    timings = {
        "rto_s": stages["evidence_reopened"],
        "rpo_s": event["rpo_s"],
        "finished": now(),
        "rto_goal_s": 1800,
        "rpo_goal_s": 900,
        "matched_tables": len(after["tables"]),
        "matching_images": len(image_ids(dst)),
        "source_token_rejected": True,
        "anonymous_rejected": True,
        "restored_login": True,
        "marker_before": True,
        "marker_after": False,
    }
    write(out / "result.json", timings)
    print(timings)


def verify():
    """Read-only postflight. Recheck the actual restored stack and private backup."""
    assert files(save) == read(save / "manifest.json") == read(out / "manifest.json")
    assert snapshot(dst) == read(out / "restored.json") == read(save / "source.json")
    assert image_ids(dst) == read(save / "images.json")
    assert check(dst, out / "postflight") == read(out / "download/checks.json")
    incident = read(out / "incident.json")
    assert marker_present(dst, incident["before"])
    assert not marker_present(dst, incident["post"])
    print(
        "Verified backup, restored database, marker boundary, images and authenticated downloads"
    )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    match sys.argv[2]:
        case "init":
            init()
        case "seed":
            seed()
        case "probe":
            check(src, out / "probe")
            print(len(snapshot(src)["tables"]))
        case "drill":
            restore(backup())
        case "verify":
            verify()
        case _:
            raise SystemExit("drill.py BATCH init|seed|probe|drill|verify")
