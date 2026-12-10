import logging
from time import perf_counter
from uuid import uuid4

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.logging import correlation_id_var
from app.core.metrics import HTTP_REQUEST_DURATION, HTTP_REQUESTS

logger = logging.getLogger("renewflow.http")


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        incoming = request.headers.get("X-Correlation-ID", "").strip()
        correlation_id = incoming[:128] if incoming else str(uuid4())
        request.state.correlation_id = correlation_id
        token = correlation_id_var.set(correlation_id)
        started = perf_counter()
        try:
            response = await call_next(request)
            response.headers["X-Correlation-ID"] = correlation_id
            route = getattr(request.scope.get("route"), "path", "unmatched")
            duration = perf_counter() - started
            HTTP_REQUESTS.labels(request.method, route, str(response.status_code)).inc()
            HTTP_REQUEST_DURATION.labels(request.method, route).observe(duration)
            logger.info(
                "http_request_completed",
                extra={
                    "http_method": request.method,
                    "http_route": route,
                    "http_status_code": response.status_code,
                    "duration_seconds": round(duration, 6),
                },
            )
            return response
        finally:
            correlation_id_var.reset(token)
