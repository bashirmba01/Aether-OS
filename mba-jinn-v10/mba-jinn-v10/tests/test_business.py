"""Offline tests for Dukaan Brain (core/business.py).

Read-only guarantee, SELECT-only guard, named queries, CSV/SQLite sources,
row cap and timeout. No network, no real shop DB needed.
"""

import datetime as dt
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.business import (  # noqa: E402
    CSVSource,
    SQLiteSource,
    answer_question,
    describe_schema,
    ensure_select_only,
    run_custom_sql,
)


def _make_shop_db(path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE sales (id INTEGER PRIMARY KEY, item TEXT, total REAL, sale_date TEXT)")
    today = dt.date.today().isoformat()
    conn.executemany(
        "INSERT INTO sales (item, total, sale_date) VALUES (?,?,?)",
        [("chawal", 5000.0, today), ("atta", 2500.0, today), ("cheeni", 1200.0, "2020-01-01")],
    )
    conn.execute("CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT, udhar REAL)")
    conn.executemany(
        "INSERT INTO customers (name, udhar) VALUES (?,?)",
        [("Ahmed", 15000.0), ("Bilal", 3000.0)],
    )
    conn.commit()
    conn.close()


def _cfg_for(db_path):
    return {
        "business": {
            "sources": {"shop": {"type": "sqlite", "path": db_path}},
            "queries": {
                "today_sales": {
                    "source": "shop",
                    "triggers": ["aaj ki sale", "today sale", "aaj sale"],
                    "sql": "SELECT IFNULL(SUM(total),0) AS total, COUNT(*) AS bills FROM sales "
                           "WHERE date(sale_date) = date('{today}')",
                    "summary": "Aaj ki sale: Rs {total} ({bills} bills)",
                    "empty": "Aaj abhi tak koi sale nahi hui.",
                },
                "total_udhar": {
                    "source": "shop",
                    "triggers": ["udhar", "qarz", "lena dena"],
                    "sql": "SELECT IFNULL(SUM(udhar),0) AS total FROM customers",
                    "summary": "Kul udhar: Rs {total}",
                },
            },
        }
    }


class SelectOnlyGuardTests(unittest.TestCase):
    def test_allows_plain_select(self):
        self.assertEqual(ensure_select_only("SELECT 1"), "SELECT 1")
        self.assertEqual(ensure_select_only("  select * from t;  "), "select * from t")

    def test_allows_leading_comments_and_with(self):
        self.assertIn("SELECT", ensure_select_only("-- hello\nSELECT 1"))
        self.assertIn("SELECT", ensure_select_only("/* x */ WITH a AS (SELECT 1) SELECT * FROM a"))

    def test_rejects_writes(self):
        for bad in ["DROP TABLE t", "delete from t", "INSERT INTO t VALUES (1)",
                    "UPDATE t SET a=1", "ALTER TABLE t ADD c TEXT",
                    "CREATE TABLE x (a)", "SELECT 1; DELETE FROM t",
                    "WITH x AS (SELECT 1) DELETE FROM t",
                    "PRAGMA table_info(t)", ""]:
            with self.assertRaises(ValueError, msg=bad):
                ensure_select_only(bad)

    def test_rejects_stacked_statements(self):
        with self.assertRaises(ValueError):
            ensure_select_only("SELECT 1; SELECT 2")


class SQLiteSourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "shop.db")
        _make_shop_db(self.db)
        self.src = SQLiteSource(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            SQLiteSource(os.path.join(self.tmp.name, "nope.db"))

    def test_tables_and_columns(self):
        self.assertEqual(self.src.tables(), ["customers", "sales"])
        self.assertIn("total", self.src.columns("sales"))

    def test_query_ok(self):
        res = self.src.query("SELECT COUNT(*) AS n FROM sales")
        self.assertEqual(res["rows"][0]["n"], 3)

    def test_query_rejects_write(self):
        with self.assertRaises(ValueError):
            self.src.query("DELETE FROM sales")
        # data untouched
        res = self.src.query("SELECT COUNT(*) AS n FROM sales")
        self.assertEqual(res["rows"][0]["n"], 3)

    def test_readonly_at_sqlite_level(self):
        conn = self.src._connect()
        try:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("INSERT INTO sales (item,total,sale_date) VALUES ('x',1,'2020-01-01')")
        finally:
            conn.close()

    def test_row_cap(self):
        conn = sqlite3.connect(self.db)
        conn.executemany("INSERT INTO sales (item,total,sale_date) VALUES (?,?,?)",
                         [("x", 1, "2020-01-01")] * 150)
        conn.commit()
        conn.close()
        res = self.src.query("SELECT * FROM sales")
        self.assertTrue(res["truncated"])
        self.assertEqual(len(res["rows"]), 100)

    def test_timeout(self):
        src = SQLiteSource(self.db, timeout=0.05)
        with self.assertRaises(TimeoutError):
            src.query("WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) "
                      "SELECT COUNT(*) FROM c")


class CSVSourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.csv_path = os.path.join(self.tmp.name, "sales.csv")
        with open(self.csv_path, "w", encoding="utf-8") as fh:
            fh.write("item,total\nchawal,5000\natta,2500\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_query_csv(self):
        src = CSVSource(self.csv_path, table="sales")
        self.assertEqual(src.tables(), ["sales"])
        res = src.query("SELECT SUM(CAST(total AS REAL)) AS t FROM sales")
        self.assertEqual(res["rows"][0]["t"], 7500.0)

    def test_csv_rejects_write(self):
        src = CSVSource(self.csv_path, table="sales")
        with self.assertRaises(ValueError):
            src.query("UPDATE sales SET total='0'")


class AnswerQuestionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "shop.db")
        _make_shop_db(self.db)
        self.cfg = _cfg_for(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_today_sales_summary(self):
        out = answer_question("aaj ki sale kitni hui?", self.cfg)
        self.assertIn("7500", out)
        self.assertIn("2 bills", out)

    def test_udhar_summary(self):
        out = answer_question("kul udhar kitna hai?", self.cfg)
        self.assertIn("18000", out)

    def test_no_matching_query(self):
        out = answer_question("mausam kaisa hai?", self.cfg)
        self.assertIn("koi query nahi mili", out)

    def test_no_sources(self):
        out = answer_question("aaj ki sale?", {"business": {}})
        self.assertIn("connect nahi hai", out)

    def test_custom_sql_via_run_custom_sql(self):
        out = run_custom_sql("SELECT name, udhar FROM customers ORDER BY udhar DESC", self.cfg)
        self.assertIn("Ahmed", out)

    def test_custom_sql_injection_blocked(self):
        out = run_custom_sql("SELECT * FROM customers; DROP TABLE customers", self.cfg)
        self.assertIn("masla", out)
        src = SQLiteSource(self.db)
        self.assertIn("customers", src.tables())

    def test_describe_schema(self):
        text = describe_schema(self.cfg)
        self.assertIn("sales(", text)
        self.assertIn("today_sales", text)


if __name__ == "__main__":
    unittest.main()
