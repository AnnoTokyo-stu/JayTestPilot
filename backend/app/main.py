"""FastAPI 应用：中间件、错误处理、健康检查与 v1 路由。"""

import logging
import re
import uuid

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.access import authorized_request
from app.api.access import router as access_router
from app.api.assets import router as assets_router
from app.api.ci_builds import ingress as ci_ingress
from app.api.ci_builds import router as ci_router
from app.api.ci_builds import sources as ci_sources
from app.api.collaboration import router as collaboration_router
from app.api.compatibility import router as compatibility_router
from app.api.defects import router as defects_router
from app.api.enterprise import router as enterprise_router
from app.api.evaluation import router as evaluation_router
from app.api.executions import router as executions_router
from app.api.flows import router as flows_router
from app.api.knowledge import router as knowledge_router
from app.api.model_config import router as model_config_router
from app.api.model_costs import router as model_costs_router
from app.api.model_execution import router as model_execution_router
from app.api.performance import router as performance_router
from app.api.pilots import router as pilots_router
from app.api.pilots import worker_router as pilot_worker_router
from app.api.plans import router as plans_router
from app.api.quality_trends import router as quality_trends_router
from app.api.skills import router as skills_router
from app.api.traceability import router as traceability_router
from app.api.v1 import router as v1_router
from app.api.web import router as web_router
from app.core.config import get_settings
from app.core.errors import DomainError, error_body
from app.core.logging import configure_logging, request_id_var
from app.db import get_engine
from app.model_config import load_secrets
from app.security.access import grants

logger = logging.getLogger("JayTestPilot.api")


def create_app() -> FastAPI:
    settings = get_settings()
    if settings.access_mode == "token":
        grants(settings.access_grants.get_secret_value())
    load_secrets(settings.model_secrets.get_secret_value())
    ci_sources(settings.ci_sources.get_secret_value())
    configure_logging(settings.log_level)
    app = FastAPI(title="JayTestPilot backend", version="0.1.0")

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        incoming_id = request.headers.get("X-Request-Id", "")
        request_id = incoming_id if re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", incoming_id) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-Id"] = request_id
        if settings.access_mode != "local" and request.url.path.startswith("/api/v1/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: DomainError):
        logger.warning(
            "domain_error", extra={"code": exc.code, "path": request.url.path, "details": exc.details}
        )
        return JSONResponse(
            status_code=exc.status,
            content=error_body(exc.code, exc.message, request_id_var.get(), exc.details),
            headers={"WWW-Authenticate": "Bearer"} if exc.status == 401 else None,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=400,
            content=error_body(
                "VALIDATION_ERROR",
                "request body or parameters failed validation",
                request_id_var.get(),
                {"errors": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]},
            ),
        )

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz() -> JSONResponse:
        checks: dict[str, str] = {}
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
            checks["postgres"] = "ok"
        except Exception as exc:  # noqa: BLE001 - 健康检查要把原因显示出来
            checks["postgres"] = f"error: {type(exc).__name__}"
        try:
            import redis

            redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2).ping()
            checks["redis"] = "ok"
        except Exception as exc:  # noqa: BLE001
            checks["redis"] = f"error: {type(exc).__name__}"
        ready = all(v == "ok" for v in checks.values())
        return JSONResponse(
            status_code=200 if ready else 503, content={"ready": ready, "checks": checks}
        )

    protected = APIRouter(prefix="/api/v1", dependencies=[Depends(authorized_request)])
    for router in (
        v1_router, assets_router, flows_router, executions_router, web_router, plans_router,
        traceability_router, evaluation_router, model_costs_router, quality_trends_router,
        knowledge_router, skills_router, model_config_router, ci_router, defects_router,
        performance_router, collaboration_router, compatibility_router, model_execution_router, pilots_router,
    ):
        protected.include_router(router)
    app.include_router(protected)
    app.include_router(access_router, prefix="/api/v1")
    app.include_router(ci_ingress, prefix="/api/v1")
    app.include_router(enterprise_router, prefix="/api/v1")
    app.include_router(pilot_worker_router, prefix="/api/v1")
    return app


app = create_app()
