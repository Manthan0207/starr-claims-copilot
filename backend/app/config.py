"""Settings read from environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: SecretStr
    supabase_url: str = ""
    supabase_secret_key: SecretStr = SecretStr("")
    storage_bucket: str = "claims"
    # Used when Supabase storage is not configured, for example on-prem.
    local_storage_dir: Path = ROOT / ".data" / "files"
    storage_backend: str = "supabase"

    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-3.5-flash-lite"

    core_url: str = "https://d1zpa9eaxy19y4.cloudfront.net"
    core_username: str = "sandbox"
    core_password: SecretStr = SecretStr("")

    app_secret: SecretStr = Field(min_length=32)
    # Sent by the hosting scheduler with the daily job.
    cron_secret: SecretStr = SecretStr("")
    enable_eval_hook: bool = False
    # Protects the free hosting limits, because the hook has no login.
    eval_hook_daily_limit: int = 200
    # "thread" runs jobs in this process. "http" calls the worker URL, for serverless hosting.
    worker_mode: str = "thread"
    worker_threads: int = 2
    public_url: str = ""
    # Set by Vercel to "1".
    vercel: str = ""
    # Set by Vercel to the production domain, without a scheme.
    vercel_project_production_url: str = ""

    @field_validator("supabase_url")
    @classmethod
    def keep_project_address(cls, value: str) -> str:
        """Supabase also shows this address with an API path at the end."""
        return value.strip().rstrip("/").removesuffix("/rest/v1")

    @model_validator(mode="after")
    def check_worker_address(self) -> "Settings":
        """Fail at the start instead of leaving claims waiting for a worker."""
        if self.vercel:
            self.worker_mode = "http"
        if self.worker_mode == "http" and not self.base_url:
            raise ValueError("Turn on Vercel's system environment variables or set PUBLIC_URL")
        return self

    @property
    def base_url(self) -> str:
        """The public address of this app, or an empty string when unknown."""
        if self.public_url:
            return self.public_url.rstrip("/")
        host = self.vercel_project_production_url
        return f"https://{host}" if host else ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
