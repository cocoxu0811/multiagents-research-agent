"""Three-level analysis cache to minimise redundant LLM calls.

L1 — Schema cache   : keyed by file content hash → schema_info + data_summary
L2 — Query plan cache: keyed by (file_hash, normalised query) → SQL plan list
L3 — Full result cache: keyed by (file_hash, exact query) → complete pipeline output
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class CacheEntry:
    value: Any
    created_at: float = field(default_factory=time.time)
    hits: int = 0


@dataclass
class CacheStats:
    l1_hits: int = 0
    l1_misses: int = 0
    l2_hits: int = 0
    l2_misses: int = 0
    l3_hits: int = 0
    l3_misses: int = 0

    @property
    def total_saved_calls(self) -> int:
        """Each L3 hit saves 4 LLM calls, L2 saves 1, L1 saves 1."""
        return self.l3_hits * 4 + self.l2_hits + self.l1_hits

    def to_dict(self) -> dict:
        return {
            "l1_schema": {"hits": self.l1_hits, "misses": self.l1_misses},
            "l2_query_plan": {"hits": self.l2_hits, "misses": self.l2_misses},
            "l3_full_result": {"hits": self.l3_hits, "misses": self.l3_misses},
            "total_llm_calls_saved": self.total_saved_calls,
        }


def _file_hash(file_path: str) -> str:
    """Fast content hash: first 64KB + file size."""
    p = Path(file_path)
    if not p.exists():
        return file_path
    h = hashlib.sha256()
    size = p.stat().st_size
    h.update(str(size).encode())
    with open(p, "rb") as f:
        h.update(f.read(65536))
    return h.hexdigest()[:16]


def _normalise_query(query: str) -> str:
    """Collapse a user question into a canonical key for fuzzy matching.

    Steps: lowercase → strip punctuation → collapse whitespace → sort tokens.
    This makes "各维度的数据分析" ≈ "数据分析 各维度" hit the same cache key.
    """
    text = query.lower().strip()
    text = re.sub(r"[^\w\u4e00-\u9fff]+", " ", text)
    tokens = sorted(set(text.split()))
    return " ".join(tokens)


class AnalysisCache:
    """In-memory, thread-safe analysis cache with TTL eviction."""

    def __init__(self, ttl_seconds: int = 3600, max_entries_per_level: int = 200):
        self._ttl = ttl_seconds
        self._max = max_entries_per_level

        self._l1: dict[str, CacheEntry] = {}
        self._l2: dict[str, CacheEntry] = {}
        self._l3: dict[str, CacheEntry] = {}
        self._lock = Lock()
        self.stats = CacheStats()

    # ---- helpers ----

    def _is_valid(self, entry: CacheEntry | None) -> bool:
        if entry is None:
            return False
        return (time.time() - entry.created_at) < self._ttl

    def _evict(self, store: dict[str, CacheEntry]) -> None:
        if len(store) <= self._max:
            return
        # Remove oldest entries beyond limit
        sorted_keys = sorted(store, key=lambda k: store[k].created_at)
        for k in sorted_keys[: len(store) - self._max]:
            del store[k]

    # ---- L1: Schema cache ----

    def get_schema(self, file_path: str) -> dict | None:
        key = _file_hash(file_path)
        with self._lock:
            entry = self._l1.get(key)
            if self._is_valid(entry):
                entry.hits += 1
                self.stats.l1_hits += 1
                logger.info("L1 schema cache HIT for %s (hits=%d)", key[:8], entry.hits)
                return entry.value
            self.stats.l1_misses += 1
            return None

    def set_schema(self, file_path: str, schema_data: dict) -> None:
        key = _file_hash(file_path)
        with self._lock:
            self._l1[key] = CacheEntry(value=schema_data)
            self._evict(self._l1)

    # ---- L2: Query plan cache ----

    def _l2_key(self, file_path: str, query: str) -> str:
        fh = _file_hash(file_path)
        nq = _normalise_query(query)
        return f"{fh}:{hashlib.md5(nq.encode()).hexdigest()[:12]}"

    def get_query_plan(self, file_path: str, query: str) -> list[dict] | None:
        key = self._l2_key(file_path, query)
        with self._lock:
            entry = self._l2.get(key)
            if self._is_valid(entry):
                entry.hits += 1
                self.stats.l2_hits += 1
                logger.info("L2 query-plan cache HIT for %s (hits=%d)", key[:12], entry.hits)
                return entry.value
            self.stats.l2_misses += 1
            return None

    def set_query_plan(self, file_path: str, query: str, plan: list[dict]) -> None:
        key = self._l2_key(file_path, query)
        with self._lock:
            self._l2[key] = CacheEntry(value=plan)
            self._evict(self._l2)

    # ---- L3: Full result cache ----

    def _l3_key(self, file_path: str, query: str) -> str:
        fh = _file_hash(file_path)
        exact = hashlib.md5(query.strip().encode()).hexdigest()[:12]
        return f"{fh}:{exact}"

    def get_full_result(self, file_path: str, query: str) -> dict | None:
        key = self._l3_key(file_path, query)
        with self._lock:
            entry = self._l3.get(key)
            if self._is_valid(entry):
                entry.hits += 1
                self.stats.l3_hits += 1
                logger.info("L3 full-result cache HIT (hits=%d)", entry.hits)
                return entry.value
            self.stats.l3_misses += 1
            return None

    def set_full_result(self, file_path: str, query: str, result: dict) -> None:
        key = self._l3_key(file_path, query)
        with self._lock:
            self._l3[key] = CacheEntry(value=result)
            self._evict(self._l3)

    # ---- Management ----

    def clear(self) -> None:
        with self._lock:
            self._l1.clear()
            self._l2.clear()
            self._l3.clear()
            self.stats = CacheStats()

    def get_stats(self) -> dict:
        with self._lock:
            return {
                **self.stats.to_dict(),
                "entries": {
                    "l1_schema": len(self._l1),
                    "l2_query_plan": len(self._l2),
                    "l3_full_result": len(self._l3),
                },
                "ttl_seconds": self._ttl,
            }


def _create_cache() -> AnalysisCache:
    try:
        from app.config import get_settings
        s = get_settings()
        return AnalysisCache(ttl_seconds=s.cache_ttl_seconds, max_entries_per_level=s.cache_max_entries)
    except Exception:
        return AnalysisCache()


# Singleton
analysis_cache = _create_cache()
