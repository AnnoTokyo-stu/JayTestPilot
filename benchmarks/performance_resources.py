"""Collect resource usage only for services of the temporary acceptance project."""

import json
import os
import time
from contextlib import closing
from pathlib import Path

import docker

project = os.environ["PERF_PROJECT"]
if not project.startswith("jtp-ci-run-"):
    raise ValueError("Requires an isolated CI project")
with closing(docker.from_env()) as client:
    targets = {}
    for service in ("postgres", "api", "worker", "sut-a"):
        container = client.containers.get(f"{project}-{service}-1")
        labels = container.labels
        assert labels["com.docker.compose.project"] == project
        assert labels["com.docker.compose.service"] == service
        targets[service] = container
    with Path("/output/services.jsonl").open("w") as stream:
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline and not Path("/output/stats.done").exists():
            for service, container in targets.items():
                stats = container.stats(stream=False, one_shot=True)
                print(json.dumps({
                    "service": service, "at_ms": int(time.time() * 1000),
                    "cpu_ns": stats["cpu_stats"]["cpu_usage"]["total_usage"],
                    "memory_bytes": stats["memory_stats"]["usage"],
                }), file=stream, flush=True)
            time.sleep(0.5)
