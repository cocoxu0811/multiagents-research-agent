"""Tests for the session workspace (multi-file DuckDB) and research tool layer."""

import csv
import io
from pathlib import Path

import pytest

from app.research.tools import run_tool, summarize_result
from app.services.workspace_service import (
    SQLGuardError,
    Workspace,
    WorkspaceFile,
    get_workspace,
    reset_workspace,
    validate_sql,
)


def _write_csv(path: Path, headers: list[str], rows: list[list]) -> None:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    path.write_text(buf.getvalue())


@pytest.fixture
def two_files(tmp_path: Path) -> list[WorkspaceFile]:
    orders = tmp_path / "orders.csv"
    _write_csv(
        orders,
        ["order_id", "city_id", "amount", "payment"],
        [
            [1, 1, 120.5, "card"],
            [2, 1, 80.0, "cash"],
            [3, 2, 200.0, "card"],
            [4, 2, 50.0, "cash"],
            [5, 3, 300.0, "card"],
            [6, 3, 10.0, "cash"],
        ],
    )
    cities = tmp_path / "cities.csv"
    _write_csv(
        cities,
        ["city_id", "city_name"],
        [[1, "Beijing"], [2, "Shanghai"], [3, "Shenzhen"]],
    )
    return [
        WorkspaceFile(file_id="f1", file_path=str(orders), file_name="orders.csv"),
        WorkspaceFile(file_id="f2", file_path=str(cities), file_name="cities.csv"),
    ]


class TestSQLGuard:
    def test_allows_select(self):
        assert validate_sql("SELECT 1") == "SELECT 1"

    def test_allows_cte(self):
        sql = "WITH t AS (SELECT 1 AS x) SELECT * FROM t"
        assert validate_sql(sql) == sql

    def test_blocks_insert(self):
        with pytest.raises(SQLGuardError):
            validate_sql("INSERT INTO t VALUES (1)")

    def test_blocks_attach(self):
        with pytest.raises(SQLGuardError):
            validate_sql("ATTACH 'other.db' AS other")

    def test_blocks_copy(self):
        with pytest.raises(SQLGuardError):
            validate_sql("COPY t TO '/tmp/out.csv'")

    def test_blocks_install(self):
        with pytest.raises(SQLGuardError):
            validate_sql("INSTALL httpfs")

    def test_blocks_multiple_statements(self):
        with pytest.raises(SQLGuardError):
            validate_sql("SELECT 1; SELECT 2")

    def test_blocks_keyword_hidden_in_comment(self):
        with pytest.raises(SQLGuardError):
            validate_sql("-- harmless\nDROP TABLE t")

    def test_column_named_update_is_fine(self):
        sql = 'SELECT "update" FROM t'
        assert validate_sql(sql) == sql


