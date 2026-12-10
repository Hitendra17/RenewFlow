from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "RenewFlow API"
    app_env: str = "development"
    database_url: str = "sqlite+aiosqlite:///./renewflow.db"
    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "renewflow"
    temporal_api_key: str = ""
    renewal_window_days: int = 30
    notification_provider: str = "mock"
    acs_connection_string: str = ""
    acs_email_sender: str = ""
    acs_sms_from: str = ""
    renewal_portal_url: str = "http://localhost:5173/renewal"
    payment_reconciliation_attempts: int = 5
    payment_reconciliation_interval_seconds: int = 30
    cors_origins: str = "http://localhost:5173"
    otel_enabled: bool = False
    otel_exporter_otlp_endpoint: str = ""
    applicationinsights_connection_string: str = ""
    sentry_dsn: str = ""
    sentry_traces_sample_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    auth_required: bool | None = None
    auth_token_secret: str = Field(
        default="local-development-only-change-before-deploy", min_length=32
    )
    auth_token_ttl_minutes: int = 30

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    def model_post_init(self, __context, /) -> None:
        if self.auth_required is None:
            self.auth_required = self.app_env.lower() not in {"development", "dev", "test"}
        if self.app_env.lower() in {"production", "prod"} and not self.auth_required:
            raise ValueError("Authentication cannot be disabled in production")
        if (
            self.auth_required
            and self.auth_token_secret == "local-development-only-change-before-deploy"
        ):
            raise ValueError("AUTH_TOKEN_SECRET must be set when AUTH_REQUIRED is enabled")

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
