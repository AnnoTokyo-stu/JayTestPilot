"""CLI for scoped, reviewed imports. Credentials come from JTP_TOKEN."""

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def read_asset(path, kind):
    if not path.is_dir():
        return path.read_bytes().decode()
    if kind != "postman" or path.is_symlink():
        raise ValueError("Expected a local Postman v3 directory")
    files = {}
    total = 0
    for entry in sorted(path.rglob("*")):
        if entry.is_symlink():
            raise ValueError("Links are not supported")
        if entry.is_dir():
            continue
        name = entry.relative_to(path).as_posix()
        if not entry.is_file() or not (name.endswith(".request.yaml") or
                                       name.endswith(".resources/definition.yaml")):
            raise ValueError("Unexpected file in collection directory")
        total += entry.stat().st_size
        if total > 250000 or len(files) >= 100:
            raise ValueError("Collection exceeds import limits")
        files[name] = entry.read_bytes().decode()
    return json.dumps({"v3_files": files}, ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["preflight", "import", "approve", "start", "status", "cancel", "wait"])
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--project", required=True)
    parser.add_argument("--run")
    parser.add_argument("--digest")
    parser.add_argument("--kind", choices=["postman", "jmeter"])
    parser.add_argument("--asset", type=Path)
    parser.add_argument("--environment")
    parser.add_argument("--variables", type=Path)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--index", type=int)
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    base = args.url.rstrip("/") + "/api/v1/compatibility-runs/"
    context = {"project_id": args.project}
    query = "?" + urlencode(context)

    def send(path, data=None):
        request = Request(base + path, headers={"Content-Type": "application/json"})
        if token := os.getenv("JTP_TOKEN"):
            request.add_header("Authorization", "Bearer " + token)
        with urlopen(request, json.dumps(data).encode() if data else None, timeout=20) as response:
            return response.read()

    if args.action in {"preflight", "import"}:
        if not args.asset or not args.kind or not args.environment:
            parser.error("--asset, --environment and --kind are required")
        payload = dict(context, environment_id=args.environment, kind=args.kind,
                       source=read_asset(args.asset, args.kind), index=args.index, timeout=args.timeout,
                       environment=args.variables.read_bytes().decode() if args.variables else "",
                       csv=args.csv.read_bytes().decode() if args.csv else "")
        result = json.loads(send(args.action, payload))
    else:
        if not args.run or not args.run.startswith("compat_") or not args.run[7:].isalnum():
            parser.error("Provide a valid --run")
        if args.action in {"status", "wait"}:
            deadline = time.monotonic() + 150
            while True:
                result = json.loads(send(args.run + query))
                result.pop("inputs", None)
                if args.action == "status" or result["state"] not in {"QUEUED", "RUNNING"}:
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError("Polling deadline exceeded")
                time.sleep(0.5)
        else:
            body = context.copy()
            if args.action == "approve":
                if not args.digest:
                    parser.error("Provide the reviewed --digest")
                body["digest"] = args.digest
            result = json.loads(send(args.run + "/" + args.action, body))
        for kind, checksum in (result.get("evidence") or {}).get("attachments", {}).items():
            if kind not in {"report", "jtl", "log"}:
                raise ValueError("Unexpected attachment")
            content = send(args.run + "/attachments/" + kind + query)
            if hashlib.sha256(content).hexdigest() != checksum:
                raise ValueError("Evidence digest mismatch")
            if kind == "report":
                result["report"] = json.loads(content)
            if args.output:
                args.output.mkdir(parents=True, exist_ok=True)
                (args.output / f"{args.run}.{kind}").write_bytes(content)
    print(json.dumps(result, ensure_ascii=False))
    if args.action == "preflight" and any(
        e["status"] == "UNSUPPORTED" or (e["status"] != "READY" and (
            args.index is None or e.get("index", args.index) == args.index
        ))
        for e in result["entries"]
    ):
        return 2
    return int(result.get("state") in {"FAILED", "TIMEOUT", "CANCELLED"})


if __name__ == "__main__":
    try:
        sys.exit(main())
    except HTTPError as exc:
        print(json.dumps({"status": exc.code, "error": exc.read().decode(errors="replace")}))
        sys.exit(2)
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}))
        sys.exit(2)
