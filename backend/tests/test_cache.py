"""Tests for the three-level analysis cache."""

import time
import tempfile
import os

from app.services.cache_service import AnalysisCache, _normalise_query


class TestNormaliseQuery:
    def test_identical_queries(self):
        assert _normalise_query("各维度的数据分析") == _normalise_query("各维度的数据分析")

    def test_reordered_tokens(self):
        assert _normalise_query("数据分析 各维度") == _normalise_query("各维度 数据分析")

    def test_whitespace_insensitive(self):
        assert _normalise_query("  数据   分析  ") == _normalise_query("数据 分析")

    def test_punctuation_stripped(self):
        assert _normalise_query("数据分析！各维度？") == _normalise_query("数据分析 各维度")


class TestL1SchemaCache:
    def setup_method(self):
        self.cache = AnalysisCache(ttl_seconds=10, max_entries_per_level=5)
        self.tmp = tempfile.NamedTemporaryFile(suffix=".csv", delete=False, mode="w")
        self.tmp.write("a,b\n1,2\n")
        self.tmp.close()

    def teardown_method(self):
        os.unlink(self.tmp.name)

    def test_miss_then_hit(self):
        assert self.cache.get_schema(self.tmp.name) is None
        self.cache.set_schema(self.tmp.name, {"columns": ["a", "b"], "summary": "test"})
        result = self.cache.get_schema(self.tmp.name)
        assert result is not None
        assert result["summary"] == "test"
        assert self.cache.stats.l1_hits == 1
        assert self.cache.stats.l1_misses == 1

    def test_ttl_expiry(self):
        cache = AnalysisCache(ttl_seconds=0, max_entries_per_level=5)
        cache.set_schema(self.tmp.name, {"expired": True})
        time.sleep(0.01)
        assert cache.get_schema(self.tmp.name) is None


class TestL2QueryPlanCache:
    def setup_method(self):
        self.cache = AnalysisCache(ttl_seconds=10, max_entries_per_level=5)

    def test_similar_queries_hit(self):
        plan = [{"label": "总览", "sql": "SELECT COUNT(*) FROM t"}]
        self.cache.set_query_plan("/data.csv", "数据分析 各维度", plan)
        # Reordered tokens should hit
        result = self.cache.get_query_plan("/data.csv", "各维度 数据分析")
        assert result is not None
        assert result[0]["label"] == "总览"
        assert self.cache.stats.l2_hits == 1

    def test_different_file_miss(self):
        plan = [{"label": "x", "sql": "SELECT 1"}]
        self.cache.set_query_plan("/a.csv", "test", plan)
        assert self.cache.get_query_plan("/b.csv", "test") is None
        assert self.cache.stats.l2_misses == 1


class TestL3FullResultCache:
    def setup_method(self):
        self.cache = AnalysisCache(ttl_seconds=10, max_entries_per_level=5)

    def test_exact_match(self):
        full = {"report": "# Report", "chart_specs": [{"type": "bar"}]}
        self.cache.set_full_result("/d.csv", "分析一下", full)
        result = self.cache.get_full_result("/d.csv", "分析一下")
        assert result is not None
        assert result["report"] == "# Report"

    def test_slight_difference_miss(self):
        full = {"report": "# Report"}
        self.cache.set_full_result("/d.csv", "分析一下", full)
        assert self.cache.get_full_result("/d.csv", "分析一下吧") is None


class TestCacheEviction:
    def test_max_entries_eviction(self):
        cache = AnalysisCache(ttl_seconds=60, max_entries_per_level=3)
        for i in range(5):
            cache.set_full_result(f"/{i}.csv", "q", {"report": f"r{i}"})
        stats = cache.get_stats()
        assert stats["entries"]["l3_full_result"] <= 3


class TestCacheStats:
    def test_saved_calls_accounting(self):
        cache = AnalysisCache(ttl_seconds=60)
        cache.set_schema("/f.csv", {"x": 1})
        cache.get_schema("/f.csv")  # l1 hit → 1 call saved
        cache.set_full_result("/f.csv", "q", {"report": "r"})
        cache.get_full_result("/f.csv", "q")  # l3 hit → 4 calls saved
        stats = cache.get_stats()
        assert stats["total_llm_calls_saved"] == 5

    def test_clear_resets(self):
        cache = AnalysisCache()
        cache.set_schema("/f.csv", {"x": 1})
        cache.clear()
        assert cache.get_schema("/f.csv") is None
        stats = cache.get_stats()
        assert stats["entries"]["l1_schema"] == 0
