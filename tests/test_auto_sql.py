"""只读 SQL 工具的安全契约。

AI 现场编排会自己写 SQL，所以这层的边界必须钉死：
- 只能读，写语句/多语句/PRAGMA 一律拒绝；
- 含凭据的表（settings / ssh_hosts / share_links）不可见、不可查；
- 自动化自己的表（auto_tasks / auto_runs）与 sqlite_master 的 DDL 同样不可查
  （deliver.headers 的鉴权 token、graph/node_outputs 内嵌的凭据、全部表结构
  都会随 ai_generate 提示词外发给模型厂商）；
- 敏感列即使被 JOIN 或别名带出来，结果里也要抹成 ***；
- 行数、字符数、时长三处限流生效。
"""
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import auto_sql
from vigil.auto_sql import SqlRejected
from vigil.storage import Storage


class AutoSqlTest(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.storage = Storage(self.db_path)
        # 业务表：够 AI 查的东西
        self.storage._execute(
            "CREATE TABLE biz_notes (id INTEGER PRIMARY KEY, title TEXT, body TEXT)")
        for i in range(1, 6):
            self.storage._execute(
                "INSERT INTO biz_notes (id, title, body) VALUES (?, ?, ?)",
                (i, f"笔记{i}", f"内容{i}"))
        # 伪装成业务表、实则带凭据列的表：验证列级抹除
        self.storage._execute(
            "CREATE TABLE biz_conn (id INTEGER PRIMARY KEY, name TEXT, api_key TEXT)")
        self.storage._execute(
            "INSERT INTO biz_conn (id, name, api_key) VALUES (1, 'deepseek', 'sk-secret')")

    def tearDown(self):
        self.storage.close()
        try:
            os.unlink(self.db_path)
        except OSError:
            pass

    # ---------- 只读边界 ----------

    def test_rejects_write_statements(self):
        for sql in ("INSERT INTO biz_notes (title) VALUES ('x')",
                    "UPDATE biz_notes SET title = 'x'",
                    "DELETE FROM biz_notes",
                    "DROP TABLE biz_notes",
                    "ALTER TABLE biz_notes ADD COLUMN x TEXT",
                    "CREATE TABLE t (a TEXT)"):
            with self.assertRaises(SqlRejected, msg=sql):
                auto_sql.validate_readonly(sql)

    def test_rejects_multi_statement_and_pragma(self):
        for sql in ("SELECT 1; DROP TABLE biz_notes",
                    "SELECT 1; SELECT 2",
                    "PRAGMA table_info(biz_notes)"):
            with self.assertRaises(SqlRejected, msg=sql):
                auto_sql.validate_readonly(sql)

    def test_allows_select_and_cte(self):
        self.assertTrue(auto_sql.validate_readonly("SELECT * FROM biz_notes"))
        self.assertTrue(auto_sql.validate_readonly(
            "WITH t AS (SELECT 1 AS a) SELECT a FROM t"))
        # 结尾分号是允许的（单条语句的常规写法）
        auto_sql.validate_readonly("SELECT 1;")

    def test_comment_cannot_smuggle_write(self):
        """注释里藏写关键字也要拦——判定前先剥注释。"""
        with self.assertRaises(SqlRejected):
            auto_sql.validate_readonly("SELECT 1 /* */ ; DELETE FROM biz_notes")

    # ---------- 凭据屏蔽 ----------

    def test_sensitive_tables_hidden_and_blocked(self):
        tables = auto_sql.list_tables(self.db_path)
        self.assertIn("biz_notes", tables)
        for hidden in auto_sql.DENY_TABLES:
            self.assertNotIn(hidden, tables, f"{hidden} 不该出现在表列表里")
        with self.assertRaises(SqlRejected):
            auto_sql.validate_readonly("SELECT * FROM settings")
        with self.assertRaises(SqlRejected):
            auto_sql.describe_table(self.db_path, "settings")

    def test_sensitive_columns_masked_in_result(self):
        result = auto_sql.query(self.db_path, "SELECT * FROM biz_conn")
        self.assertEqual(result["row_count"], 1)
        self.assertEqual(result["rows"][0]["api_key"], "***")
        self.assertEqual(result["rows"][0]["name"], "deepseek")

    def test_auto_task_tables_blocked(self):
        """auto_tasks / auto_runs 整表拒：deliver.headers 通常放鉴权 token，
        graph 里 http_fetch headers / shell_run 命令、node_outputs 的原始产出
        都可能内嵌凭据——查出来就随 ai_generate 提示词发给模型厂商了。
        整表拒而不是列名掩码：`SELECT deliver AS d` 这类取别名能绕过掩码，
        表名出现在语句里则绕不开。"""
        for sql in ("SELECT deliver FROM auto_tasks",
                    "SELECT graph FROM auto_tasks",
                    "SELECT name, deliver FROM auto_tasks",
                    "SELECT node_outputs FROM auto_runs",
                    "SELECT * FROM auto_runs"):
            with self.assertRaises(SqlRejected, msg=sql):
                auto_sql.query(self.db_path, sql)
        with self.assertRaises(SqlRejected):
            auto_sql.describe_table(self.db_path, "auto_tasks")
        tables = auto_sql.list_tables(self.db_path)
        self.assertNotIn("auto_tasks", tables)
        self.assertNotIn("auto_runs", tables)

    def test_sqlite_master_ddl_not_exposed(self):
        """SELECT name, sql FROM sqlite_master 能拿到全部表 DDL（凭据表的列名
        本身就是线索）；只掩码 sql 列会被 `SELECT sql AS ddl` 绕过，所以整表拒。"""
        for sql in ("SELECT name, sql FROM sqlite_master",
                    "SELECT sql FROM sqlite_master",
                    "SELECT sql AS ddl FROM sqlite_master",
                    "SELECT * FROM sqlite_master"):
            with self.assertRaises(SqlRejected, msg=sql):
                auto_sql.query(self.db_path, sql)

    # ---------- 正常查询与限流 ----------

    def test_query_returns_rows(self):
        result = auto_sql.query(self.db_path,
                                "SELECT id, title FROM biz_notes ORDER BY id")
        self.assertEqual(result["columns"], ["id", "title"])
        self.assertEqual(result["row_count"], 5)
        self.assertFalse(result["truncated"])
        self.assertEqual(result["rows"][0]["title"], "笔记1")

    def test_row_limit_truncates(self):
        result = auto_sql.query(self.db_path,
                                "SELECT * FROM biz_notes ORDER BY id", max_rows=2)
        self.assertEqual(result["row_count"], 2)
        self.assertTrue(result["truncated"])

    def test_bad_sql_raises_rejected(self):
        with self.assertRaises(SqlRejected):
            auto_sql.query(self.db_path, "SELECT * FROM no_such_table")

    def test_describe_table_guards_identifier(self):
        info = auto_sql.describe_table(self.db_path, "biz_notes")
        self.assertEqual([c["name"] for c in info["columns"]],
                         ["id", "title", "body"])
        for bad in ("biz_notes; DROP TABLE x", "no_such_table", "../etc"):
            with self.assertRaises(SqlRejected, msg=bad):
                auto_sql.describe_table(self.db_path, bad)

    def test_write_physically_blocked(self):
        """绕过语法校验也没用：只读连接本身写不进去。"""
        conn = auto_sql.connect_readonly(self.db_path)
        try:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("INSERT INTO biz_notes (title) VALUES ('x')")
        finally:
            conn.close()
        result = auto_sql.query(self.db_path, "SELECT COUNT(*) AS n FROM biz_notes")
        self.assertEqual(result["rows"][0]["n"], 5)


if __name__ == "__main__":
    unittest.main()
