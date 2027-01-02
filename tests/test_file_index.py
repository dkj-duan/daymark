"""文件索引的契约：扫描 / 增量 / 排除 / 查询语法 / 单飞 / 接口接线。

索引是「搜索找得到」的根：重复扫描不许产生写放大（增量按 size+mtime 比对）、
删改后的陈旧行必须被下一轮清除、查询语法解析错误要报出来而不是当普通词吞掉。
扫描中途停止/异常也不许拿不完整的 seen 集合去清行——那会把没遍历到的、
仍存在的文件整批删出索引（P1：点「停止扫描」后搜索结果大面积消失）。
"""
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import file_index as FI
from vigil.api import Api, ApiError
from vigil.storage import Storage
from vigil.web_streams import FileStreamsMixin


def _write(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


class ScanBase(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self):
        self.storage.close()
        self._tmp.cleanup()

    def _scan(self, **kw):
        self.assertTrue(FI.try_begin_scan())
        try:
            return FI.scan(self.storage, [self.root], **kw)
        finally:
            FI.end_scan()


class ScanTest(ScanBase):
    def test_scan_and_incremental(self):
        _write(os.path.join(self.root, "docs", "报告.md"), "hello world")
        _write(os.path.join(self.root, "a.txt"), "aaa")
        stats = self._scan()
        self.assertEqual(stats["scanned"], 3)      # docs 目录 + 2 个文件
        self.assertEqual(stats["updated"], 3)
        self.assertEqual(self.storage.file_index_count(), 3)

        stats = self._scan()                       # 无变化：零写入、零删除
        self.assertEqual(stats["updated"], 0)
        self.assertEqual(stats["removed"], 0)

        _write(os.path.join(self.root, "a.txt"), "aaaaa")
        self.assertEqual(self._scan()["updated"], 1)

        os.remove(os.path.join(self.root, "a.txt"))
        stats = self._scan()
        self.assertEqual(stats["removed"], 1)
        self.assertEqual(self.storage.file_index_count(), 2)

    def test_incremental_lookup_is_bounded(self):
        for i in range(7):
            _write(os.path.join(self.root, f"file-{i}.txt"))
        self._scan()
        with mock.patch.object(FI, "BATCH_TOUCH", 3), \
                mock.patch.object(self.storage, "file_index_stat_map",
                                  wraps=self.storage.file_index_stat_map) as lookup:
            stats = self._scan()
        self.assertEqual([len(call.args[1]) for call in lookup.call_args_list], [3, 3, 1])
        self.assertEqual((stats["scanned"], stats["updated"], stats["removed"]), (7, 0, 0))

    def test_excludes_default_and_custom(self):
        _write(os.path.join(self.root, "node_modules", "x.js"), "x")
        # 整盘索引的兜底排除：系统/缓存区（AppData、Temp）与依赖目录
        _write(os.path.join(self.root, "AppData", "Roaming", "c.json"), "c")
        _write(os.path.join(self.root, "Temp", "t.tmp"), "t")
        _write(os.path.join(self.root, "keep", "y.txt"), "y")
        _write(os.path.join(self.root, "skipme", "z.txt"), "z")
        self._scan(custom_excludes=["skipme"])
        names = {r["name"] for r in self.storage.file_index_query("", [], 100)}
        self.assertEqual(names, {"keep", "y.txt"})

    def test_missing_root_reported(self):
        wrong = FI.scan(self.storage, [os.path.join(self.root, "nope")])
        self.assertTrue(any("不存在" in e for e in wrong["errors"]))

    def test_single_flight(self):
        self.assertTrue(FI.try_begin_scan())
        try:
            self.assertTrue(FI.scan_active())
            self.assertFalse(FI.try_begin_scan())
        finally:
            FI.end_scan()
        self.assertFalse(FI.scan_active())

    def test_fts_rows_use_rowid_mapping(self):
        """FTS 行必须以 rowid = file_index.id 关联，增删后零残留。

        回归锁：v2 按 path_key 关联（fts5 对 UNINDEXED 列无索引，按 path_key
        删是逐条全表线性扫描，整盘建索每批 800 条要持锁数秒）；v3 起 FTS 表
        连 path_key 列都没有——哪天 FTS 再带 path_key 列、或两边行号对不上，
        这条先红。
        索引三表在独立库（FileIndexStore），直接查它的连接。
        """
        f = _write(os.path.join(self.root, "a.txt"), "hello")
        self._scan()
        store = self.storage._index_store()
        with store._lock:
            cols = [r[1] for r in store._db.execute("PRAGMA table_info(file_fts)")]
            self.assertNotIn("path_key", cols)      # FTS 不带 path_key 列（v3）
            pairs = store._db.execute(
                "SELECT f.rowid AS rid, i.id AS iid FROM file_fts f"
                " JOIN file_index i ON i.id = f.rowid").fetchall()
        self.assertTrue(pairs)
        self.assertTrue(all(p["rid"] == p["iid"] for p in pairs))

        _write(f, "hello world, changed")
        self._scan()                                    # 更新后：rowid 不变、无重复行
        with store._lock:
            n_fts = store._db.execute(
                "SELECT COUNT(*) AS n FROM file_fts").fetchone()["n"]
            n_idx = store._db.execute(
                "SELECT COUNT(*) AS n FROM file_index").fetchone()["n"]
        self.assertEqual(n_fts, n_idx)

        FI.drop_paths(self.storage, [f])                # 删除后 FTS 无残留
        with store._lock:
            leftover = store._db.execute(
                "SELECT COUNT(*) AS n FROM file_fts").fetchone()["n"]
        self.assertEqual(leftover, 0)

    def test_reindex_and_drop_paths(self):
        f = _write(os.path.join(self.root, "a.txt"), "x")
        self._scan()
        # 改名（复制+删源）后热更新：新路径进索引、旧路径删掉
        new = os.path.join(self.root, "b.txt")
        os.replace(f, new)
        FI.reindex_paths(self.storage, [self.root], [new])
        FI.drop_paths(self.storage, [f])
        names = {r["name"] for r in self.storage.file_index_query("", [], 100)}
        self.assertEqual(names, {"b.txt"})
        # 不在任何索引根下的路径不产生孤儿行
        with tempfile.TemporaryDirectory() as outside:
            _write(os.path.join(outside, "x.txt"), "x")
            FI.reindex_paths(self.storage, [self.root], [os.path.join(outside, "x.txt")])
        self.assertEqual(self.storage.file_index_count(), 1)


class ScanStopSafetyTest(ScanBase):
    """中断/异常不许拿不完整的 seen 集合去删行（P1 数据丢失回归锁）。

    file_index_scan_finish 的语义是「本轮 seen 里没有 = 磁盘上已删除」——
    中断时 seen 只有半棵树，finish 会把没遍历到的、仍存在的文件整批从索引里
    删掉（2026-10 实测复现：33 个文件的目录停在第 3 次目录边界后 removed=20，
    用户点「停止扫描」后搜索结果大面积消失，要等下一轮完整扫描才恢复）。
    中断只落已扫到的行 + stats 留痕，未见行留给下一轮完整扫描清理；完整走完
    才清陈旧行——修复不许把清理能力也修没了。
    """

    def _tree(self):
        # 单链目录树：每层只有一个子目录，DFS 顺序唯一 →「停在第几次目录
        # 边界」确定（root → lvl1 → lvl2 → lvl3），断言不依赖 scandir 条目顺序
        _write(os.path.join(self.root, "lvl1", "f1.txt"), "x")
        _write(os.path.join(self.root, "lvl1", "lvl2", "f2.txt"), "x")
        _write(os.path.join(self.root, "lvl1", "lvl2", "lvl3", "f3.txt"), "x")

    def _rows(self):
        return {r["name"]: r for r in self.storage.file_index_query("", [], 50)}

    @staticmethod
    def _stop_after(dir_boundaries):
        """按 api 停止入口的同一语义造 should_stop：粘性标志，置位后不翻回
        （api/files.py 是 _index_state["stop"] = True 一路到收尾）。"""
        state = {"stop": False, "n": 0}

        def should_stop():
            state["n"] += 1
            if state["n"] > dir_boundaries:
                state["stop"] = True
            return state["stop"]

        return should_stop

    def test_stop_mid_scan_keeps_unvisited_rows(self):
        self._tree()
        self._scan()                                  # 先建满索引：3 目录 + 3 文件
        self.assertEqual(self.storage.file_index_count(), 6)
        _write(os.path.join(self.root, "lvl1", "f1.txt"), "changed-content")
        # 第 3 次目录边界停：只走完 root、lvl1，lvl2/lvl3 与 f2/f3 没遍历到
        stats = self._scan(should_stop=self._stop_after(2))
        self.assertEqual(stats["scanned"], 3)         # lvl1 + f1.txt + lvl2
        self.assertEqual(stats["removed"], 0)         # 中断这一轮一个都不许删
        self.assertEqual(self.storage.file_index_count(), 6)
        rows = self._rows()
        self.assertEqual(set(rows), {"lvl1", "f1.txt", "lvl2",
                                    "f2.txt", "lvl3", "f3.txt"})
        # 已扫到的行照常更新：f1.txt 的新大小已落库
        self.assertEqual(stats["updated"], 1)
        self.assertEqual(rows["f1.txt"]["size"], len("changed-content"))
        # 未遍历文件的索引行仍在（修复前这里是凭空消失的 4 行）
        self.assertIn("f2.txt", rows)
        self.assertIn("f3.txt", rows)

    def test_full_scan_still_cleans_stale_rows(self):
        self._tree()
        self._scan()
        os.remove(os.path.join(self.root, "lvl1", "f1.txt"))
        os.remove(os.path.join(self.root, "lvl1", "lvl2", "lvl3", "f3.txt"))
        stats = self._scan()
        self.assertFalse(stats["aborted"])
        self.assertEqual(stats["removed"], 2)
        self.assertEqual(set(self._rows()),
                         {"lvl1", "lvl2", "f2.txt", "lvl3"})

    def test_abort_trace_recorded_in_stats(self):
        """中断留痕走真实入口（FI.scan 的返回 stats），不许静默收尾。"""
        self._tree()
        self._scan()
        _write(os.path.join(self.root, "lvl1", "f1.txt"), "changed-content")
        stats = self._scan(should_stop=self._stop_after(2))
        self.assertTrue(stats["aborted"])     # 本轮跳过了陈旧行清理
        self.assertTrue(stats["stopped"])     # api 靠它把 phase 置成 "stopped"
        self.assertEqual(stats["removed"], 0)
        stats2 = self._scan()                 # 完整扫完不留痕
        self.assertFalse(stats2["aborted"])
        self.assertFalse(stats2["stopped"])

    def test_stop_inside_large_directory(self):
        """大目录内部也要能及时停：目录边界之外，每 STOP_CHECK_EVERY 条再查一次。

        只按目录边界查停止时，一个十万级条目的目录要整棵走完才响应，
        用户点「停止」看到进度继续涨，体感就是「根本没停」（2026-10 反馈）。
        """
        total = FI.STOP_CHECK_EVERY * 3
        for i in range(total):
            _write(os.path.join(self.root, f"f{i:04}.txt"), "x")
        calls = {"n": 0}

        def should_stop():
            calls["n"] += 1
            return calls["n"] >= 2     # 第 1 次是目录边界；第 2 次在目录内 pos=200

        stats = self._scan(should_stop=should_stop)
        self.assertTrue(stats["stopped"])
        self.assertTrue(stats["aborted"])
        self.assertLess(stats["scanned"], total)
        self.assertLessEqual(stats["scanned"], FI.STOP_CHECK_EVERY)

    def test_exception_mid_scan_never_cleans_stale(self):
        """中途抛异常同样不许拿不完整的 seen 去清行（异常直接抛出、走不到收尾
        的 finish）。锁住的是「安全方向」：哪天收尾被改成 try/finally 里顺手
        finish，没走到的活文件就会被批量删掉（本类 docstring 的 P1）。"""
        self._tree()
        self._scan()
        real_changed = FI._is_changed
        calls = {"n": 0}

        def boom(*a, **k):
            calls["n"] += 1
            if calls["n"] >= 2:               # 第 2 个条目处炸：seen 已不完整
                raise RuntimeError("模拟扫描中途失败")
            return real_changed(*a, **k)

        with mock.patch.object(FI, "_is_changed", boom), \
                mock.patch.object(self.storage, "file_index_scan_finish") as fin:
            with self.assertRaises(RuntimeError):
                self._scan()
        fin.assert_not_called()
        self.assertEqual(self.storage.file_index_count(), 6)   # 行都还在
        store = self.storage._index_store()
        self.assertIsNone(store._db.execute(
            "SELECT 1 FROM sqlite_temp_master WHERE name = 'file_scan_seen'").fetchone())
        self.assertFalse(self._scan()["aborted"])


class QueryParseTest(unittest.TestCase):
    def test_tokens_and_filters(self):
        p = FI.parse_query("报告 ext:pdf,doc size:>10M mtime:>2026-01-01 path:下载")
        self.assertEqual(p["tokens"], ["报告"])
        self.assertEqual(p["exts"], ["pdf", "doc"])
        self.assertEqual(p["size_min"], 10 * 1024 ** 2)
        self.assertGreater(p["mtime_min"], 0)
        self.assertEqual(p["path_like"], "下载")
        self.assertEqual(p["errors"], [])

    def test_bad_values_reported_not_swallowed(self):
        p = FI.parse_query("size:abc mtime:2026/01/01")
        self.assertEqual(len(p["errors"]), 2)
        self.assertEqual(p["tokens"], [])

    def test_unknown_prefix_treated_as_name(self):
        p = FI.parse_query("http://example.com")
        self.assertIn("http://example.com", p["tokens"])


class SearchTest(ScanBase):
    def setUp(self):
        super().setUp()
        _write(os.path.join(self.root, "项目", "季度报告.md"), "内容")
        _write(os.path.join(self.root, "项目", "notes.txt"), "n")
        _write(os.path.join(self.root, "misc", "big.bin"), "b" * 4000)
        self._scan()

    def _names(self, q):
        return {r["name"] for r in FI.search(self.storage, q)["results"]}

    def test_name_token(self):
        self.assertEqual(self._names("报告"), {"季度报告.md"})

    def test_ext_filter(self):
        self.assertEqual(self._names("ext:md"), {"季度报告.md"})
        self.assertEqual(self._names("ext:txt,bin") & {"notes.txt", "big.bin"},
                         {"notes.txt", "big.bin"})

    def test_size_filter(self):
        self.assertIn("big.bin", self._names("size:>1000"))
        self.assertNotIn("notes.txt", self._names("size:>1000"))

    def test_path_filter(self):
        names = self._names("path:项目")
        # 目录本身也带「项目」路径，搜索口径目录文件都返回（与资源管理器一致）
        self.assertEqual(names, {"季度报告.md", "notes.txt", "项目"})

    def test_multi_token_and(self):
        self.assertEqual(self._names("季度 md"), {"季度报告.md"})
        self.assertEqual(self._names("季度 txt"), set())

    def test_punctuation_falls_back_to_like(self):
        self.assertEqual(self._names("季度报告.md"), {"季度报告.md"})

    def test_pinyin_optional(self):
        if not FI.pinyin_available():
            self.skipTest("未安装 pypinyin，拼音搜索按设计降级")
        self.assertEqual(self._names("jdbg"), {"季度报告.md"})
        self.assertEqual(self._names("jidubaogao"), {"季度报告.md"})

    def test_pinyin_backfill_after_install(self):
        """先按「没装 pypinyin」扫一遍（拼音列为空），再按装上后的口径重扫：
        中文名行必须自愈补写拼音——否则装包前建的旧索引永远搜不到拼音
        （增量扫描平时跳过未变行，不做这个补写就永远补不上）。"""
        storage2 = Storage(":memory:")

        def _scan2():
            self.assertTrue(FI.try_begin_scan())
            try:
                return FI.scan(storage2, [self.root])
            finally:
                FI.end_scan()

        with mock.patch.object(FI, "pinyin_available", return_value=False), \
                mock.patch.object(FI, "_pinyin_columns", return_value=("", "")):
            _scan2()
        self.assertEqual(
            {r["name"] for r in FI.search(storage2, "jdbg")["results"]}, set())
        if not FI.pinyin_available():
            storage2.close()
            self.skipTest("未安装 pypinyin，自愈回填按设计降级")
        stats = _scan2()
        self.assertGreaterEqual(stats["updated"], 1)   # 只有汉字名行被补写
        self.assertEqual(
            {r["name"] for r in FI.search(storage2, "jdbg")["results"]},
            {"季度报告.md"})
        storage2.close()


class ContentSearchTest(ScanBase):
    def setUp(self):
        super().setUp()
        _write(os.path.join(self.root, "a.txt"), "预算方案：明年营销预算 120 万")
        _write(os.path.join(self.root, "b.txt"), "与花销无关的杂记")
        self.assertTrue(FI.try_begin_scan())
        try:
            FI.scan(self.storage, [self.root], content_roots=[self.root])
        finally:
            FI.end_scan()

    def _names(self, q):
        return {r["name"] for r in FI.search(self.storage, q)["results"]}

    def test_content_token_matches_body(self):
        self.assertEqual(self._names("内容:预算"), {"a.txt"})

    def test_content_combined_with_ext(self):
        self.assertEqual(self._names("内容:预算 ext:md"), set())
        self.assertEqual(self._names("内容:预算 ext:txt"), {"a.txt"})

    def test_content_not_confused_with_name(self):
        # 名称里没有「预算」，不带 内容: 前缀就搜不到——正文只在内容通道命中
        self.assertEqual(self._names("预算"), set())

    def test_content_word_prefix_and_cjk_substring_semantics(self):
        """正文检索 = ASCII 词/前缀 + CJK 子串（正文分词改词级后的锁定口径）。

        动机：逐字短语会把超热单字母当位置锚（`内容:import` 的 MATCH 在
        932MB 真库语料上 1.2s），词级后毫秒。副作用是 ASCII 中段子串不再
        命中（`内容:mport` 不中 import）——这个取舍在此钉死，改语义先改这里。"""
        _write(os.path.join(self.root, "code.py"), "import os  # TODO: 导入模块")
        self.assertTrue(FI.try_begin_scan())
        try:
            FI.scan(self.storage, [self.root], content_roots=[self.root])
        finally:
            FI.end_scan()
        self.assertEqual(self._names("内容:import"), {"code.py"})   # 整词
        self.assertEqual(self._names("内容:impor"), {"code.py"})    # 前缀（边打边搜）
        self.assertEqual(self._names("内容:IMPORT"), {"code.py"})   # 大小写折叠
        self.assertEqual(self._names("内容:mport"), set())          # 中段子串：词级语义下不再命中
        self.assertEqual(self._names("内容:导入"), {"code.py"})     # CJK 子串保留
        self.assertEqual(self._names("内容:入模"), {"code.py"})     # CJK 中段子串同样保留

    def test_content_backfill_after_toggle(self):
        """先无内容口径扫一遍，再开内容重扫：既有行要补上正文（不漏）。

        v3 起正文在 FTS、主表只有 has_content 标记——回填判定与「正文可搜」
        两件事都必须跟着翻转（老实现看 content 原文列是否非空）。"""
        storage2 = Storage(":memory:")

        def _scan2(content):
            self.assertTrue(FI.try_begin_scan())
            try:
                return FI.scan(storage2, [self.root],
                               content_roots=[self.root] if content else [])
            finally:
                FI.end_scan()

        def _flag():
            row = storage2._index_store()._db.execute(
                "SELECT has_content FROM file_index WHERE name = 'a.txt'"
            ).fetchone()
            return int(row["has_content"]) if row else -1

        _scan2(False)
        self.assertEqual(_flag(), 0)
        self.assertEqual(
            {r["name"] for r in FI.search(storage2, "内容:预算")["results"]}, set())
        stats = _scan2(True)
        self.assertGreaterEqual(stats["updated"], 1)   # 只有内容要补的行被重写
        self.assertEqual(_flag(), 1)
        self.assertEqual(
            {r["name"] for r in FI.search(storage2, "内容:预算")["results"]},
            {"a.txt"})
        storage2.close()

    def test_incremental_keeps_content_for_changed_file(self):
        """开了内容口径的增量扫描：改动文件的正文必须还在（洗掉即回归）。

        回归锁（2026-10）：调度器增量曾不传内容口径（scan 默认不摄取正文），
        改动文件重写时正文被写空、FTS 行删了不补——设置开着内容索引却持续
        失效。这里用「两轮都按配置开」的口径锁住正确行为。"""
        a = os.path.join(self.root, "a.txt")
        _write(a, "预算方案 v1")
        self.assertTrue(FI.try_begin_scan())
        try:
            FI.scan(self.storage, [self.root], content_roots=[self.root])
        finally:
            FI.end_scan()
        _write(a, "预算方案 v2 已修订")
        self.assertTrue(FI.try_begin_scan())
        try:
            FI.scan(self.storage, [self.root], content_roots=[self.root])
        finally:
            FI.end_scan()
        self.assertEqual(
            {r["name"] for r in FI.search(self.storage, "内容:已修订")["results"]},
            {"a.txt"})
        self.assertEqual(
            {r["name"] for r in FI.search(self.storage, "内容:v1")["results"]}, set())


class DirSizeTest(unittest.TestCase):
    def test_breakdown_aggregates_subtree(self):
        rows = [
            (r"C:\p\docs\a.txt", 100, 0),
            (r"C:\p\docs\deep\b.txt", 200, 0),
            (r"C:\p\docs", 0, 1),
            (r"C:\p\media", 0, 1),
            (r"C:\p\root.txt", 50, 0),
        ]
        out = FI.dir_size_breakdown(rows, r"C:\p")
        by = {i["name"]: i for i in out["items"]}
        self.assertEqual(by["docs"]["size"], 300)     # 递归并入
        self.assertEqual(by["docs"]["files"], 2)
        self.assertTrue(by["docs"]["is_dir"])
        self.assertEqual(by["root.txt"]["size"], 50)
        self.assertEqual(by["media"]["files"], 0)
        self.assertEqual(out["total"], 350)


class DupeScanTest(unittest.TestCase):
    def test_finds_and_groups(self):
        from vigil.tools import file_manager as FM
        with tempfile.TemporaryDirectory() as d:
            blob = "same-content-" * 4000            # > 16KB
            os.makedirs(os.path.join(d, "sub"))
            for rel in ("a.bin", "sub/b.bin", "c.bin"):
                with open(os.path.join(d, rel), "w", encoding="utf-8") as f:
                    f.write(blob + rel)              # c.bin 不同内容（后缀区分）
            # a 与 b 完全一致：重写让内容相同
            with open(os.path.join(d, "sub", "b.bin"), "w", encoding="utf-8") as f:
                f.write(blob + "a.bin")
            out = FM.scan_duplicates(d, excludes=["node_modules"], min_size=1024)
        self.assertEqual(out["group_total"], 1)
        group = out["groups"][0]
        self.assertEqual(len(group["paths"]), 2)
        self.assertGreater(out["wasted"], 0)

    def test_groups_capped_with_total_kept(self):
        """整盘查重动辄上万组：只下发头部（MAX_DUPE_GROUPS），总数照报——
        前端全量渲染会拖死滚动（2026-10 真实反馈）。"""
        from vigil.tools import file_manager as FM
        with tempfile.TemporaryDirectory() as d:
            for i in range(105):
                for k in (1, 2):
                    with open(os.path.join(d, f"g{i}-{k}.bin"), "w") as f:
                        f.write(f"content-{i}-" * 200)
            out = FM.scan_duplicates(d, min_size=1024)
        self.assertEqual(out["group_total"], 105)
        self.assertEqual(len(out["groups"]), FM.MAX_DUPE_GROUPS)
        self.assertGreater(out["wasted"], 0)

    def test_ignores_small_and_excluded(self):
        from vigil.tools import file_manager as FM
        with tempfile.TemporaryDirectory() as d:
            for rel in ("x.txt", "y.txt", "node_modules/z.txt", "node_modules/w.txt"):
                _write(os.path.join(d, rel), "tiny")
            out = FM.scan_duplicates(d, excludes=["node_modules"], min_size=1024)
        self.assertEqual(out["group_total"], 0)     # 小文件与排除目录都不看

    def test_stop_inside_large_directory(self):
        """查重大目录内部也要能及时停：目录边界之外每 STOP_CHECK_EVERY 条查一次。

        只在目录边界查时，十万级条目的目录要走完才响应，用户点「停止」看到
        计数一直涨，体感就是没停（2026-10 反馈，同索引扫描）。
        """
        from vigil.tools import file_manager as FM
        with tempfile.TemporaryDirectory() as d:
            total = FM.STOP_CHECK_EVERY * 3
            for i in range(total):
                open(os.path.join(d, f"f{i:04}.txt"), "w").close()
            calls = {"n": 0}

            def should_stop():
                calls["n"] += 1
                return calls["n"] >= 2     # 第 1 次目录边界；第 2 次目录内 pos=200

            out = FM.scan_duplicates(d, min_size=1024, should_stop=should_stop)
        self.assertTrue(out["stopped"])
        self.assertLess(out["scanned"], total)
        self.assertLessEqual(out["scanned"], FM.STOP_CHECK_EVERY)

    def test_full_hash_stops_between_chunks(self):
        """全量哈希按 1MB 分块查停止：几 GB 的大文件不能等整份算完才退。"""
        from vigil.tools import file_manager as FM
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "big.bin")
            with open(p, "wb") as f:
                f.write(b"x" * (3 * 1024 * 1024))
            calls = {"n": 0}

            def should_stop():
                calls["n"] += 1
                return calls["n"] >= 2

            self.assertEqual(FM._file_sha1(p, should_stop=should_stop), "")


class AnalysisApiTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.api = Api(self.storage, None, None)
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        _write(os.path.join(self.root, "big.bin"), "b" * 5000)
        _write(os.path.join(self.root, "小.txt"), "s")

    def tearDown(self):
        self.storage.close()
        self._tmp.cleanup()

    def _index(self):
        self.api.handle("POST", "/api/files/index/start", {}, {"roots": [self.root]})
        deadline = time.time() + 15
        while time.time() < deadline:
            _, s = self.api.handle("GET", "/api/files/index/status", {}, {})
            if not s["running"]:
                return
            time.sleep(0.05)
        self.fail("索引未在时限内完成")

    def test_large_and_dirsize(self):
        self._index()
        status, data = self.api.handle("GET", "/api/files/large", {}, {})
        self.assertEqual(status, 200)
        self.assertEqual(data["results"][0]["name"], "big.bin")
        status, data = self.api.handle("POST", "/api/files/dirsize", {},
                                       {"dir": self.root})
        self.assertEqual(status, 200)
        by = {i["name"]: i for i in data["items"]}
        self.assertEqual(by["big.bin"]["size"], 5000)

    def test_dupes_endpoint(self):
        status, _ = self.api.handle("POST", "/api/files/dupes/scan", {},
                                    {"dir": self.root, "min_kb": 1})
        self.assertEqual(status, 200)
        deadline = time.time() + 15
        while time.time() < deadline:
            _, s = self.api.handle("GET", "/api/files/dupes/status", {}, {})
            if not s["running"]:
                break
            time.sleep(0.05)
        self.assertIn(s["phase"], ("done", "error"))
        self.assertEqual(s["phase"], "done")

    def test_index_clear_endpoint(self):
        """删除索引接口：清空行 + 重置 meta + 压缩索引库；扫描进行中 409。"""
        self._index()
        self.assertGreater(self.storage.file_index_count(), 0)
        status, data = self.api.handle("POST", "/api/files/index/clear", {}, {})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        deadline = time.time() + 15
        while time.time() < deadline:
            _, s = self.api.handle("GET", "/api/files/index/status", {}, {})
            if not s["running"]:
                break
            time.sleep(0.05)
        self.assertEqual(s["phase"], "done")
        self.assertEqual(self.storage.file_index_count(), 0)
        meta = self.storage.get_setting("files_index_meta", {}) or {}
        self.assertEqual(int(meta.get("last_at") or 0), 0)
        # 清空后可以立刻重建（单飞锁已释放）
        self._index()
        self.assertGreater(self.storage.file_index_count(), 0)
        # 索引库文件被 VACUUM 后仍存在（文件库场景；:memory: 测试库无文件）
        if os.path.basename(self.storage.path) != ":memory:":
            self.assertTrue(self.storage.file_index_db_size() > 0)


