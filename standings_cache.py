from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any


class StandingsFolderCache:
    """JSON-backed folder cache for standings envelopes and parsed fixture dumps."""

    def __init__(self, cache_dir: str = "sports_standings_store", ttl_seconds: int = 3600) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.ttl_seconds = int(ttl_seconds)
        self._lock = threading.Lock()

    def _cache_path(self, key: str) -> Path:
        safe = "".join(ch if ch.isalnum() or ch in ("_", "-", ".") else "_" for ch in str(key))
        return self.cache_dir / f"{safe}.json"

    def _cleanup_temp_files(self) -> None:
        for tmp in self.cache_dir.glob("*.json.tmp"):
            try:
                tmp.unlink()
            except OSError:
                pass

    def _load_envelope(self, path: Path) -> dict[str, Any] | None:
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def inspect_entry(self, key: str) -> dict[str, Any] | None:
        return self._load_envelope(self._cache_path(key))

    def put_entry(self, key: str, payload: dict[str, Any]) -> Path:
        path = self._cache_path(key)
        envelope = {
            "key": key,
            "fetched_at": time.time(),
            "ttl_seconds": self.ttl_seconds,
            **payload,
        }
        with self._lock:
            self._cleanup_temp_files()
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(envelope, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
        return path

    def list_entries(self) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for path in sorted(self.cache_dir.glob("*.json")):
            if path.name == "aliases.json":
                continue
            env = self._load_envelope(path)
            if env is None:
                continue
            entries.append(
                {
                    "key": env.get("key") or path.stem,
                    "fetched_at": env.get("fetched_at", 0),
                    "size_bytes": path.stat().st_size,
                }
            )
        return entries

    def total_size_bytes(self) -> int:
        total = 0
        for path in self.cache_dir.glob("*.json"):
            if path.name == "aliases.json":
                continue
            try:
                total += path.stat().st_size
            except OSError:
                pass
        return total


def extract_rows(entry: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(entry, dict):
        return []
    unified = entry.get("unified_table")
    if isinstance(unified, dict) and isinstance(unified.get("entries"), list):
        return [r for r in unified["entries"] if isinstance(r, dict)]
    rows = entry.get("rows")
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
