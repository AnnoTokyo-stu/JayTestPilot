"""Exercise both CI clients against a TLS loopback bridge to the enterprise API."""

import json
import ssl
import subprocess
import sys
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from pathlib import Path
from threading import Thread

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import get_settings
from app.db import utcnow
from tests.integration.test_enterprise_access import (
    API,
    ENTERPRISE,
    account,
    bearer,
    enterprise_fixture,  # noqa: F401
    grant,
    member,
    ok,
    setup_org,
)

pytestmark = pytest.mark.requires_db
REPORT = Path(__file__).resolve().parents[2] / "scripts" / "report-ci.py"


@pytest.fixture
def dashboard(enterprise, tmp_path):
    client = enterprise[0]
    seen = []

    class Bridge(BaseHTTPRequestHandler):
        def do_POST(self):
            data = self.rfile.read(int(self.headers["Content-Length"]))
            response = client.post(self.path, headers={"Authorization": self.headers["Authorization"]},
                                   json=json.loads(data))
            seen.append((data, response.status_code))
            # The first terminal write commits, but its acknowledgement is lost.
            lost = response.status_code == 200 and json.loads(data)["status"] != "PENDING"
            self.send_response(503 if lost and seen.count(seen[-1]) == 1 else response.status_code)
            self.end_headers()

        def log_message(self, *_args):
            pass

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    now = utcnow()
    cert = (x509.CertificateBuilder().issuer_name(name).subject_name(name)
            .serial_number(x509.random_serial_number()).public_key(key.public_key())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(minutes=10))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]), False)
            .sign(key, hashes.SHA256()))
    trust = tmp_path / "test.pem"
    trust.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private = tmp_path / "key.pem"
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(trust, private)
    private.unlink()
    with ThreadingHTTPServer(("127.0.0.1", 0), Bridge) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"https://127.0.0.1:{server.server_port}", str(trust), seen
        finally:
            server.shutdown()
            thread.join(timeout=5)


def test_ci_https_retries_scope_and_evidence(enterprise, dashboard, tmp_path):
    client, bootstrap, settings, unique = enterprise
    base, trust, seen = dashboard
    label = unique("callback")
    org, admin, (project, other) = setup_org(client, bootstrap, label, label)
    bindings, tokens = {}, {}
    for platform in ("github", "jenkins"):
        ci, tokens[platform] = account(client, bootstrap, label + platform, "ci")
        member(client, admin, org, ci["id"])
        grant(client, admin, org, project, ci["id"], "operator")
        bindings[platform] = {"platform": platform, "pipeline": "org/repo/ci", "project_id": project,
                              "host": platform + ".example.test", "account_id": ci["id"]}
    settings.setenv("JayTestPilot_CI_SOURCES", json.dumps(bindings))
    get_settings.cache_clear()

    def send(platform, status, env, **changes):
        result = subprocess.run([sys.executable, str(REPORT), platform, status], cwd=tmp_path,
                                env={**env, **changes}, capture_output=True, timeout=40)
        assert changes.get("JTP_CI_TOKEN", env["JTP_CI_TOKEN"]).encode() not in result.stdout + result.stderr
        return result.returncode

    for platform, token in tokens.items():
        host = "https://" + bindings[platform]["host"]
        url = f"{API}/ci-sources/{platform}/builds"
        for number, outcome in enumerate(("success", "failure"), 1):
            build = str(number)
            root = tmp_path / platform / build
            run = root / "run-current"
            run.mkdir(parents=True)
            failures = int(outcome == "failure")
            (run / "pytest.xml").write_text(f'<testsuite tests="3" failures="{failures}" skipped="1"/>')
            env = {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1", "SSL_CERT_FILE": trust,
                   "JTP_CI_URL": base, "JTP_CI_SOURCE": platform, "JTP_CI_TOKEN": token, "JTP_CI_PROJECT": project,
                   "JTP_CI_EVIDENCE_DIR": str(root), "GITHUB_REPOSITORY": "org/repo", "GITHUB_WORKFLOW": "ci",
                   "GITHUB_RUN_ID": build, "GITHUB_RUN_ATTEMPT": "1", "GITHUB_SHA": "a"*40,
                   "GITHUB_SERVER_URL": host, "JOB_NAME": "org/repo/ci", "BUILD_NUMBER": build,
                   "GIT_COMMIT": "b"*40, "BUILD_URL": host + "/job/ci/" + build + "/"}

            before = len(seen)
            code = send(platform, "pending", env)
            assert code == 0
            pending = json.loads(seen[-1][0])
            code = send(platform, outcome, env)
            assert code == 0
            assert len(seen) == before + 3 and seen[-1] == seen[-2] and seen[-1][1] == 200
            final = json.loads(seen[-1][0])
            assert final["junit"] == {"tests": 3, "failures": failures, "errors": 0, "skipped": 1}
            suffix = "#artifacts" if platform == "github" else "artifact/"
            assert final["evidence_url"] == final["build_url"] + suffix
            code = send(platform, "pending", env)
            assert code == 1 and seen[-1][1] == 409 and len(seen) == before + 4
            wrong = tokens["jenkins" if platform == "github" else "github"]
            code = send(platform, outcome, env, JTP_CI_TOKEN=wrong)
            assert code == 1 and seen[-1][1] == 401
            assert len(seen) == before + 5
            assert client.post(url, headers=bearer(token), json={**pending, "project_id": other}).status_code == 403
            assert client.post(url, headers=bearer(token), json={
                **final, "evidence_url": "https://other.example.test/file",
            }).status_code == 400

    rows = ok(client.get(f"{API}/ci-builds", headers=admin, params={"project_id": project}), 200)["items"]
    assert len(rows) == 4
    assert {(r["platform"], r["build"], r["status"]) for r in rows} == {
        (p, b, status) for p in tokens for b, status in (("1", "PASSED"), ("2", "FAILED"))
    }
    records = ok(client.get(f"{ENTERPRISE}/organizations/{org}/audit", headers=admin,
                            params={"project_id": project, "action": "ci.report"}), 200)["items"]
    assert len(records) == 8 and {r["resource_ref"] for r in records} == {row["id"] for row in rows}
