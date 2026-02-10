"""Tests for backend.storage — JSON file-based storage layer.

Validates all Store classes: load/save/add/remove operations,
auto-creation of missing files, and DOI uniqueness enforcement.

Requirements: 2.2 (dedup), 6.5 (failed downloads), 9.4 (DOI uniqueness), 15.1 (subscriptions)
"""

import json
from pathlib import Path

import pytest

from backend.storage import (
    DedupStore,
    FailedDownloadStore,
    MetadataStore,
    SubscriptionStore,
    TaskStore,
    UpdateLogStore,
    VenueTierStore,
)


# ---------------------------------------------------------------------------
# MetadataStore
# ---------------------------------------------------------------------------


class TestMetadataStore:
    """MetadataStore: load/save/add/remove with DOI uniqueness."""

    def test_load_creates_file_when_missing(self, tmp_path: Path):
        store = MetadataStore(tmp_path / "metadata.json")
        result = store.load()
        assert result == []
        assert (tmp_path / "metadata.json").exists()

    def test_save_and_load_roundtrip(self, tmp_path: Path):
        store = MetadataStore(tmp_path / "metadata.json")
        data = [{"doi": "10.1145/111", "title": "Paper A"}]
        store.save(data)
        loaded = store.load()
        assert loaded == data

    def test_add_new_record(self, tmp_path: Path):
        store = MetadataStore(tmp_path / "metadata.json")
        added = store.add({"doi": "10.1145/111", "title": "Paper A"})
        assert added is True
        assert len(store.load()) == 1

    def test_add_duplicate_doi_rejected(self, tmp_path: Path):
        store = MetadataStore(tmp_path / "metadata.json")
        store.add({"doi": "10.1145/111", "title": "Paper A"})
        added = store.add({"doi": "10.1145/111", "title": "Paper A v2"})
        assert added is False
        assert len(store.load()) == 1

    def test_add_nested_metadata_doi(self, tmp_path: Path):
        """DOI can be nested under 'metadata' key (ScoredPaper format)."""
        store = MetadataStore(tmp_path / "metadata.json")
        item = {"metadata": {"doi": "10.1145/222"}, "qscore": {}}
        added = store.add(item)
        assert added is True
        # Duplicate via nested DOI
        added2 = store.add({"metadata": {"doi": "10.1145/222"}, "qscore": {}})
        assert added2 is False

    def test_add_missing_doi_raises(self, tmp_path: Path):
        store = MetadataStore(tmp_path / "metadata.json")
        with pytest.raises(ValueError, match="doi"):
            store.add({"title": "No DOI"})

    def test_remove_existing(self, tmp_path: Path):
        store = MetadataStore(tmp_path / "metadata.json")
        store.add({"doi": "10.1145/111", "title": "Paper A"})
        store.add({"doi": "10.1145/222", "title": "Paper B"})
        removed = store.remove("10.1145/111")
        assert removed is True
        assert len(store.load()) == 1
        assert store.load()[0]["doi"] == "10.1145/222"

    def test_remove_nonexistent(self, tmp_path: Path):
        store = MetadataStore(tmp_path / "metadata.json")
        removed = store.remove("10.1145/999")
        assert removed is False

    def test_get_by_doi(self, tmp_path: Path):
        store = MetadataStore(tmp_path / "metadata.json")
        store.add({"doi": "10.1145/111", "title": "Paper A"})
        result = store.get_by_doi("10.1145/111")
        assert result is not None
        assert result["title"] == "Paper A"

    def test_get_by_doi_not_found(self, tmp_path: Path):
        store = MetadataStore(tmp_path / "metadata.json")
        result = store.get_by_doi("10.1145/999")
        assert result is None

    def test_creates_parent_directories(self, tmp_path: Path):
        store = MetadataStore(tmp_path / "sub" / "dir" / "metadata.json")
        store.load()
        assert (tmp_path / "sub" / "dir" / "metadata.json").exists()


# ---------------------------------------------------------------------------
# DedupStore
# ---------------------------------------------------------------------------


