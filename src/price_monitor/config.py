"""Application configuration loaded from environment variables and CLI overrides."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings for the scraping and monitoring pipeline."""

    model_config = SettingsConfigDict(
        env_prefix="PRICE_MONITOR_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    db_path: Path = Field(default=Path("data/price_monitor.db"))
    output_dir: Path = Field(default=Path("output"))
    concurrency: int = Field(default=5, ge=1, le=20)
    requests_per_second: float = Field(default=5.0, gt=0.1, le=50.0)
    timeout_seconds: float = Field(default=20.0, gt=1.0, le=120.0)
    max_retries: int = Field(default=3, ge=1, le=10)
    user_agent: str = Field(
        default="PriceMonitorScraper/0.1 (+https://github.com/LeviSimioni/price-monitor-scraper)"
    )
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    webhook_url: str | None = None
    webhook_format: Literal["slack", "discord"] = "slack"
