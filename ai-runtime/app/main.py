from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.middleware.base import BaseHTTPMiddleware

from .config import ENGINE_NAME, SERVICE_NAME, Settings, get_engine_version
from .registry import RunAlreadyActiveError, RunRegistry
from .runner import make_active_run, sse_encode, stream_run
from .schemas import RunRequest

logger = logging.getLogger("ai_runtime")


def _valid_bearer(authorization: str | None, expected: str) -> bool:
    if not authorization:
        return False
    scheme, separator, supplied = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not supplied:
        return False
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the internal runtime app. Every route except GET /healthz needs the service bearer."""
    cfg = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> Any:
        yield

    app = FastAPI(
        title=SERVICE_NAME,
        version=get_engine_version(),
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.registry = RunRegistry()

    class ServiceAuthMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next: Any) -> Any:
            if request.method == "GET" and request.url.path == "/healthz":
                return await call_next(request)
            if not _valid_bearer(request.headers.get("authorization"), cfg.service_token):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "invalid or missing bearer token"},
                    headers={"WWW-Authenticate": "Bearer"},
                )
            return await call_next(request)

    app.add_middleware(ServiceAuthMiddleware)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {
            "status": "ok",
            "engine": ENGINE_NAME,
            "engineVersion": get_engine_version(),
            "service": SERVICE_NAME,
        }

    @app.post("/v1/runs")
    async def create_run(req: RunRequest, request: Request) -> StreamingResponse:
        registry: RunRegistry = request.app.state.registry
        active = make_active_run(req, cfg)
        try:
            await registry.register(active)
        except RunAlreadyActiveError:
            raise HTTPException(
                status_code=409,
                detail=f"run {req.runId} is already active",
            ) from None

        async def event_source() -> Any:
            async for event in stream_run(req, active, cfg, registry):
                yield sse_encode(event)

        return StreamingResponse(
            event_source(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/v1/runs/{run_id}/cancel")
    async def cancel_run(run_id: int, request: Request) -> dict[str, bool]:
        await request.app.state.registry.request_cancel(run_id)
        # Unknown or already-finished runs are an idempotent success.
        return {"ok": True}

    return app


app = create_app()
