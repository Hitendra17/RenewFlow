import asyncio

from fastapi.testclient import TestClient

from app.main import app


def test_liveness_and_correlation_header():
    with TestClient(app) as client:
        response = client.get("/health/live", headers={"X-Correlation-ID": "ci-check-123"})
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["X-Correlation-ID"] == "ci-check-123"


def test_readiness_with_local_sqlite():
    with TestClient(app) as client:
        response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "ok"}


def test_readiness_reports_database_outage(monkeypatch):
    from app import main

    class BrokenConnect:
        async def __aenter__(self):
            raise ConnectionError("test database outage")

        async def __aexit__(self, *args):
            return None

    class BrokenEngine:
        def connect(self):
            return BrokenConnect()

    monkeypatch.setattr(main, "engine", BrokenEngine())
    with TestClient(app) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["detail"] == "Business database unavailable"


def test_temporal_readiness_and_dependency_failure(monkeypatch):
    from app import main

    class FakeServiceClient:
        async def check_health(self):
            return {"status": "SERVING"}

    class FakeClient:
        service_client = FakeServiceClient()

    async def connected_client():
        return FakeClient()

    monkeypatch.setattr(main, "temporal_client", connected_client)
    with TestClient(app) as client:
        assert client.get("/health/temporal").json() == {"status": "ready", "temporal": "ok"}

        async def unavailable_client():
            raise ConnectionError("Temporal unavailable")

        monkeypatch.setattr(main, "temporal_client", unavailable_client)
        failed = client.get("/health/temporal")
    assert failed.status_code == 503
    assert failed.json()["detail"] == "Temporal service unavailable"


def test_metrics_and_error_responses_keep_correlation_id():
    from fastapi import Request

    @app.get("/_phase7-test-error")
    async def raise_test_error(request: Request):
        raise RuntimeError("sensitive exception detail")

    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            failure = client.get("/_phase7-test-error")
            metrics = client.get("/metrics")
    finally:
        app.router.routes = [
            route
            for route in app.router.routes
            if getattr(route, "path", None) != "/_phase7-test-error"
        ]
    assert failure.status_code == 500
    assert failure.json()["detail"] == "Internal server error"
    assert failure.json()["correlation_id"] == failure.headers["X-Correlation-ID"]
    assert "sensitive exception detail" not in failure.text
    assert metrics.status_code == 200
    assert "renewflow_http_requests_total" in metrics.text


def test_opentelemetry_instrumentation_can_be_enabled(monkeypatch):
    from fastapi import FastAPI
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    from app.core.config import settings
    from app.core.telemetry import instrument_application
    from app.db.session import engine

    telemetry_app = FastAPI()
    monkeypatch.setattr(settings, "otel_enabled", True)
    instrument_application(telemetry_app, engine)
    stack = telemetry_app.build_middleware_stack()
    assert any(
        type(getattr(layer, "app", None)).__name__ == "OpenTelemetryMiddleware"
        for layer in [stack, getattr(stack, "app", None)]
    )
    FastAPIInstrumentor.uninstrument_app(telemetry_app)


def test_error_monitoring_is_opt_in_and_disables_pii(monkeypatch):
    import sentry_sdk

    from app.core.config import settings
    from app.core.error_monitoring import configure_error_monitoring

    options = {}
    monkeypatch.setattr(settings, "sentry_dsn", "")
    assert configure_error_monitoring() is False
    monkeypatch.setattr(settings, "sentry_dsn", "https://public@example.invalid/1")
    monkeypatch.setattr(settings, "app_env", "test")
    monkeypatch.setattr(settings, "sentry_traces_sample_rate", 0.2)
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: options.update(kwargs))
    assert configure_error_monitoring() is True
    assert options["dsn"] == "https://public@example.invalid/1"
    assert options["send_default_pii"] is False
    assert options["traces_sample_rate"] == 0.2


def test_temporal_client_uses_tls_and_api_key_when_configured(monkeypatch):
    from app.core.config import settings
    from app.temporal import client as temporal

    captured = {}

    async def connect(address, **kwargs):
        captured.update(address=address, **kwargs)
        return object()

    monkeypatch.setattr(temporal.Client, "connect", connect)
    monkeypatch.setattr(settings, "temporal_address", "renewflow.test.tmprl.cloud:7233")
    monkeypatch.setattr(settings, "temporal_namespace", "renewflow.test-account")
    monkeypatch.setattr(settings, "temporal_api_key", "test-temporal-key")
    assert asyncio.run(temporal.temporal_client()) is not None
    assert captured == {
        "address": "renewflow.test.tmprl.cloud:7233",
        "namespace": "renewflow.test-account",
        "api_key": "test-temporal-key",
        "tls": True,
    }
