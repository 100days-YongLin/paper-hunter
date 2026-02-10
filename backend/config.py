"""Configuration management for AutoPaper Hunter backend.

Loads settings from environment variables with sensible defaults.
Supports rate limit parameter configuration per Requirement 7.4.
"""

import os
from pathlib import Path
from pydantic import BaseModel


class RateLimitConfig(BaseModel):
    """Rate limiting parameters for external APIs (Requirement 7.4)."""
    dblp_interval_seconds: float = 1.0
    unpaywall_max_concurrent: int = 3
    unpaywall_max_per_second: int = 10
    semantic_scholar_max_concurrent: int = 1
    semantic_scholar_max_per_second: int = 1
    pdf_max_concurrent: int = 5


class Settings(BaseModel):
    """Application settings loaded from environment variables."""

    # --- External API URLs ---
    dblp_api_url: str = "https://dblp.org/search/publ/api"
    crossref_api_url: str = "https://api.crossref.org"
    unpaywall_api_url: str = "https://api.unpaywall.org/v2"
    semantic_scholar_api_url: str = "https://api.semanticscholar.org/graph/v1"
    deepseek_api_url: str = "https://api.deepseek.com"

    # --- API Keys ---
    deepseek_api_key: str = ""

    # --- Unpaywall requires an email ---
    unpaywall_email: str = "autopaper@example.com"

    # --- Rate Limiting ---
    rate_limit: RateLimitConfig = RateLimitConfig()

    # --- File / Directory Paths ---
    data_dir: Path = Path(__file__).resolve().parent / "data"
    papers_dir: Path = Path(__file__).resolve().parent.parent / "papers"

    # Derived JSON file paths
    @property
    def metadata_path(self) -> Path:
        return self.data_dir / "metadata.json"

    @property
    def dedup_path(self) -> Path:
        return self.data_dir / "dedup.json"

    @property
    def failed_downloads_path(self) -> Path:
        return self.data_dir / "failed_downloads.json"

    @property
    def subscriptions_path(self) -> Path:
        return self.data_dir / "subscriptions.json"

    @property
    def tasks_path(self) -> Path:
        return self.data_dir / "tasks.json"

    @property
    def update_log_path(self) -> Path:
        return self.data_dir / "update_log.json"

    @property
    def venue_tiers_path(self) -> Path:
        return self.data_dir / "venue_tiers.json"


def load_settings() -> Settings:
    """Create a Settings instance, reading DEEPSEEK_API_KEY from the environment."""
    return Settings(
        deepseek_api_key=os.environ.get("DEEPSEEK_API_KEY", ""),
    )


# Module-level singleton for convenient import
settings = load_settings()
