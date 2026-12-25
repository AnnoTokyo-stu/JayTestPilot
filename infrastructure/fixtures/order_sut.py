"""Local synthetic order fixture with a login handshake and per-run counters."""

import base64
import os
import re
import time
from collections import Counter
from typing import Annotated

from api_testing.orders import TOKEN_ENV, app, require_token
from fastapi import Depends, Query, Request
from pydantic import BaseModel

_runs: Counter[str] = Counter()
_RUN_ID = re.compile(r"run_[a-f0-9]{24}")


class LoginResult(BaseModel):
    access_token: str


@app.post("/login", operation_id="login", dependencies=[Depends(require_token)])
def login(delay_ms: Annotated[int, Query(ge=0, le=10_000)] = 0) -> LoginResult:
    # A delay is opt-in for lifecycle tests. The normal login path does not wait.
    if delay_ms:
        time.sleep(delay_ms / 1000)
    return LoginResult(access_token=os.environ[TOKEN_ENV])


@app.middleware("http")
async def count_run_requests(request: Request, call_next):
    run_id = request.headers.get("X-JayTestPilot-Run-Id", "")
    if _RUN_ID.fullmatch(run_id) and (
        request.url.path == "/login" or request.url.path.startswith("/orders")
    ):
        _runs[run_id] += 1
    return await call_next(request)


@app.api_route("/items/{sku}", methods=["GET", "HEAD"], include_in_schema=False)
def sample_item(sku: str, request: Request):
    from fastapi import HTTPException

    auth = request.headers.get("authorization")
    if sku not in {"alpha", "beta"} or (auth and auth != f"Bearer {sku}"):
        raise HTTPException(status_code=400)
    return {"sku": sku}


@app.post("/preview", include_in_schema=False)
async def preview(request: Request):
    from fastapi import HTTPException

    sku = request.headers.get("x-sku")
    if sku not in {"alpha", "beta"} or await request.json() != {"sku": sku}:
        raise HTTPException(status_code=400)
    expected = base64.b64encode(f"{sku}:{sku}".encode()).decode()
    if request.headers.get("authorization") != f"Basic {expected}":
        raise HTTPException(status_code=401)
    return {"sku": sku}


@app.get("/_fixture/counts/{run_id}", include_in_schema=False)
def request_count(run_id: str) -> dict[str, int]:
    return {"requests": _runs.get(run_id, 0)}