class TestDedupStore:
    """DedupStore: DOI deduplication tracking."""

    def test_load_creates_default_when_missing(self, tmp_path: Path):
        store = DedupStore(tmp_path / "dedup.json")
        data = store.load()
        assert data["downloaded_dois"] == []
        assert data["last_updated"] is None
        assert (tmp_path / "dedup.json").exists()

    def test_add_new_doi(self, tmp_path: Path):
        store = DedupStore(tmp_path / "dedup.json")
        added = store.add("10.1145/111")
        assert added is True
        assert store.contains("10.1145/111")

    def test_add_duplicate_doi(self, tmp_path: Path):
        store = DedupStore(tmp_path / "dedup.json")
        store.add("10.1145/111")
        added = store.add("10.1145/111")
        assert added is False
        assert store.get_all_dois().count("10.1145/111") == 1

    def test_remove_existing_doi(self, tmp_path: Path):
        store = DedupStore(tmp_path / "dedup.json")
        store.add("10.1145/111")
        removed = store.remove("10.1145/111")
        assert removed is True
        assert not store.contains("10.1145/111")

    def test_remove_nonexistent_doi(self, tmp_path: Path):
        store = DedupStore(tmp_path / "dedup.json")
        removed = store.remove("10.1145/999")
        assert removed is False

    def test_contains(self, tmp_path: Path):
        store = DedupStore(tmp_path / "dedup.json")
        assert not store.contains("10.1145/111")
        store.add("10.1145/111")
        assert store.contains("10.1145/111")

    def test_get_all_dois(self, tmp_path: Path):
        store = DedupStore(tmp_path / "dedup.json")
        store.add("10.1145/111")
        store.add("10.1145/222")
        dois = store.get_all_dois()
        assert set(dois) == {"10.1145/111", "10.1145/222"}

    def test_add_updates_last_updated(self, tmp_path: Path):
        store = DedupStore(tmp_path / "dedup.json")
        store.add("10.1145/111")
        data = store.load()
        assert data["last_updated"] is not None

    def test_save_and_load_roundtrip(self, tmp_path: Path):
        store = DedupStore(tmp_path / "dedup.json")
        data = {"downloaded_dois": ["10.1145/111"], "last_updated": "2024-01-01T00:00:00+00:00"}
        store.save(data)
        loaded = store.load()
        assert loaded == data


# ---------------------------------------------------------------------------
# FailedDownloadStore
# ---------------------------------------------------------------------------


class TestFailedDownloadStore:
    """FailedDownloadStore: tracking failed downloads (Req 6.5)."""

    def test_load_creates_file_when_missing(self, tmp_path: Path):
        store = FailedDownloadStore(tmp_path / "failed.json")
        result = store.load()
        assert result == []
        assert (tmp_path / "failed.json").exists()

    def test_add_record(self, tmp_path: Path):
        store = FailedDownloadStore(tmp_path / "failed.json")
        store.add({
            "doi": "10.1145/111",
            "reason": "HTTP 403",
            "url": "https://example.com/paper.pdf",
        })
        records = store.load()
        assert len(records) == 1
        assert records[0]["doi"] == "10.1145/111"
        assert "timestamp" in records[0]  # auto-generated

    def test_add_with_explicit_timestamp(self, tmp_path: Path):
        store = FailedDownloadStore(tmp_path / "failed.json")
        store.add({
            "doi": "10.1145/111",
            "reason": "timeout",
            "timestamp": "2024-01-15T10:00:00Z",
            "url": "https://example.com/paper.pdf",
        })
        records = store.load()
        assert records[0]["timestamp"] == "2024-01-15T10:00:00Z"

    def test_remove_by_doi(self, tmp_path: Path):
        store = FailedDownloadStore(tmp_path / "failed.json")
        store.add({"doi": "10.1145/111", "reason": "error1"})
        store.add({"doi": "10.1145/111", "reason": "error2"})
        store.add({"doi": "10.1145/222", "reason": "error3"})
        removed = store.remove("10.1145/111")
        assert removed is True
        records = store.load()
        assert len(records) == 1
        assert records[0]["doi"] == "10.1145/222"

    def test_remove_nonexistent(self, tmp_path: Path):
        store = FailedDownloadStore(tmp_path / "failed.json")
        removed = store.remove("10.1145/999")
        assert removed is False

    def test_get_by_doi(self, tmp_path: Path):
        store = FailedDownloadStore(tmp_path / "failed.json")
        store.add({"doi": "10.1145/111", "reason": "error1"})
        store.add({"doi": "10.1145/111", "reason": "error2"})
        store.add({"doi": "10.1145/222", "reason": "error3"})
        results = store.get_by_doi("10.1145/111")
        assert len(results) == 2


# ---------------------------------------------------------------------------
# SubscriptionStore
# ---------------------------------------------------------------------------


