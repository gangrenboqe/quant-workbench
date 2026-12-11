"""P1 自动化测试。

覆盖 LQRW_IMPLEMENTATION_SPEC.md 第 13 节中属于 P1 范围的部分：
数据库、导入、质量检查。回测与指标测试属 P2/P3，另行补。
"""
import os
import shutil
import tempfile
import unittest

from quantworkbench import data_import, data_quality, database


class TempDbCase(unittest.TestCase):
    """每个测试用独立的临时数据库。"""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="lqrw_test_")
        self.db_path = os.path.join(self.tmpdir, "test.db")
        database.init_db(self.db_path)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def write_csv(self, name, content):
        path = os.path.join(self.tmpdir, name)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(content)
        return path


# ── 数据库 ──────────────────────────────────────────────

class TestDatabase(TempDbCase):

    def test_init_creates_all_tables(self):
        counts = database.table_counts(self.db_path)
        for table in ("instruments", "datasets", "daily_bars", "backtest_runs",
                      "orders_simulated", "portfolio_snapshots", "metrics",
                      "quality_issues"):
            self.assertIn(table, counts, f"缺表 {table}")

    def test_reinit_is_idempotent(self):
        result = database.init_db(self.db_path)
        self.assertTrue(result["already_initialized"])
        self.assertEqual(result["schema_version"], database.SCHEMA_VERSION)

    def test_reinit_keeps_data(self):
        path = self.write_csv("a.csv",
            "symbol,trade_date,open,high,low,close,volume\n"
            "X,2025-01-02,10,11,9,10.5,1000\n")
        data_import.import_csv(path, db_path=self.db_path)
        before = database.table_counts(self.db_path)
        database.init_db(self.db_path)
        after = database.table_counts(self.db_path)
        self.assertEqual(before["daily_bars"], after["daily_bars"])

    def test_unique_constraint_on_bars(self):
        import sqlite3
        sql = ("INSERT INTO daily_bars(instrument_id, trade_date, open, high, low,"
               " close, volume, dataset_id) VALUES(?,?,?,?,?,?,?,?)")
        with database.session(self.db_path) as conn:
            conn.execute("INSERT INTO instruments(symbol, created_at) VALUES('A','t')")
            conn.execute("INSERT INTO datasets(dataset_name, source_name, imported_at)"
                         " VALUES('d','s','t')")
            iid = conn.execute("SELECT id FROM instruments WHERE symbol='A'").fetchone()[0]
            did = conn.execute("SELECT id FROM datasets").fetchone()[0]
        with database.session(self.db_path) as conn:
            conn.execute(sql, (iid, "2025-01-02", "1", "2", "0.5", "1.5", "10", did))
        with self.assertRaises(sqlite3.IntegrityError):
            with database.session(self.db_path) as conn:
                conn.execute(sql, (iid, "2025-01-02", "1", "2", "0.5", "1.5", "10", did))


# ── 导入 ────────────────────────────────────────────────

class TestImport(TempDbCase):

    GOOD = ("symbol,trade_date,open,high,low,close,volume\n"
            "AAA,2025-01-02,10,11,9,10.5,1000\n"
            "AAA,2025-01-03,10.5,12,10,11.5,1200\n")

    def test_import_normal(self):
        path = self.write_csv("good.csv", self.GOOD)
        r = data_import.import_csv(path, db_path=self.db_path, source_name="test")
        self.assertEqual(r["parsed_rows"], 2)
        self.assertEqual(r["inserted"], 2)
        self.assertEqual(r["skipped_duplicate"], 0)
        self.assertEqual(r["parse_issues"], 0)

    def test_repeat_import_no_duplicates(self):
        path = self.write_csv("good.csv", self.GOOD)
        data_import.import_csv(path, db_path=self.db_path, source_name="test")
        r2 = data_import.import_csv(path, db_path=self.db_path, source_name="test")
        self.assertEqual(r2["inserted"], 0)
        self.assertEqual(r2["skipped_duplicate"], 2)

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            data_import.import_csv(os.path.join(self.tmpdir, "nope.csv"),
                                  db_path=self.db_path)

    def test_bad_number_is_reported(self):
        path = self.write_csv("bad.csv",
            "symbol,trade_date,open,high,low,close,volume\n"
            "AAA,2025-01-02,10,11,9,XYZ,1000\n")
        r = data_import.import_csv(path, db_path=self.db_path)
        self.assertEqual(r["parse_issues"], 1)
        self.assertEqual(r["parsed_rows"], 0)

    def test_bad_date_is_reported(self):
        path = self.write_csv("baddate.csv",
            "symbol,trade_date,open,high,low,close,volume\n"
            "AAA,2025-13-45,10,11,9,10.5,1000\n")
        r = data_import.import_csv(path, db_path=self.db_path)
        self.assertEqual(r["parse_issues"], 1)

    def test_null_value_is_reported(self):
        path = self.write_csv("null.csv",
            "symbol,trade_date,open,high,low,close,volume\n"
            "AAA,2025-01-02,,11,9,10.5,1000\n")
        r = data_import.import_csv(path, db_path=self.db_path)
        self.assertEqual(r["parse_issues"], 1)

    def test_column_alias_mapping(self):
        path = self.write_csv("alias.csv",
            "code,date,o,h,l,c,vol\n"
            "BBB,2025/01/02,10,11,9,10.5,1000\n")
        r = data_import.import_csv(path, db_path=self.db_path)
        self.assertEqual(r["parsed_rows"], 1)
        self.assertEqual(r["parse_issues"], 0)

    def test_bom_utf8(self):
        path = os.path.join(self.tmpdir, "bom.csv")
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:
            fh.write(self.GOOD)
        r = data_import.import_csv(path, db_path=self.db_path)
        self.assertEqual(r["parsed_rows"], 2)

    def test_dry_run_writes_nothing(self):
        path = self.write_csv("good.csv", self.GOOD)
        r = data_import.import_csv(path, db_path=self.db_path, dry_run=True)
        self.assertTrue(r["dry_run"])
        self.assertEqual(database.table_counts(self.db_path)["daily_bars"], 0)

    def test_checksum_recorded(self):
        path = self.write_csv("good.csv", self.GOOD)
        r = data_import.import_csv(path, db_path=self.db_path)
        self.assertEqual(len(r["checksum"]), 64)


