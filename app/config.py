"""Runtime settings, read from environment variables (12-factor)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PORTFOLIO_", extra="ignore")

    database_url: str | None = None          # None: in-memory store (tests, local demo)
    model_provider: str = "offline"          # "offline" or "bedrock"
    bedrock_model_id: str = "anthropic.claude-3-5-haiku-20241022-v1:0"
    aws_region: str = "us-east-1"
    s3_bucket: str | None = None             # None: S3 ingestion is disabled (503)
    min_use_cases: int = 20                  # Requirement: a portfolio holds 20 to 100 use cases
    max_use_cases: int = 100


@lru_cache
def get_settings() -> Settings:
    return Settings()
