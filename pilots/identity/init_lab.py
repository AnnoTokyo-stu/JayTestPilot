import hashlib
import json
import os
import secrets
import uuid
from pathlib import Path

root = Path(os.environ["LOCALAPPDATA"]) / "jtp-p702"
root.mkdir(exist_ok=False)
actors = ["alpha", "beta", "review"]
tokens = {a: secrets.token_hex(32) for a in actors + ["bootstrap"]}
(root / "actors.private").write_text(json.dumps(tokens))
callback = "http://127.0.0.1:18082/api/v1/access/oidc/callback"
secret = secrets.token_hex(32)
realm = root / "realm.json"
users = [
    {
        "id": str(uuid.uuid4()),
        "username": a,
        "enabled": True,
        "firstName": a,
        "lastName": "Lab",
        "email": a + "@example.invalid",
        "emailVerified": True,
        "credentials": [
            {"type": "password", "temporary": False, "value": secrets.token_hex(24)}
        ],
    }
    for a in actors
]
realm.write_text(
    json.dumps(
        {
            "realm": "jtp-lab",
            "enabled": True,
            "users": users,
            "sslRequired": "none",
            "eventsEnabled": True,
            "clients": [
                {
                    "clientId": "jtp-web",
                    "protocol": "openid-connect",
                    "publicClient": False,
                    "secret": secret,
                    "standardFlowEnabled": True,
                    "directAccessGrantsEnabled": False,
                    "implicitFlowEnabled": False,
                    "redirectUris": [callback],
                    "attributes": {"pkce.code.challenge.method": "S256"},
                }
            ],
        }
    )
)
env = {
    k: secrets.token_hex(24)
    for k in [
        "POSTGRES_PASSWORD",
        "SUT_A_ORDER_TOKEN",
        "SUT_B_ORDER_TOKEN",
        "P7_KC_ADMIN_PASSWORD",
    ]
}
env.update(
    P7_REALM_FILE=realm.as_posix(),
    JTP_DASHBOARD_PORT=18082,
    JayTestPilot_ACCESS_MODE="enterprise",
    JayTestPilot_ENTERPRISE_BOOTSTRAP_SHA256=hashlib.sha256(
        tokens["bootstrap"].encode()
    ).hexdigest(),
    JayTestPilot_OIDC_ISSUER="http://127.0.0.1:18081/realms/jtp-lab",
    JayTestPilot_OIDC_CLIENT_ID="jtp-web",
    JayTestPilot_OIDC_CLIENT_SECRET=secret,
    JayTestPilot_OIDC_REDIRECT_URI=callback,
)
(root / "lab.env").write_text("".join(f"{k}={v}\n" for k, v in env.items()))