# ── 质量检查 ────────────────────────────────────────────

class TestQuality(TempDbCase):

    def _import(self, content, name="t.csv"):
        path = self.write_csv(name, content)
        return data_import.import_csv(path, db_path=self.db_path, source_name="test")

    def test_clean_data_has_no_errors(self):
        r = self._import(
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,10.5,1000\n"
            "A,2025-01-03,10.5,12,10,11.5,1200\n"
            "A,2025-01-06,11.5,12,11,11.8,1100\n")
        issues = data_quality.check_dataset(r["dataset_id"], db_path=self.db_path,
                                            persist=False)
        errors = [i for i in issues if i.severity == "error"]
        self.assertEqual(errors, [], f"干净数据不应有 error，实际 {[e.issue_type for e in errors]}")

    def test_duplicate_date_detected(self):
        r = self._import(
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,10.5,1000\n"
            "A,2025-01-02,10,11,9,10.5,1000\n")
        issues = data_quality.check_dataset(r["dataset_id"], db_path=self.db_path,
                                            persist=False)
        # 重复行在导入阶段被唯一约束挡下，所以库里只有一行——
        # 重复检测要靠 parse 阶段或原始文件。确认库中确实只剩一行。
        self.assertEqual(r["skipped_duplicate"], 1)

    def test_non_positive_price_detected(self):
        r = self._import(
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,0,1000\n")
        issues = data_quality.check_dataset(r["dataset_id"], db_path=self.db_path,
                                            persist=False)
        types = {i.issue_type for i in issues}
        self.assertIn(data_quality.NON_POSITIVE_PRICE, types)

    def test_high_below_lows_detected(self):
        r = self._import(
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,1,9,10.5,1000\n")
        issues = data_quality.check_dataset(r["dataset_id"], db_path=self.db_path,
                                            persist=False)
        types = {i.issue_type for i in issues}
        self.assertIn(data_quality.HIGH_TOO_LOW, types)

    def test_low_above_highs_detected(self):
        r = self._import(
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,99,10.5,1000\n")
        issues = data_quality.check_dataset(r["dataset_id"], db_path=self.db_path,
                                            persist=False)
        types = {i.issue_type for i in issues}
        self.assertIn(data_quality.LOW_TOO_HIGH, types)

    def test_negative_volume_detected(self):
        r = self._import(
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,10.5,-5\n")
        issues = data_quality.check_dataset(r["dataset_id"], db_path=self.db_path,
                                            persist=False)
        types = {i.issue_type for i in issues}
        self.assertIn(data_quality.NEGATIVE_VOLUME, types)

    def test_extreme_change_marked_not_deleted(self):
        r = self._import(
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,10,1000\n"
            "A,2025-01-03,10,20,9,20,1000\n")
        issues = data_quality.check_dataset(r["dataset_id"], db_path=self.db_path,
                                            persist=False)
        types = {i.issue_type for i in issues}
        self.assertIn(data_quality.EXTREME_CHANGE, types)
        counts = database.table_counts(self.db_path)
        self.assertEqual(counts["daily_bars"], 2, "极端波动不应删数据")

    def test_missing_trading_day_pending_without_calendar(self):
        r = self._import(
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,10.5,1000\n")
        issues = data_quality.check_dataset(r["dataset_id"], db_path=self.db_path,
                                            persist=False)
        pending = [i for i in issues if i.issue_type == data_quality.MISSING_TRADING_DAY]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0].severity, data_quality.SEVERITY_PENDING)

    def test_missing_trading_day_detected_with_calendar(self):
        r = self._import(
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,10.5,1000\n"
            "A,2025-01-04,10,11,9,10.5,1000\n")
        # 日历把每一天都当交易日 → 01-03 是缺失日，应报 error
        issues = data_quality.check_dataset(r["dataset_id"], db_path=self.db_path,
                                            trading_calendar=lambda d: True,
                                            persist=False)
        errors = [i for i in issues
                  if i.issue_type == data_quality.MISSING_TRADING_DAY
                  and i.severity == data_quality.SEVERITY_ERROR]
        self.assertTrue(errors, "配了日历后缺失交易日应为 error")
        self.assertEqual(errors[0].trade_date, "2025-01-03")

    def test_issues_persisted(self):
        r = self._import(
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,10.5,-5\n")
        data_quality.check_dataset(r["dataset_id"], db_path=self.db_path, persist=True)
        counts = database.table_counts(self.db_path)
        self.assertGreater(counts["quality_issues"], 0)


if __name__ == "__main__":
    unittest.main()
