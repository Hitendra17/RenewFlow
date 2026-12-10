import logging

from app.core.config import settings

logger = logging.getLogger(__name__)


def configure_application_insights() -> bool:
    connection_string = settings.applicationinsights_connection_string.strip()
    if not connection_string:
        return False
    from azure.monitor.opentelemetry import configure_azure_monitor

    configure_azure_monitor(connection_string=connection_string, disable_offline_storage=True)
    logger.info("Azure Monitor OpenTelemetry enabled")
    return True


def instrument_application(app, engine) -> None:
    if settings.applicationinsights_connection_string.strip():
        logger.info("Using Azure Monitor OpenTelemetry provider")
        return
    if not settings.otel_enabled:
        logger.info("OpenTelemetry instrumentation disabled")
        return

    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
    from opentelemetry.sdk.resources import SERVICE_NAME, Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({SERVICE_NAME: settings.app_name}))
    endpoint = settings.otel_exporter_otlp_endpoint.strip()
    if endpoint:
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=provider,
        excluded_urls="health/live,health/ready,metrics",
    )
    SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine, tracer_provider=provider)
    logger.info("OpenTelemetry FastAPI and SQLAlchemy instrumentation enabled")
