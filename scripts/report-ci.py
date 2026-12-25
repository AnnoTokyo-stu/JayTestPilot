"""Send a build summary to an explicitly configured JayTestPilot instance."""

import argparse
import json
import os
import ssl
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

STATUS = {
    "pending": "PENDING", "success": "PASSED", "failure": "FAILED",
    "unstable": "FAILED", "cancelled": "CANCELLED", "aborted": "CANCELLED",
    "skipped": "ERROR", "not_built": "ERROR",
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def junit_counts(root: Path):
    paths = list(root.glob("run-*/pytest.xml"))
    if not paths:
        return None
    report = max(paths, key=lambda path: path.stat().st_mtime_ns)
    xml = ElementTree.parse(report).getroot()
    suites = [node for node in xml.iter("testsuite") if node.find("testsuite") is None]
    return {
        key: sum(int(suite.get(key, "0")) for suite in suites)
        for key in ("tests", "failures", "errors", "skipped")
    }


def build_report(platform: str, status: str, root: Path, env: dict) -> dict:
    if platform == "github":
        pipeline = env["GITHUB_REPOSITORY"] + "/" + env["GITHUB_WORKFLOW"]
        build = env["GITHUB_RUN_ID"]
        attempt = int(env["GITHUB_RUN_ATTEMPT"])
        commit = env["GITHUB_SHA"]
        url = env["GITHUB_SERVER_URL"] + f"/{env['GITHUB_REPOSITORY']}/actions/runs/{build}"
    else:
        pipeline, build = env["JOB_NAME"], env["BUILD_NUMBER"]
        attempt, commit, url = 1, env["GIT_COMMIT"], env["BUILD_URL"]
    report = {
        "project_id": env["JTP_CI_PROJECT"], "platform": platform, "pipeline": pipeline,
        "build": build, "attempt": attempt, "commit": commit, "status": STATUS[status],
        "build_url": url,
    }
    if status != "pending":
        report["junit"] = junit_counts(root)
        if report["junit"] is not None:
            report["evidence_url"] = url + ("#artifacts" if platform == "github" else "artifact/")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=("github", "jenkins"))
    parser.add_argument("status", choices=STATUS)
    parser.add_argument("--evidence", type=Path, default=Path(os.environ.get("JTP_CI_EVIDENCE_DIR") or "artifacts/ci"))
    args = parser.parse_args()
    try:
        endpoint = os.environ["JTP_CI_URL"].rstrip("/")
        url = urlsplit(endpoint)
        if url.scheme != "https" or not url.hostname or url.username or url.query or url.fragment:
            raise ValueError("CI report endpoint must be HTTPS")
        source = quote(os.environ["JTP_CI_SOURCE"], safe="")
        payload = build_report(args.platform, args.status, args.evidence, os.environ)
        request = Request(
            f"{endpoint}/api/v1/ci-sources/{source}/builds",
            data=json.dumps(payload).encode(), method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + os.environ["JTP_CI_TOKEN"],
            },
        )
        opener = build_opener(NoRedirect)
        # Reuse the same serialized event even if the evidence directory changes.
        for attempt in range(3):
            try:
                with opener.open(request, timeout=10) as response:
                    print(f"CI report received (HTTP {response.status})")
                break
            except HTTPError as exc:
                exc.close()
                if exc.code not in {408, 502, 503, 504} or attempt == 2:
                    raise
            except OSError as exc:
                if isinstance(getattr(exc, "reason", exc), ssl.SSLError) or attempt == 2:
                    raise
            print(f"CI report temporarily unavailable, retry {attempt + 1}/2")
            time.sleep(0.25 * 2**attempt)
    except HTTPError as exc:
        print(f"CI reporting failed (HTTP {exc.code})")
        return 1
    except (KeyError, ValueError, ElementTree.ParseError, OSError, URLError):
        print("CI reporting failed (metadata, report or connection)")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
