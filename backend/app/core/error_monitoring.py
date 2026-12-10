import logging

from app.core.config import settings

logger = logging.getLogger(__name__)


def configure_error_monitoring() -> bool:
    if not settings.sentry_dsn.strip():
        logger.info("External error monitoring disabled")
        return False

    import sentry_sdk

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.app_env,
        send_default_pii=False,
        traces_sample_rate=settings.sentry_traces_sample_rate,
    )
    logger.info("External error monitoring enabled")
    return True


def capture_exception(exception: Exception) -> None:
    if settings.sentry_dsn.strip():
        import sentry_sdk

        sentry_sdk.capture_exception(exception)