class FileUsageTest(unittest.TestCase):
    def test_touch_and_top(self):
        st = Storage(":memory:")
        try:
            st.file_usage_touch(r"C:\a\1.txt")
            st.file_usage_touch(r"C:\a\2.txt")
            st.file_usage_touch(r"C:\a\1.txt")
            top = st.file_usage_top(10)
            self.assertEqual(top[0]["path"], r"C:\a\1.txt")
            self.assertEqual(top[0]["hits"], 2)          # 重复打开累加
            self.assertEqual(top[1]["path"], r"C:\a\2.txt")
        finally:
            st.close()

    def test_touch_prunes_table(self):
        """表尾顺手裁剪：只留最近 500 条，别无限长。"""
        st = Storage(":memory:")
        try:
            for i in range(510):
                st.file_usage_touch(f"C:\\x\\f{i}.txt")
            self.assertLessEqual(len(st.file_usage_top(600)), 500)
        finally:
            st.close()


class SearchOrderTest(unittest.TestCase):
    """排序口径：命中质量优先于一切（前缀 > 子串），同档再看使用频率。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self):
        self.storage.close()
        self._tmp.cleanup()

    def _scan(self):
        self.assertTrue(FI.try_begin_scan())
        try:
            FI.scan(self.storage, [self.root])
        finally:
            FI.end_scan()

    def _names(self, q):
        return [r["name"] for r in FI.search(self.storage, q)["results"]]

    def test_prefix_beats_substring(self):
        _write(os.path.join(self.root, "report-now.txt"), "x")
        _write(os.path.join(self.root, "old-report.txt"), "x")
        self._scan()
        names = self._names("report")
        self.assertLess(names.index("report-now.txt"), names.index("old-report.txt"))

    def test_usage_tiebreaks_same_rank(self):
        _write(os.path.join(self.root, "r-one.txt"), "x")
        _write(os.path.join(self.root, "r-two.txt"), "x")
        self._scan()
        for _ in range(3):
            self.storage.file_usage_touch(os.path.join(self.root, "r-two.txt"))
        self.assertEqual(self._names("r-")[0], "r-two.txt")

    def test_total_reported(self):
        for i in range(5):
            _write(os.path.join(self.root, f"t{i}.txt"), "x")
        self._scan()
        out = FI.search(self.storage, "t", limit=2)
        self.assertEqual(len(out["results"]), 2)
        self.assertGreaterEqual(out["total"], 5)


class ApiIndexTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.api = Api(self.storage, None, None)
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        _write(os.path.join(self.root, "报告A.md"), "x")

    def tearDown(self):
        self.storage.close()
        self._tmp.cleanup()

    def _wait_done(self, timeout=15):
        deadline = time.time() + timeout
        while time.time() < deadline:
            _, s = self.api.handle("GET", "/api/files/index/status", {}, {})
            if not s["running"]:
                return s
            time.sleep(0.05)
        self.fail("索引未在时限内完成")

    def test_cfg_validation(self):
        status, data = self.api.handle("POST", "/api/files/index/cfg", {},
                                       {"roots": [self.root], "auto_interval_min": 5})
        self.assertEqual(status, 200)
        self.assertEqual(data["auto_interval_min"], 5)
        self.assertEqual(len(data["roots"]), 1)
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/files/index/cfg", {},
                            {"roots": [os.path.join(self.root, "nope")]})

    def test_status_exposes_index_gate_fields(self):
        """status 必须透出体积/预算/需重建这些可见性字段（前端横幅与弹窗靠它们）。"""
        status, data = self.api.handle("GET", "/api/files/index/status", {}, {})
        self.assertEqual(status, 200)
        for key in ("content_roots", "content_budget_mb", "db_size",
                    "content_used_bytes", "content_capped", "needs_rebuild"):
            self.assertIn(key, data)
        self.assertFalse(data["needs_rebuild"])   # 新库不带升级标记

    def test_cfg_saves_content_gate_and_clamps(self):
        """cfg 接新字段并钳制；旧 index_content 字段映射成按根开/关。"""
        status, data = self.api.handle(
            "POST", "/api/files/index/cfg", {},
            {"content_roots": [self.root], "content_budget_mb": 512})
        self.assertEqual(status, 200)
        self.assertEqual(data["content_roots"], [self.root])
        self.assertEqual(data["content_budget_mb"], 512)
        _, data = self.api.handle("POST", "/api/files/index/cfg", {},
                                  {"content_budget_mb": 999999})
        self.assertEqual(data["content_budget_mb"], 65536)      # 上限夹回
        _, data = self.api.handle("POST", "/api/files/index/cfg", {},
                                  {"index_content": False})     # 旧字段兼容
        self.assertEqual(data["content_roots"], [])

    def test_search_empty_then_indexed(self):
        status, data = self.api.handle("GET", "/api/files/search",
                                       {"q": ["报告"]}, {})
        self.assertEqual(status, 200)
        self.assertEqual(data["results"], [])
        status, _ = self.api.handle("POST", "/api/files/index/start", {},
                                    {"roots": [self.root]})
        self.assertEqual(status, 200)
        state = self._wait_done()
        self.assertEqual(state["phase"], "done")
        self.assertGreaterEqual(state["count"], 1)
        status, data = self.api.handle("GET", "/api/files/search",
                                       {"q": ["报告"]}, {})
        self.assertTrue(any("报告A" in r["name"] for r in data["results"]))
        self.assertTrue(all(r["kind"] for r in data["results"]))
        self.assertGreaterEqual(data["total"], 1)
        self.assertTrue(all(r["match"] == "name" for r in data["results"]))

    def test_recent_endpoint(self):
        f = os.path.join(self.root, "报告A.md")
        self.storage.file_usage_touch(f)
        self.storage.file_usage_touch(f)
        status, data = self.api.handle("GET", "/api/files/recent", {}, {})
        self.assertEqual(status, 200)
        self.assertEqual(data["results"][0]["path"], f)
        self.assertEqual(data["results"][0]["hits"], 2)
        self.assertEqual(data["results"][0]["kind"], "markdown")

    def test_empty_root_reports_built_but_empty(self):
        """扫空目录：任务成功但 count=0——last_at 必须落库。

        前端据此区分「从没建过」与「建了但没扫到文件」（真实反馈：选到空目录后
        界面原样重复「还没建立索引」，看起来像什么都没发生）。
        """
        saved = self.storage.get_setting("files", {})
        try:
            with tempfile.TemporaryDirectory() as empty:
                status, _ = self.api.handle("POST", "/api/files/index/start", {},
                                            {"roots": [empty]})
                self.assertEqual(status, 200)
                state = self._wait_done()
                self.assertEqual(state["count"], 0)
                self.assertGreater(state["last_at"], 0)
                self.assertEqual(state["last_stats"]["scanned"], 0)
                self.assertEqual(state["last_error"], "")
        finally:
            self.storage.set_setting("files", saved or {})

    def test_search_registers_index_roots_for_read(self):
        """搜索接口把索引根登记进会话读放行——搜索小窗点开结果不该被 403。

        回归锁：搜索出的文件按定义都在索引根下，但读闸原本只认「文件页浏览过
        的目录」，小窗里点结果/定位会弹「路径未放行」（2026-10 真实反馈）。
        """
        status, _ = self.api.handle("POST", "/api/files/index/start", {},
                                    {"roots": [self.root]})
        self.assertEqual(status, 200)
        self._wait_done()
        f = os.path.join(self.root, "报告A.md")
        with FileStreamsMixin._fm_dirs_lock:
            FileStreamsMixin._fm_dirs.clear()   # 模拟：主界面没浏览过这个目录
        try:
            self.assertFalse(FileStreamsMixin.fm_dir_allowed(f))
            status, _ = self.api.handle("GET", "/api/files/search",
                                        {"q": ["报告"]}, {})
            self.assertEqual(status, 200)
            self.assertTrue(FileStreamsMixin.fm_dir_allowed(f))
        finally:
            with FileStreamsMixin._fm_dirs_lock:
                FileStreamsMixin._fm_dirs.clear()

    def test_start_without_roots_rejected(self):
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/files/index/start", {}, {})


class SeparateStoreTest(unittest.TestCase):
    """索引独立库（file_index.db）契约：索引与主库解耦、老库迁移、分块收尾。

    回归锁：索引维护（百万行 + 内容 FTS 数 GB）曾把主库全局锁按住 53 秒，
    截图/剪贴板/页面轮询全部排队（2026-10-16 真库实测）。三表一旦被搬回
    主库、或收尾改回反连接全表扫，这里的任何一条都会红。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmp.name, "vigil.db")
        self.storage = Storage(self.db_path)
        self.root = os.path.join(self._tmp.name, "root")
        os.makedirs(self.root)

    def tearDown(self):
        self.storage.close()
        self._tmp.cleanup()

    def _scan(self, **kw):
        self.assertTrue(FI.try_begin_scan())
        try:
            return FI.scan(self.storage, [self.root], **kw)
        finally:
            FI.end_scan()

    def test_index_lives_in_own_db_file(self):
        _write(os.path.join(self.root, "a.txt"), "x")
        self._scan()
        self.assertTrue(os.path.isfile(
            os.path.join(self._tmp.name, "file_index.db")))
        self.assertGreater(self.storage.file_index_count(), 0)
        # 主库里不再有索引三表
        names = {r["name"] for r in self.storage._db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertNotIn("file_index", names)
        self.assertNotIn("file_fts", names)
        self.assertNotIn("file_content_fts", names)
        # file_usage 仍在主库（排序加权的数据源）
        self.assertIn("file_usage", names)

    def test_legacy_main_db_tables_dropped_and_meta_reset(self):
        # 模拟老版本主库：手工建旧表 + 塞一行 + 索引 meta
        with self.storage._lock:
            self.storage._db.executescript(
                "CREATE TABLE file_index (id INTEGER PRIMARY KEY,"
                " path_key TEXT UNIQUE, path TEXT, name TEXT,"
                " dir TEXT DEFAULT '', ext TEXT DEFAULT '', size INTEGER DEFAULT 0,"
                " mtime INTEGER DEFAULT 0, is_dir INTEGER DEFAULT 0,"
                " root TEXT DEFAULT '', py_init TEXT DEFAULT '',"
                " py_full TEXT DEFAULT '', content TEXT DEFAULT '',"
                " updated_at INTEGER DEFAULT 0);"
                "INSERT INTO file_index (path_key, path, name)"
                " VALUES ('x', 'X:\\\\x', 'x');")
            self.storage._db.commit()
        self.storage.set_setting("files_index_meta", {"last_at": 123})
        self.storage.close()
        self.storage = Storage(self.db_path)     # 重开：迁移清旧表 + 清 meta
        names = {r["name"] for r in self.storage._db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertNotIn("file_index", names)
        self.assertEqual(self.storage.get_setting("files_index_meta", {}) or {}, {})

    def test_scan_finish_chunked_exact_delete(self):
        # 缩小分块粒度强制走分块路径：删除仍按 id 精确、FTS 零残留
        files = [_write(os.path.join(self.root, f"f{i}.txt"), "x")
                 for i in range(10)]
        self._scan()
        store = self.storage._index_store()
        old_chunk = store.FINISH_CHUNK
        store.FINISH_CHUNK = 3
        try:
            for f in files[:4]:
                os.remove(f)
            stats = self._scan()
        finally:
            store.FINISH_CHUNK = old_chunk
        self.assertEqual(stats["removed"], 4)
        self.assertEqual(self.storage.file_index_count(), 6)
        with store._lock:
            n_fts = store._db.execute(
                "SELECT COUNT(*) AS n FROM file_fts").fetchone()["n"]
        self.assertEqual(n_fts, 6)


class PathRebuildTest(ScanBase):
    """v3 主表不存 path 原文：显示路径由 dir+name 合成，必须逐字节一致。

    盘符一级（dir='d:'）绝不能拼成 d:foo.txt（os.path.join 的经典坑）；
    盘根行（name=''）直接是 dir、不许多出一个反斜杠。"""

    def test_paths_byte_identical_after_rebuild(self):
        deep = _write(os.path.join(self.root, "a b", "中文 目录", "Mixed.报告.md"), "x")
        top = _write(os.path.join(self.root, "top file.TXT"), "y")
        self._scan()
        rows = {r["name"]: r for r in self.storage.file_index_query("", [], 50)}
        self.assertEqual(rows["Mixed.报告.md"]["path"], deep)
        self.assertEqual(rows["top file.TXT"]["path"], top)
        self.assertEqual(rows["a b"]["path"], os.path.join(self.root, "a b"))
        # 目录/文件都带 dir 键（前端与 API 的形状不变）
        self.assertTrue(all("dir" in r for r in rows.values()))

    def test_drive_root_and_depth_one_edges(self):
        self.storage.file_index_upsert_batch([
            (os.path.normcase("d:\\"), "", "d:\\", "", 0, 0, 1, "d:\\", "", "", ""),
            (os.path.normcase("d:\\Mixed.TXT"), "Mixed.TXT", "d:", "",
             0, 0, 0, "d:", "", "", ""),
        ])
        paths = {r["path"] for r in self.storage.file_index_query("", [], 50)}
        self.assertIn("d:\\", paths)                   # name='' 分支：就是 dir
        self.assertIn("d:\\Mixed.TXT", paths)          # 深度 1：'d:' + sep + name


class ReindexContentPolicyTest(ScanBase):
    """热更新（reindex_paths）与 scan 同一份内容口径：按根开关（2026-10 修复：
    以前无条件读正文、设置关着也照读）。"""

    def _names(self):
        return {r["name"] for r in FI.search(self.storage, "内容:预算")["results"]}

    def test_switch_controls_ingest_and_cleanup(self):
        f = _write(os.path.join(self.root, "a.txt"), "预算正文")
        FI.reindex_paths(self.storage, [self.root], [f],
                         content_roots=[self.root])
        self.assertEqual(self._names(), {"a.txt"})
        # 根关掉正文：已索引正文一并清掉（与「下一轮按关的口径扫」保持一致）
        FI.reindex_paths(self.storage, [self.root], [f], content_roots=[])
        self.assertEqual(self._names(), set())


class SchemaMigrationTest(unittest.TestCase):
    """索引库 schema 版本迁移：v2 老库打开即清空重建 + VACUUM 缩盘 +
    主库 meta 转「需重建」标记；对齐版本后重开不再触发。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmp.name, "vigil.db")
        self.index_path = os.path.join(self._tmp.name, "file_index.db")

    def tearDown(self):
        self._tmp.cleanup()

    def _write_legacy_index_db(self):
        """手工搭 v2 结构索引库（path/content/updated_at 列 + 死索引 +
        带 path_key 的 FTS），塞足量行让 VACUUM 的缩盘效果可测。"""
        con = sqlite3.connect(self.index_path)
        con.executescript(
            "CREATE TABLE file_index ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT, path_key TEXT UNIQUE,"
            " path TEXT, name TEXT, dir TEXT DEFAULT '', ext TEXT DEFAULT '',"
            " size INTEGER DEFAULT 0, mtime INTEGER DEFAULT 0,"
            " is_dir INTEGER DEFAULT 0, root TEXT DEFAULT '',"
            " py_init TEXT DEFAULT '', py_full TEXT DEFAULT '',"
            " content TEXT DEFAULT '', updated_at INTEGER DEFAULT 0);"
            "CREATE INDEX idx_file_index_name ON file_index (name);"
            "CREATE VIRTUAL TABLE file_fts USING fts5(path_key UNINDEXED, name,"
            " py_init, py_full, tokenize='unicode61');")
        filler = "x" * 160
        con.executemany(
            "INSERT INTO file_index (path_key, path, name, dir) VALUES (?,?,?,?)",
            [(f"d:\\junk\\{filler}{i}.txt", f"d:\\junk\\{filler}{i}.txt",
              f"{filler}{i}.txt", "d:\\junk") for i in range(3000)])
        con.commit()
        con.close()

    def test_v2_index_db_migrated_to_v3(self):
        self._write_legacy_index_db()
        before = os.path.getsize(self.index_path)
        st = Storage(self.db_path)
        try:
            st.set_setting("files_index_meta", {"last_at": 123})
            st.file_index_count()                       # 触发惰性打开 → 迁移
            store = st._index_store()
            with store._lock:
                cols = [r[1] for r in store._db.execute(
                    "PRAGMA table_info(file_index)")]
                ver = store._db.execute("PRAGMA user_version").fetchone()[0]
                idx = {r[0] for r in store._db.execute(
                    "SELECT name FROM sqlite_master WHERE type='index'"
                    " AND tbl_name='file_index'")}
            self.assertEqual(ver, 3)
            self.assertNotIn("path", cols)
            self.assertNotIn("content", cols)
            self.assertNotIn("updated_at", cols)
            self.assertIn("has_content", cols)
            self.assertNotIn("idx_file_index_name", idx)   # 死索引随迁移消失
            # meta 被门面置为「需重建」标记（升级不许静默）
            self.assertEqual(st.get_setting("files_index_meta", {}) or {},
                             {"schema_upgraded": 1})
            # VACUUM 真正缩了盘（3000 行长路径被清掉）
            self.assertLess(os.path.getsize(self.index_path), before)
            st.set_setting("files_index_meta", {"last_at": 999})
        finally:
            st.close()
        st2 = Storage(self.db_path)                     # 重开：版本已对齐，不再升级
        try:
            st2.file_index_count()
            self.assertFalse(st2._index_store().upgraded)
            meta = st2.get_setting("files_index_meta", {}) or {}
            self.assertEqual(int(meta.get("last_at") or 0), 999)
        finally:
            st2.close()


class FtsCapabilityTest(ScanBase):
    """FTS 能力阶梯：探测不到 contentless 降级存正文；连 FTS5 都没有时
    名称走 LIKE 回落、内容检索显式报错（不静默、不返回全量）。"""

    def _scan_with_content(self, storage):
        self.assertTrue(FI.try_begin_scan())
        try:
            FI.scan(storage, [self.root], content_roots=[self.root])
        finally:
            FI.end_scan()

    def test_l1_plain_fts_still_indexes_content(self):
        with mock.patch("vigil.storage.index_store._probe_fts_mode",
                        return_value=1):
            st = Storage(":memory:")
            try:
                _write(os.path.join(self.root, "预算报告.txt"), "正文里的预算")
                self._scan_with_content(st)
                self.assertEqual(
                    {r["name"] for r in FI.search(st, "内容:预算")["results"]},
                    {"预算报告.txt"})
                self.assertEqual(
                    {r["name"] for r in FI.search(st, "预算")["results"]},
                    {"预算报告.txt"})
                # L1 = 普通 FTS：正文副本落在 fts 自己的 content 表里
                n = st._index_store()._db.execute(
                    "SELECT count(*) FROM file_content_fts_content").fetchone()[0]
                self.assertGreaterEqual(n, 1)
            finally:
                st.close()

    def test_l0_no_fts5_reports_content_unavailable(self):
        with mock.patch("vigil.storage.index_store._probe_fts_mode",
                        return_value=0):
            st = Storage(":memory:")
            try:
                _write(os.path.join(self.root, "预算报告.txt"), "正文里的预算")
                self._scan_with_content(st)
                # 名称照常（LIKE 回落）
                self.assertEqual(
                    {r["name"] for r in FI.search(st, "预算")["results"]},
                    {"预算报告.txt"})
                # 内容检索：空结果 + 明确报错——绝不能把条件丢掉返回全量
                out = FI.search(st, "内容:预算")
                self.assertEqual(out["results"], [])
                self.assertTrue(any("内容检索不可用" in e
                                    for e in out["parsed"]["errors"]))
                # 正文根本没读（FTS5 缺失时不白读 64KB/文件）
                n = st._index_store()._db.execute(
                    "SELECT count(*) FROM file_index WHERE has_content = 1"
                ).fetchone()[0]
                self.assertEqual(n, 0)
            finally:
                st.close()


class PolicyWiringContractTest(unittest.TestCase):
    """文本契约：两处「必须传内容口径 / 不许读 FTS 列值」的接线，漏了就回归。"""

    @staticmethod
    def _read(rel):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            return f.read()

    def test_scheduler_passes_content_policy(self):
        """调度器增量必须把内容口径（按根 + 预算）传给 scan——漏传 = 默认不摄取
        正文 = 改动文件正文被写空、新文件永不回填（2026-10 真实 bug）。"""
        src = self._read(os.path.join("vigil", "scheduler.py"))
        body = src.split("def _files_index_incremental", 1)[1]
        body = body.split("\n    def ", 1)[0]
        self.assertIn("content_roots=", body)
        self.assertIn("content_budget_mb=", body)

    def test_filespage_payload_carries_content_gate(self):
        """设置保存是前端手写 payload：漏字段 = 后端全绿也保存不上（同
        test_settings_payload 的坑）。saveIndexCfg 必须带新字段、不带旧开关。"""
        src = self._read(os.path.join("frontend", "src", "pages", "files", "useFmIndex.js"))
        body = src.split("const saveIndexCfg", 1)[1].split("\n  },", 1)[0]
        self.assertIn("content_roots:", body)
        self.assertIn("content_budget_mb:", body)
        self.assertNotIn("index_content:", body)

    def test_filespage_rail_nav_exits_search_view(self):
        """搜索期间点左栏（位置 / 驱动器 / 书签）必须清空搜索再跳转。

        结果视图优先级高于浏览视图：侧栏必须走 browseTo（先退出搜索）。"""
        src = self._read(os.path.join("frontend", "src", "pages", "FilesPage.jsx"))
        self.assertIn("const browseTo = useCallback", src)
        self.assertIn("onBrowse={browseTo}", src)
        rail = self._read(os.path.join("frontend", "src", "pages", "files", "FmSidebar.jsx"))
        self.assertNotIn("onClick={() => load(", rail)
        self.assertGreaterEqual(rail.count("onBrowse("), 3)

    def test_fts_column_values_never_read(self):
        """contentless FTS 读列值得到的是 None（不报错）——源码里对 FTS 的
        读法只允许 rowid / MATCH，出现按列读（或按 path_key 关联）即红。"""
        src = self._read(os.path.join("vigil", "storage", "index_store.py"))
        for bad in ("path_key FROM file_fts", "path_key FROM file_content_fts",
                    "SELECT body FROM", "fi.content"):
            self.assertNotIn(bad, src, f"FTS 读法越界：{bad}")


class ContentBudgetTest(ScanBase):
    """内容索引预算闸：到顶即停 + 明示 content_capped + 零写放大。

    回写放大防线：预算到顶后 has_content=0 的行不许再被回填判定打回重写
    （否则每轮全量重写一遍，增量扫描的「零写放大全家桶」直接破功）。"""

    def _scan(self, **kw):
        self.assertTrue(FI.try_begin_scan())
        try:
            return FI.scan(self.storage, [self.root], **kw)
        finally:
            FI.end_scan()

    def _flagged_count(self):
        return self.storage._index_store()._db.execute(
            "SELECT count(*) FROM file_index WHERE has_content = 1").fetchone()[0]

    def test_budget_caps_ingest_and_reports(self):
        # 20 个 70KB 文本（摄取截断 64KB/个 = 64K×20 ≈ 1.28MB > 1MB 预算）
        for i in range(20):
            _write(os.path.join(self.root, f"f{i}.txt"), "x" * 70_000)
        stats = self._scan(content_roots=[self.root], content_budget_mb=1)
        self.assertTrue(stats["content_capped"])             # 到顶明示
        self.assertEqual(self._flagged_count(), 16)          # 1MB / 64KB = 16 个
        self.assertGreater(self.storage.file_index_content_bytes(), 0)
        # 零写放大：预算满后的下一轮一行都不重写
        stats2 = self._scan(content_roots=[self.root], content_budget_mb=1)
        self.assertTrue(stats2["content_capped"])
        self.assertEqual(stats2["updated"], 0)
        # 名称索引不受预算影响：20 个都搜得到
        self.assertEqual(
            {r["name"] for r in FI.search(self.storage, "f19")["results"]},
            {"f19.txt"})

    def test_budget_zero_means_unlimited(self):
        for i in range(3):
            _write(os.path.join(self.root, f"u{i}.txt"), "y" * 70_000)
        stats = self._scan(content_roots=[self.root], content_budget_mb=0)
        self.assertFalse(stats["content_capped"])
        self.assertEqual(self._flagged_count(), 3)


class ContentRootsTest(ScanBase):
    """内容索引按根开关：开着的根可搜正文、没开的只有名称；关掉后旧正文要清。"""

    def _names(self, q):
        return {r["name"] for r in FI.search(self.storage, q)["results"]}

    def _scan(self, content_roots):
        self.assertTrue(FI.try_begin_scan())
        try:
            return FI.scan(self.storage, [self.ra, self.rb],
                           content_roots=content_roots)
        finally:
            FI.end_scan()

    def setUp(self):
        super().setUp()
        self.ra = os.path.join(self.root, "ra")
        self.rb = os.path.join(self.root, "rb")
        _write(os.path.join(self.ra, "a.txt"), "正文甲")
        _write(os.path.join(self.rb, "b.txt"), "正文乙")

    def test_isolation_and_shutdown_cleanup(self):
        self._scan([self.ra])
        self.assertEqual(self._names("内容:甲"), {"a.txt"})
        self.assertEqual(self._names("内容:乙"), set())       # rb 未开：无正文
        self.assertEqual(self._names("txt"), {"a.txt", "b.txt"})  # 名称照常
        # 关掉 ra 的正文口径重扫：已有正文被清掉（一次性，之后零写放大）
        stats = self._scan([])
        self.assertGreaterEqual(stats["updated"], 1)
        self.assertEqual(self._names("内容:甲"), set())
        # 清正文只清正文：行还在，名称照常可搜
        self.assertEqual(self._names("txt"), {"a.txt", "b.txt"})
        stats2 = self._scan([])
        self.assertEqual(stats2["updated"], 0)                # 清完不再重写

    def test_root_path_normalization(self):
        # content_roots 写法（大小写/尾分隔符差异）归一后照样对上
        self._scan([self.ra.upper() + "\\"])
        self.assertEqual(self._names("内容:甲"), {"a.txt"})

    def test_drive_root_content_keys(self):
        """盘符根必须归一到 'c:'——与 _scan_root 的 root_norm 同口径。

        回归锁（2026-10 全面验收在真库副本上抓到）：归一若先 rstrip 再
        abspath，`C:\` 会被削成裸 `C:`，而 abspath('C:') 是「盘符相对当前
        目录」语义——真机索引根就是 C:\\ D:\\，键错位 = 内容索引静默全不
        生效（单测当时只用普通临时目录，没拦住）。"""
        class _St:
            @staticmethod
            def file_index_content_available():
                return True

            @staticmethod
            def file_index_content_bytes():
                return 0

        ctx = FI._content_ctx(_St(), ["C:\\", "D:/", "C:"], 0)
        self.assertEqual(ctx["roots"], {"c:", "d:"})


class FilesSettingsViewTest(unittest.TestCase):
    """files 设置视图：老 index_content 一次性派生、预算钳制、新装默认关。"""

    @staticmethod
    def _view(stored):
        from vigil.settings_contract import files_view
        return files_view(stored)

    def test_legacy_index_content_derives_content_roots(self):
        roots = [r"D:\proj"]
        self.assertEqual(self._view({"roots": roots,
                                     "index_content": True})["content_roots"], roots)
        self.assertEqual(self._view({"roots": roots,
                                     "index_content": False})["content_roots"], [])
        v = self._view({"roots": roots, "index_content": True})
        self.assertNotIn("index_content", v)          # 旧键经 view 洗掉，不再回显

    def test_new_install_defaults_content_off(self):
        v = self._view({})
        self.assertEqual(v["content_roots"], [])       # 新装默认只建名称索引
        self.assertEqual(v["content_budget_mb"], 1024)

    def test_budget_clamped(self):
        self.assertEqual(self._view({"content_budget_mb": 999999}
                                    )["content_budget_mb"], 65536)
        self.assertEqual(self._view({"content_budget_mb": -5}
                                    )["content_budget_mb"], 0)   # 负数夹到 0=不限
        self.assertEqual(self._view({"content_budget_mb": "abc"}
                                    )["content_budget_mb"], 1024)


class NameLikeEscapeTest(ScanBase):
    """名称 LIKE 回落的通配符转义必须与 ESCAPE 子句成对（2026-10 存储层审查）：

    只转义不写 ESCAPE 时 `\%` 变成「字面反斜杠 + 通配符」，搜 "100%" 反而
    命不中 "100%.txt"——转义与 ESCAPE 必须同进同出。
    """

    def setUp(self):
        super().setUp()
        _write(os.path.join(self.root, "100%.txt"), "x")
        _write(os.path.join(self.root, "1000.txt"), "x")
        _write(os.path.join(self.root, "a_b.txt"), "x")
        _write(os.path.join(self.root, "axb.txt"), "x")
        self._scan()

    def _names(self, q):
        return {r["name"] for r in FI.search(self.storage, q)["results"]}

    def test_percent_is_literal_not_wildcard(self):
        self.assertEqual(self._names("100%"), {"100%.txt"})
        self.assertEqual(self._names("1000"), {"1000.txt"})   # 普通词不受影响

    def test_underscore_is_literal_not_single_char(self):
        self.assertEqual(self._names("a_b"), {"a_b.txt"})     # 不许命中 axb.txt
        self.assertEqual(self._names("axb"), {"axb.txt"})


if __name__ == "__main__":
    unittest.main()