class TestSubscriptionStore:
    """SubscriptionStore: subscription CRUD (Req 15.1)."""

    def test_load_creates_file_when_missing(self, tmp_path: Path):
        store = SubscriptionStore(tmp_path / "subs.json")
        result = store.load()
        assert result == []

    def test_add_subscription(self, tmp_path: Path):
        store = SubscriptionStore(tmp_path / "subs.json")
        added = store.add({"id": "sub-001", "venue_key": "conf/chi/chi2024"})
        assert added is True
        assert len(store.load()) == 1

    def test_add_duplicate_id_rejected(self, tmp_path: Path):
        store = SubscriptionStore(tmp_path / "subs.json")
        store.add({"id": "sub-001", "venue_key": "conf/chi/chi2024"})
        added = store.add({"id": "sub-001", "venue_key": "conf/uist/uist2024"})
        assert added is False
        assert len(store.load()) == 1

    def test_add_missing_id_raises(self, tmp_path: Path):
        store = SubscriptionStore(tmp_path / "subs.json")
        with pytest.raises(ValueError, match="id"):
            store.add({"venue_key": "conf/chi/chi2024"})

    def test_remove_subscription(self, tmp_path: Path):
        store = SubscriptionStore(tmp_path / "subs.json")
        store.add({"id": "sub-001", "venue_key": "conf/chi/chi2024"})
        removed = store.remove("sub-001")
        assert removed is True
        assert len(store.load()) == 0

    def test_remove_nonexistent(self, tmp_path: Path):
        store = SubscriptionStore(tmp_path / "subs.json")
        removed = store.remove("sub-999")
        assert removed is False

    def test_get_by_id(self, tmp_path: Path):
        store = SubscriptionStore(tmp_path / "subs.json")
        store.add({"id": "sub-001", "venue_key": "conf/chi/chi2024"})
        result = store.get_by_id("sub-001")
        assert result is not None
        assert result["venue_key"] == "conf/chi/chi2024"

    def test_get_by_id_not_found(self, tmp_path: Path):
        store = SubscriptionStore(tmp_path / "subs.json")
        result = store.get_by_id("sub-999")
        assert result is None


# ---------------------------------------------------------------------------
# TaskStore
# ---------------------------------------------------------------------------


class TestTaskStore:
    """TaskStore: task CRUD and status updates."""

    def test_load_creates_file_when_missing(self, tmp_path: Path):
        store = TaskStore(tmp_path / "tasks.json")
        result = store.load()
        assert result == []

    def test_add_task(self, tmp_path: Path):
        store = TaskStore(tmp_path / "tasks.json")
        added = store.add({"id": "task-001", "status": "pending"})
        assert added is True
        assert len(store.load()) == 1

    def test_add_duplicate_id_rejected(self, tmp_path: Path):
        store = TaskStore(tmp_path / "tasks.json")
        store.add({"id": "task-001", "status": "pending"})
        added = store.add({"id": "task-001", "status": "running"})
        assert added is False
        assert len(store.load()) == 1

    def test_add_missing_id_raises(self, tmp_path: Path):
        store = TaskStore(tmp_path / "tasks.json")
        with pytest.raises(ValueError, match="id"):
            store.add({"status": "pending"})

    def test_remove_task(self, tmp_path: Path):
        store = TaskStore(tmp_path / "tasks.json")
        store.add({"id": "task-001", "status": "pending"})
        removed = store.remove("task-001")
        assert removed is True
        assert len(store.load()) == 0

    def test_remove_nonexistent(self, tmp_path: Path):
        store = TaskStore(tmp_path / "tasks.json")
        removed = store.remove("task-999")
        assert removed is False

    def test_get_by_id(self, tmp_path: Path):
        store = TaskStore(tmp_path / "tasks.json")
        store.add({"id": "task-001", "status": "pending"})
        result = store.get_by_id("task-001")
        assert result is not None
        assert result["status"] == "pending"

    def test_update_status(self, tmp_path: Path):
        store = TaskStore(tmp_path / "tasks.json")
        store.add({"id": "task-001", "status": "pending"})
        updated = store.update_status("task-001", "running")
        assert updated is True
        task = store.get_by_id("task-001")
        assert task["status"] == "running"

    def test_update_status_nonexistent(self, tmp_path: Path):
        store = TaskStore(tmp_path / "tasks.json")
        updated = store.update_status("task-999", "running")
        assert updated is False


# ---------------------------------------------------------------------------
# UpdateLogStore
# ---------------------------------------------------------------------------


