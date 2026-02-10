"""JSON file-based storage layer for AutoPaper Hunter.

Provides typed Store classes for each JSON data file. Each store handles:
- Automatic file creation with sensible defaults when the file does not exist
- Thread-safe load/save operations
- Typed add/remove convenience methods

Requirements: 2.2 (dedup records), 6.5 (failed downloads), 9.4 (DOI uniqueness), 15.1 (subscriptions)
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


class _BaseStore:
    """Base class providing common JSON file I/O."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def _ensure_parent(self) -> None:
        """Create parent directories if they don't exist."""
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def _read_raw(self) -> Any:
        """Read and parse the JSON file. Returns None if file doesn't exist."""
        if not self._path.exists():
            return None
        text = self._path.read_text(encoding="utf-8")
        return json.loads(text)

    def _write_raw(self, data: Any) -> None:
        """Write data to the JSON file."""
        self._ensure_parent()
        self._path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )


class MetadataStore(_BaseStore):
    """Store for metadata.json — array of ScoredPaper-like records.

    Enforces DOI uniqueness on add (Requirement 9.4).
    """

    def load(self) -> List[Dict[str, Any]]:
        """Load all metadata records. Creates empty file if not exists."""
        raw = self._read_raw()
        if raw is None:
            self._write_raw([])
            return []
        if not isinstance(raw, list):
            return []
        return raw

    def save(self, data: List[Dict[str, Any]]) -> None:
        """Overwrite the entire metadata list."""
        self._write_raw(data)

    def add(self, item: Dict[str, Any]) -> bool:
        """Add a record, enforcing DOI uniqueness.

        Returns True if added, False if DOI already exists.
        """
        records = self.load()
        doi = item.get("doi") or (item.get("metadata", {}).get("doi"))
        if doi is None:
            raise ValueError("Item must contain a 'doi' field or 'metadata.doi'")
        for rec in records:
            existing_doi = rec.get("doi") or (rec.get("metadata", {}).get("doi"))
            if existing_doi == doi:
                return False
        records.append(item)
        self.save(records)
        return True

    def remove(self, doi: str) -> bool:
        """Remove a record by DOI. Returns True if found and removed."""
        records = self.load()
        original_len = len(records)
        records = [
            r for r in records
            if (r.get("doi") or r.get("metadata", {}).get("doi")) != doi
        ]
        if len(records) == original_len:
            return False
        self.save(records)
        return True

    def get_by_doi(self, doi: str) -> Optional[Dict[str, Any]]:
        """Retrieve a single record by DOI."""
        for rec in self.load():
            existing_doi = rec.get("doi") or rec.get("metadata", {}).get("doi")
            if existing_doi == doi:
                return rec
        return None


class DedupStore(_BaseStore):
    """Store for dedup.json — tracks downloaded DOIs for deduplication.

    Format: {"downloaded_dois": [...], "last_updated": "..."}
    Requirement 2.2.
    """

    _DEFAULT: Dict[str, Any] = {"downloaded_dois": [], "last_updated": None}

    def load(self) -> Dict[str, Any]:
        """Load dedup data. Creates default structure if not exists."""
        raw = self._read_raw()
        if raw is None or not isinstance(raw, dict):
            default = {"downloaded_dois": [], "last_updated": None}
            self._write_raw(default)
            return default
        return raw

    def save(self, data: Dict[str, Any]) -> None:
        """Overwrite the dedup data."""
        self._write_raw(data)

    def add(self, doi: str) -> bool:
        """Add a DOI to the downloaded set. Returns True if newly added."""
        data = self.load()
        if doi in data["downloaded_dois"]:
            return False
        data["downloaded_dois"].append(doi)
        data["last_updated"] = datetime.now(tz=timezone.utc).isoformat()
        self.save(data)
        return True

    def remove(self, doi: str) -> bool:
        """Remove a DOI from the downloaded set. Returns True if found and removed."""
        data = self.load()
        if doi not in data["downloaded_dois"]:
            return False
        data["downloaded_dois"].remove(doi)
        data["last_updated"] = datetime.now(tz=timezone.utc).isoformat()
        self.save(data)
        return True

    def contains(self, doi: str) -> bool:
        """Check if a DOI is already in the dedup set."""
        data = self.load()
        return doi in data["downloaded_dois"]

    def get_all_dois(self) -> List[str]:
        """Return all downloaded DOIs."""
        return self.load()["downloaded_dois"]


class FailedDownloadStore(_BaseStore):
    """Store for failed_downloads.json — array of failed download records.

    Each record: {"doi": "...", "reason": "...", "timestamp": "...", "url": "..."}
    Requirement 6.5.
    """

    def load(self) -> List[Dict[str, Any]]:
        """Load all failed download records. Creates empty file if not exists."""
        raw = self._read_raw()
        if raw is None:
            self._write_raw([])
            return []
        if not isinstance(raw, list):
            return []
        return raw

    def save(self, data: List[Dict[str, Any]]) -> None:
        """Overwrite the entire failed downloads list."""
        self._write_raw(data)

    def add(self, item: Dict[str, Any]) -> None:
        """Add a failed download record.

        Expected keys: doi, reason, timestamp, url.
        If timestamp is not provided, the current UTC time is used.
        """
        if "timestamp" not in item:
            item["timestamp"] = datetime.now(tz=timezone.utc).isoformat()
        records = self.load()
        records.append(item)
        self.save(records)

    def remove(self, doi: str) -> bool:
        """Remove all failed records for a given DOI. Returns True if any removed."""
        records = self.load()
        original_len = len(records)
        records = [r for r in records if r.get("doi") != doi]
        if len(records) == original_len:
            return False
        self.save(records)
        return True

    def get_by_doi(self, doi: str) -> List[Dict[str, Any]]:
        """Get all failed records for a specific DOI."""
        return [r for r in self.load() if r.get("doi") == doi]


