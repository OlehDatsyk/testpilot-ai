"""Application settings, loaded from environment variables (and an optional .env file).

Nothing here is a secret by default: every key, password and token comes from the environment.
"""

from __future__ import annotations

import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Refused when APP_ENV=production (see _checks).
DEV_JWT_SECRET = "dev-only-insecure-secret-change-me-0123456789"  # noqa: S105

AIProviderName = Literal["auto", "none", "openai", "anthropic", "gemini"]
BROWSERS = ("chromium", "firefox", "webkit")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "TestPilot AI"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    run_migrations_on_start: bool = False

    # Database
    database_url: str = "postgresql+psycopg://testpilot:testpilot@127.0.0.1:5465/testpilot"
    db_pool_size: int = 5
    db_max_overflow: int = 5

    # Auth
    jwt_secret_key: str = DEV_JWT_SECRET
    # Key for encrypting secret environment variables at rest. Defaults to a key derived from JWT_SECRET_KEY.
    secrets_encryption_key: str | None = None
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    registration_enabled: bool = True
    cookie_secure: bool | None = None

    # URLs / CORS
    frontend_url: str = "http://localhost:5173"
    backend_url: str = "http://localhost:8000"
    cors_origins: str = ""
    frontend_dist: str | None = None
    render_external_url: str | None = None

    # Private storage for screenshots: "database" (PostgreSQL bytea; durable on free hosting) or "local".
    storage_backend: Literal["local", "database"] = "database"
    storage_dir: str = "./data/storage"
    work_dir: str = Field(default_factory=lambda: str(Path(tempfile.gettempdir()) / "testpilot"))
    max_screenshot_kb: int = Field(default=1500, ge=50, le=10_000)

    # ---- Browser execution (see SECURITY.md) ----
    # Browsers this server offers. Only list browsers installed with `playwright install <name>`.
    supported_browsers: str = "chromium"
    # Hosts the server operator authorises for every workspace without verification (comma-separated).
    # Example for local development: "localhost,127.0.0.1". Leave empty in public deployments.
    target_allowlist: str = ""
    # Allow loopback/private addresses as targets (development only; refused when APP_ENV=production unless
    # the host is also in TARGET_ALLOWLIST). Cloud metadata addresses are always blocked.
    allow_private_targets: bool = False
    run_timeout_seconds: int = Field(default=300, ge=10, le=3600)  # wall clock for a whole run
    test_timeout_seconds: int = Field(default=60, ge=5, le=600)  # per test case
    step_timeout_ms: int = Field(default=10_000, ge=500, le=60_000)  # default per step
    max_cases_per_run: int = Field(default=100, ge=1, le=1000)
    max_steps_per_case: int = Field(default=50, ge=1, le=200)
    max_requests_per_test: int = Field(default=400, ge=10, le=5000)
    runner_memory_mb: int = Field(default=1536, ge=128)  # RSS of the whole sandbox tree (runner + browser)
    runs_per_hour_per_workspace: int = 30
    max_active_runs_per_workspace: int = 2

    # Background worker (job queue lives in PostgreSQL; no Redis needed).
    embedded_worker: bool = True
    worker_poll_seconds: float = 1.0
    worker_concurrency: int = Field(default=1, ge=1, le=8)
    job_max_attempts: int = 2
    job_stale_minutes: int = 10

    # AI. "auto" uses the first provider with a key; "none" disables AI.
    ai_provider: AIProviderName = "auto"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4.1-mini"
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-opus-5-5"
    # Server-side refusal fallback: if the model declines, the API retries on a fallback model in the same call.
    anthropic_refusal_fallback: bool = True
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    ai_timeout_seconds: float = 90.0
    ai_max_retries: int = 2
    ai_max_output_tokens: int = 6000
    ai_max_input_chars: int = 12_000
    ai_requests_per_day_per_workspace: int = 50

    # Usage limits (per workspace)
    max_projects_per_workspace: int = 50
    max_cases_per_project: int = 2000
    max_members_per_workspace: int = 20

    rate_limit_enabled: bool = True

    @field_validator("database_url")
    @classmethod
    def _normalise_db_url(cls, value: str) -> str:
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix) :]
        return value

    @model_validator(mode="after")
    def _render_defaults(self) -> Settings:
        if self.render_external_url:
            url = self.render_external_url.rstrip("/")
            if "frontend_url" not in self.model_fields_set:
                self.frontend_url = url
            if "backend_url" not in self.model_fields_set:
                self.backend_url = url
        return self

    @model_validator(mode="after")
    def _checks(self) -> Settings:
        if self.app_env == "production":
            if self.jwt_secret_key == DEV_JWT_SECRET or len(self.jwt_secret_key) < 32:
                raise ValueError("JWT_SECRET_KEY must be set to a random value of at least 32 characters")
        unknown = [b for b in self.browsers if b not in BROWSERS]
        if unknown or not self.browsers:
            raise ValueError(f"SUPPORTED_BROWSERS must list some of {', '.join(BROWSERS)}")
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def browsers(self) -> list[str]:
        return [b.strip().lower() for b in self.supported_browsers.split(",") if b.strip()]

    @property
    def allowlisted_hosts(self) -> set[str]:
        return {h.strip().lower().rstrip(".") for h in self.target_allowlist.split(",") if h.strip()}

    @property
    def secure_cookies(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.is_production or self.backend_url.startswith("https://")

    @property
    def allowed_origins(self) -> list[str]:
        origins = {self.frontend_url.rstrip("/")}
        origins.update(o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip())
        return sorted(o for o in origins if o)


@lru_cache
def get_settings() -> Settings:
    return Settings()