class TestUpdateLogStore:
    """UpdateLogStore: update log entries (Req 8.4)."""

    def test_load_creates_file_when_missing(self, tmp_path: Path):
        store = UpdateLogStore(tmp_path / "log.json")
        result = store.load()
        assert result == []

    def test_add_entry(self, tmp_path: Path):
        store = UpdateLogStore(tmp_path / "log.json")
        store.add({"new_count": 5, "result": "success"})
        records = store.load()
        assert len(records) == 1
        assert records[0]["new_count"] == 5
        assert "timestamp" in records[0]

    def test_add_with_explicit_timestamp(self, tmp_path: Path):
        store = UpdateLogStore(tmp_path / "log.json")
        store.add({
            "timestamp": "2024-01-15T10:00:00Z",
            "new_count": 3,
            "result": "partial",
        })
        records = store.load()
        assert records[0]["timestamp"] == "2024-01-15T10:00:00Z"

    def test_remove_by_timestamp(self, tmp_path: Path):
        store = UpdateLogStore(tmp_path / "log.json")
        store.add({"timestamp": "2024-01-15T10:00:00Z", "new_count": 3, "result": "ok"})
        store.add({"timestamp": "2024-01-16T10:00:00Z", "new_count": 5, "result": "ok"})
        removed = store.remove("2024-01-15T10:00:00Z")
        assert removed is True
        assert len(store.load()) == 1

    def test_remove_nonexistent(self, tmp_path: Path):
        store = UpdateLogStore(tmp_path / "log.json")
        removed = store.remove("2099-01-01T00:00:00Z")
        assert removed is False

    def test_multiple_entries(self, tmp_path: Path):
        store = UpdateLogStore(tmp_path / "log.json")
        store.add({"new_count": 1, "result": "ok"})
        store.add({"new_count": 2, "result": "ok"})
        store.add({"new_count": 3, "result": "ok"})
        assert len(store.load()) == 3


# ---------------------------------------------------------------------------
# VenueTierStore
# ---------------------------------------------------------------------------


class TestVenueTierStore:
    """VenueTierStore: venue tier lookup from venue_tiers.json."""

    @pytest.fixture()
    def tier_file(self, tmp_path: Path) -> Path:
        """Create a sample venue_tiers.json for testing."""
        data = {
            "S": {"CHI": "desc", "UIST": "desc", "CSCW": "desc"},
            "A": {"DIS": "desc", "TEI": "desc"},
            "B": {"NordiCHI": "desc"},
            "C": {"AVI": "desc"},
        }
        path = tmp_path / "venue_tiers.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_load_returns_dict(self, tier_file: Path):
        store = VenueTierStore(tier_file)
        data = store.load()
        assert isinstance(data, dict)
        assert "S" in data

    def test_get_tier_s(self, tier_file: Path):
        store = VenueTierStore(tier_file)
        assert store.get_tier("CHI") == "S"
        assert store.get_tier("UIST") == "S"

    def test_get_tier_a(self, tier_file: Path):
        store = VenueTierStore(tier_file)
        assert store.get_tier("DIS") == "A"

    def test_get_tier_b(self, tier_file: Path):
        store = VenueTierStore(tier_file)
        assert store.get_tier("NordiCHI") == "B"

    def test_get_tier_c(self, tier_file: Path):
        store = VenueTierStore(tier_file)
        assert store.get_tier("AVI") == "C"

    def test_get_tier_unknown(self, tier_file: Path):
        store = VenueTierStore(tier_file)
        assert store.get_tier("UNKNOWN_VENUE") is None

    def test_get_tier_case_insensitive(self, tier_file: Path):
        store = VenueTierStore(tier_file)
        assert store.get_tier("chi") == "S"
        assert store.get_tier("Chi") == "S"

    def test_get_score_s(self, tier_file: Path):
        store = VenueTierStore(tier_file)
        assert store.get_score("CHI") == 100

    def test_get_score_a(self, tier_file: Path):
        store = VenueTierStore(tier_file)
        assert store.get_score("DIS") == 75

    def test_get_score_b(self, tier_file: Path):
        store = VenueTierStore(tier_file)
        assert store.get_score("NordiCHI") == 50

    def test_get_score_c(self, tier_file: Path):
        store = VenueTierStore(tier_file)
        assert store.get_score("AVI") == 25

    def test_get_score_unknown(self, tier_file: Path):
        store = VenueTierStore(tier_file)
        assert store.get_score("UNKNOWN") == 10

    def test_load_missing_file_returns_empty(self, tmp_path: Path):
        store = VenueTierStore(tmp_path / "nonexistent.json")
        data = store.load()
        assert data == {}

    def test_real_venue_tiers_file(self):
        """Verify the actual venue_tiers.json file is valid."""
        real_path = Path(__file__).resolve().parent.parent / "data" / "venue_tiers.json"
        if real_path.exists():
            store = VenueTierStore(real_path)
            data = store.load()
            assert "S" in data
            assert "CHI" in data["S"]
            assert store.get_tier("CHI") == "S"
            assert store.get_score("CHI") == 100