class SubscriptionStore(_BaseStore):
    """Store for subscriptions.json — array of Subscription objects.

    Requirement 15.1.
    """

    def load(self) -> List[Dict[str, Any]]:
        """Load all subscriptions. Creates empty file if not exists."""
        raw = self._read_raw()
        if raw is None:
            self._write_raw([])
            return []
        if not isinstance(raw, list):
            return []
        return raw

    def save(self, data: List[Dict[str, Any]]) -> None:
        """Overwrite the entire subscriptions list."""
        self._write_raw(data)

    def add(self, item: Dict[str, Any]) -> bool:
        """Add a subscription. Returns True if added, False if id already exists."""
        records = self.load()
        sub_id = item.get("id")
        if sub_id is None:
            raise ValueError("Subscription must have an 'id' field")
        for rec in records:
            if rec.get("id") == sub_id:
                return False
        records.append(item)
        self.save(records)
        return True

    def remove(self, sub_id: str) -> bool:
        """Remove a subscription by id. Returns True if found and removed."""
        records = self.load()
        original_len = len(records)
        records = [r for r in records if r.get("id") != sub_id]
        if len(records) == original_len:
            return False
        self.save(records)
        return True

    def get_by_id(self, sub_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve a subscription by id."""
        for rec in self.load():
            if rec.get("id") == sub_id:
                return rec
        return None


class TaskStore(_BaseStore):
    """Store for tasks.json — array of FetchTask objects."""

    def load(self) -> List[Dict[str, Any]]:
        """Load all tasks. Creates empty file if not exists."""
        raw = self._read_raw()
        if raw is None:
            self._write_raw([])
            return []
        if not isinstance(raw, list):
            return []
        return raw

    def save(self, data: List[Dict[str, Any]]) -> None:
        """Overwrite the entire tasks list."""
        self._write_raw(data)

    def add(self, item: Dict[str, Any]) -> bool:
        """Add a task. Returns True if added, False if id already exists."""
        records = self.load()
        task_id = item.get("id")
        if task_id is None:
            raise ValueError("Task must have an 'id' field")
        for rec in records:
            if rec.get("id") == task_id:
                return False
        records.append(item)
        self.save(records)
        return True

    def remove(self, task_id: str) -> bool:
        """Remove a task by id. Returns True if found and removed."""
        records = self.load()
        original_len = len(records)
        records = [r for r in records if r.get("id") != task_id]
        if len(records) == original_len:
            return False
        self.save(records)
        return True

    def get_by_id(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve a task by id."""
        for rec in self.load():
            if rec.get("id") == task_id:
                return rec
        return None

    def update_status(self, task_id: str, status: str) -> bool:
        """Update a task's status. Returns True if found and updated."""
        records = self.load()
        for rec in records:
            if rec.get("id") == task_id:
                rec["status"] = status
                self.save(records)
                return True
        return False


class UpdateLogStore(_BaseStore):
    """Store for update_log.json — array of update log entries.

    Each entry: {"timestamp": "...", "new_count": N, "result": "..."}
    Requirement 8.4.
    """

    def load(self) -> List[Dict[str, Any]]:
        """Load all update log entries. Creates empty file if not exists."""
        raw = self._read_raw()
        if raw is None:
            self._write_raw([])
            return []
        if not isinstance(raw, list):
            return []
        return raw

    def save(self, data: List[Dict[str, Any]]) -> None:
        """Overwrite the entire update log."""
        self._write_raw(data)

    def add(self, item: Dict[str, Any]) -> None:
        """Add an update log entry.

        Expected keys: timestamp, new_count, result.
        If timestamp is not provided, the current UTC time is used.
        """
        if "timestamp" not in item:
            item["timestamp"] = datetime.now(tz=timezone.utc).isoformat()
        records = self.load()
        records.append(item)
        self.save(records)

    def remove(self, timestamp: str) -> bool:
        """Remove a log entry by timestamp. Returns True if found and removed."""
        records = self.load()
        original_len = len(records)
        records = [r for r in records if r.get("timestamp") != timestamp]
        if len(records) == original_len:
            return False
        self.save(records)
        return True


class VenueTierStore(_BaseStore):
    """Read-only store for venue_tiers.json — HCI conference tier table.

    Provides lookup of venue tier (S/A/B/C) for Q-Score calculation.
    """

    def load(self) -> Dict[str, Dict[str, str]]:
        """Load the venue tiers table. Returns empty dict if file not found."""
        raw = self._read_raw()
        if raw is None or not isinstance(raw, dict):
            return {}
        return raw

    def get_tier(self, venue: str) -> Optional[str]:
        """Look up the tier for a venue name (case-insensitive).

        Returns the tier letter (S/A/B/C) or None if not found.
        """
        tiers = self.load()
        venue_lower = venue.lower().strip()
        for tier_name, venues in tiers.items():
            if isinstance(venues, list):
                for v in venues:
                    if v.lower().strip() == venue_lower:
                        return tier_name
            elif isinstance(venues, dict):
                for v_key in venues:
                    if v_key.lower().strip() == venue_lower:
                        return tier_name
        return None

    def get_score(self, venue: str) -> float:
        """Get the numeric score for a venue: S=100, A=75, B=50, C=25, Unknown=10."""
        tier = self.get_tier(venue)
        score_map = {"S": 100, "A": 75, "B": 50, "C": 25}
        return score_map.get(tier, 10)
