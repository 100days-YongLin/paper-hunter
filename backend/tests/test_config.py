"""Tests for backend.config module."""

import os
from pathlib import Path

from backend.config import RateLimitConfig, Settings, load_settings


class TestRateLimitConfig:
    """Verify default rate-limit values match Requirement 7.4."""

    def test_defaults(self):
        cfg = RateLimitConfig()
        assert cfg.dblp_interval_seconds == 1.0
        assert cfg.unpaywall_max_concurrent == 3
        assert cfg.unpaywall_max_per_second == 10
        assert cfg.semantic_scholar_max_concurrent == 1
        assert cfg.semantic_scholar_max_per_second == 1
        assert cfg.pdf_max_concurrent == 5

    def test_custom_values(self):
        cfg = RateLimitConfig(dblp_interval_seconds=2.0, pdf_max_concurrent=10)
        assert cfg.dblp_interval_seconds == 2.0
        assert cfg.pdf_max_concurrent == 10


class TestSettings:
    """Verify Settings defaults and derived paths."""

    def test_api_urls(self):
        s = Settings()
        assert "dblp.org" in s.dblp_api_url
        assert "crossref.org" in s.crossref_api_url
        assert "unpaywall.org" in s.unpaywall_api_url
        assert "semanticscholar.org" in s.semantic_scholar_api_url
        assert "deepseek.com" in s.deepseek_api_url

    def test_data_dir_is_under_backend(self):
        s = Settings()
        assert s.data_dir.name == "data"
        assert s.data_dir.parent.name == "backend"

    def test_derived_json_paths(self):
        s = Settings()
        assert s.metadata_path == s.data_dir / "metadata.json"
        assert s.dedup_path == s.data_dir / "dedup.json"
        assert s.failed_downloads_path == s.data_dir / "failed_downloads.json"
        assert s.subscriptions_path == s.data_dir / "subscriptions.json"
        assert s.tasks_path == s.data_dir / "tasks.json"
        assert s.update_log_path == s.data_dir / "update_log.json"
        assert s.venue_tiers_path == s.data_dir / "venue_tiers.json"

    def test_default_rate_limit(self):
        s = Settings()
        assert isinstance(s.rate_limit, RateLimitConfig)
        assert s.rate_limit.dblp_interval_seconds == 1.0


class TestLoadSettings:
    """Verify load_settings reads DEEPSEEK_API_KEY from environment."""

    def test_reads_env_key(self, monkeypatch):
        monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key-123")
        s = load_settings()
        assert s.deepseek_api_key == "test-key-123"

    def test_missing_env_key_defaults_empty(self, monkeypatch):
        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
        s = load_settings()
        assert s.deepseek_api_key == ""