class TestWorkspace:
    def test_registers_all_files(self, two_files):
        ws = Workspace("s1", two_files)
        names = {t.table_name for t in ws.tables}
        assert names == {"orders", "cities"}
        assert all(t.row_count > 0 for t in ws.tables)
        ws.close()

    def test_cross_file_join(self, two_files):
        ws = Workspace("s2", two_files)
        result = ws.run_sql(
            'SELECT c.city_name, SUM(o.amount) AS total '
            'FROM "orders" o JOIN "cities" c ON o.city_id = c.city_id '
            "GROUP BY c.city_name ORDER BY total DESC"
        )
        assert result["row_count"] == 3
        assert result["data"][0]["city_name"] == "Shenzhen"
        assert result["data"][0]["total"] == 310.0
        ws.close()

    def test_external_access_disabled_after_load(self, two_files, tmp_path):
        ws = Workspace("s3", two_files)
        extra = tmp_path / "extra.csv"
        _write_csv(extra, ["a"], [[1]])
        with pytest.raises(Exception):
            ws.run_sql(f"SELECT * FROM read_csv_auto('{extra}')")
        ws.close()

    def test_row_limit(self, tmp_path):
        big = tmp_path / "big.csv"
        _write_csv(big, ["n"], [[i] for i in range(1000)])
        ws = Workspace("s4", [WorkspaceFile("f", str(big), "big.csv")])
        result = ws.run_sql('SELECT * FROM "big"', max_rows=100)
        assert result["row_count"] == 100
        assert result["truncated"] is True
        ws.close()

    def test_duplicate_table_names_get_suffix(self, tmp_path):
        d1 = tmp_path / "a"
        d2 = tmp_path / "b"
        d1.mkdir()
        d2.mkdir()
        _write_csv(d1 / "data.csv", ["x"], [[1]])
        _write_csv(d2 / "data.csv", ["x"], [[2]])
        ws = Workspace("s5", [
            WorkspaceFile("f1", str(d1 / "data.csv"), "data.csv"),
            WorkspaceFile("f2", str(d2 / "data.csv"), "data.csv"),
        ])
        names = sorted(t.table_name for t in ws.tables)
        assert names == ["data", "data_2"]
        ws.close()

    def test_registry_rebuilds_on_file_change(self, two_files):
        ws1 = get_workspace("sess-x", two_files[:1])
        assert len(ws1.tables) == 1
        ws2 = get_workspace("sess-x", two_files)
        assert len(ws2.tables) == 2
        reset_workspace("sess-x")


class TestResearchTools:
    @pytest.fixture
    def ws(self, two_files):
        workspace = Workspace("tools", two_files)
        yield workspace
        workspace.close()

    def test_run_sql_tool(self, ws):
        result = run_tool(ws, "run_sql", {"sql": 'SELECT * FROM "orders"'}, {})
        assert result["row_count"] == 6
        assert "amount" in result["columns"]

    def test_run_sql_tool_rejects_ddl(self, ws):
        with pytest.raises(SQLGuardError):
            run_tool(ws, "run_sql", {"sql": "CREATE TABLE evil AS SELECT 1"}, {})

    def test_describe_via_input_from(self, ws):
        artifact = run_tool(ws, "run_sql", {"sql": 'SELECT * FROM "orders"'}, {})
        artifacts = {"step_1": artifact}
        result = run_tool(ws, "describe", {"input_from": 1}, artifacts)
        assert "describe" in result
        assert result["row_count"] == 6

    def test_group_compare_with_t_test(self, ws):
        artifact = run_tool(ws, "run_sql", {"sql": 'SELECT payment, amount FROM "orders"'}, {})
        artifacts = {"step_1": artifact}
        result = run_tool(
            ws, "group_compare",
            {"input_from": 1, "group_column": "payment", "value_column": "amount"},
            artifacts,
        )
        assert len(result["groups"]) == 2
        by_name = {g["group"]: g for g in result["groups"]}
        assert by_name["card"]["n"] == 3
        assert by_name["cash"]["n"] == 3
        assert "welch_t_test" in result
        assert 0 <= result["welch_t_test"]["p_value"] <= 1

    def test_build_chart(self, ws):
        artifact = run_tool(ws, "run_sql", {
            "sql": 'SELECT payment, SUM(amount) AS total FROM "orders" GROUP BY payment',
        }, {})
        artifacts = {"step_1": artifact}
        result = run_tool(ws, "build_chart", {
            "input_from": 1,
            "chart_type": "bar",
            "x_field": "payment",
            "y_field": "total",
            "title": "支付方式金额对比",
        }, artifacts)
        spec = result["chart_spec"]
        assert spec["series"][0]["type"] == "bar"
        assert len(spec["series"][0]["data"]) == 2

    def test_missing_input_from_raises(self, ws):
        with pytest.raises(ValueError, match="input_from"):
            run_tool(ws, "describe", {}, {})

    def test_unknown_tool_raises(self, ws):
        with pytest.raises(ValueError, match="Unknown tool"):
            run_tool(ws, "rm_rf", {}, {})

    def test_summarize_run_sql(self):
        summary = summarize_result("run_sql", {"columns": ["a"], "row_count": 3, "data": [{"a": 1}]})
        assert "3 行" in summary
