import asyncio
import logging

from app.core.config import settings
from app.core.telemetry import configure_application_insights

configure_application_insights()

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text

from app.api.analytics_routes import router as analytics_router
from app.api.auth_routes import require_roles
from app.api.auth_routes import router as auth_router
from app.api.domain_routes import router as domain_router
from app.api.notification_routes import router as notification_router
from app.api.operations_routes import router as operations_router
from app.api.payment_routes import router as payment_router
from app.api.routes import router
from app.api.workflow_routes import router as workflow_router
from app.core.error_monitoring import capture_exception, configure_error_monitoring
from app.core.logging import configure_logging
from app.core.metrics import metrics_response
from app.core.telemetry import instrument_application
from app.db.session import engine
from app.middleware.correlation import CorrelationIdMiddleware
from app.temporal.client import temporal_client

configure_logging()
configure_error_monitoring()
logger = logging.getLogger("renewflow.api")

app = FastAPI(
    title=settings.app_name, version="0.1.0", description="Insurance policy renewal operations API"
)
app.add_middleware(CorrelationIdMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Correlation-ID"],
    expose_headers=["X-Correlation-ID"],
)
app.include_router(router)
app.include_router(auth_router)
app.include_router(domain_router)
app.include_router(workflow_router)
app.include_router(notification_router)
app.include_router(payment_router)
app.include_router(operations_router)
app.include_router(analytics_router)
instrument_application(app, engine)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    correlation_id = getattr(request.state, "correlation_id", None)
    capture_exception(exc)
    logger.exception(
        "Unhandled request error",
        exc_info=exc,
        extra={"correlation_id": correlation_id},
    )
    return JSONResponse(
        status_code=500,
        content={
            "detail": "Internal server error",
            "correlation_id": correlation_id,
        },
        headers={"X-Correlation-ID": correlation_id} if correlation_id else None,
    )


@app.get("/health/live", tags=["health"])
async def liveness():
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
async def readiness():
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as exc:
        logger.exception("Readiness check failed")
        raise HTTPException(status_code=503, detail="Business database unavailable") from exc
    return {"status": "ready", "database": "ok"}


@app.get("/health/temporal", tags=["health"])
async def temporal_readiness():
    try:
        client = await asyncio.wait_for(temporal_client(), timeout=3)
        await asyncio.wait_for(client.service_client.check_health(), timeout=3)
    except Exception as exc:
        logger.warning("Temporal readiness check failed", exc_info=exc)
        raise HTTPException(status_code=503, detail="Temporal service unavailable") from exc
    return {"status": "ready", "temporal": "ok"}


@app.get("/metrics", include_in_schema=False, dependencies=[Depends(require_roles("ADMIN"))])
async def metrics():
    body, content_type = metrics_response()
    return Response(content=body, media_type=content_type)
