"""目录对比测试：临时目录造树，验证分组 / 快路径 / 哈希回退 / 截断。"""
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools import compare  # noqa: E402
from vigil.api import Api, ApiError  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.storage import Storage  # noqa: E402


def _touch(root: str, rel: str, content: bytes, mtime: float | None = None):
    path = os.path.join(root, rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


class DiffDirsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.left = os.path.join(self.tmp.name, "left")
        self.right = os.path.join(self.tmp.name, "right")
        os.makedirs(self.left)
        os.makedirs(self.right)

    def test_identical_trees_by_mtime_fast_path(self):
        # 大文件（> 64KB）+ 相同 mtime：走快路径，不读内容
        blob = os.urandom(70 * 1024)
        _touch(self.left, "big.bin", blob, mtime=1_700_000_000)
        _touch(self.right, "big.bin", blob, mtime=1_700_000_000)
        res = compare.diff_dirs(self.left, self.right)
        self.assertEqual(res["stats"]["same"], 1)
        self.assertEqual(res["stats"]["hash_compared"], 0)

    def test_small_files_always_content_checked(self):
        # 小文件一律哈希：即使 mtime 碰巧相同，内容不同也能抓出来
        _touch(self.left, "a.txt", b"AAAA", mtime=1_000_000)
        _touch(self.right, "a.txt", b"BBBB", mtime=1_000_000)
        res = compare.diff_dirs(self.left, self.right)
        self.assertEqual(res["stats"]["changed_total"], 1)
        self.assertEqual(res["stats"]["hash_compared"], 1)

    def test_same_size_different_content_hashed(self):
        _touch(self.left, "a.txt", b"AAAA")
        _touch(self.right, "a.txt", b"BBBB")
        res = compare.diff_dirs(self.left, self.right)
        self.assertEqual(res["stats"]["changed_total"], 1)
        self.assertEqual(res["changed"][0]["how"], "content")
        self.assertEqual(res["stats"]["hash_compared"], 1)

    def test_same_content_new_mtime_counts_same(self):
        _touch(self.left, "a.txt", b"AAAA", mtime=1_000_000)
        _touch(self.right, "a.txt", b"AAAA", mtime=2_000_000)
        res = compare.diff_dirs(self.left, self.right)
        self.assertEqual(res["stats"]["same"], 1)
        self.assertEqual(res["stats"]["changed_total"], 0)

    def test_size_difference_skips_hash(self):
        _touch(self.left, "a.txt", b"short")
        _touch(self.right, "a.txt", b"much longer content")
        res = compare.diff_dirs(self.left, self.right)
        self.assertEqual(res["changed"][0]["how"], "size")
        self.assertEqual(res["stats"]["hash_compared"], 0)

    def test_only_groups_case_insensitive(self):
        _touch(self.left, "仅左侧.txt", b"x")
        _touch(self.left, "子目录/嵌套.md", b"x")
        _touch(self.right, "OnlyRight.LOG", b"x")
        res = compare.diff_dirs(self.left, self.right)
        self.assertEqual(res["stats"]["left_only_total"], 2)
        self.assertEqual(res["stats"]["right_only_total"], 1)
        self.assertEqual([r["rel"] for r in res["left_only"]],
                         ["仅左侧.txt", "子目录/嵌套.md"])
        self.assertEqual(res["right_only"][0]["rel"], "OnlyRight.LOG")

    def test_case_insensitive_common_file(self):
        _touch(self.left, "README.md", b"# hi")
        _touch(self.right, "readme.MD", b"# hi")
        res = compare.diff_dirs(self.left, self.right)
        self.assertEqual(res["stats"]["same"], 1)

    def test_nested_directories_walked(self):
        _touch(self.left, "src/pkg/main.py", b"print(1)")
        _touch(self.right, "src/pkg/main.py", b"print(1)")
        _touch(self.right, "src/pkg/new.py", b"print(2)")
        res = compare.diff_dirs(self.left, self.right)
        self.assertEqual(res["stats"]["same"], 1)
        self.assertEqual(res["stats"]["right_only_total"], 1)
        self.assertEqual(res["right_only"][0]["rel"], "src/pkg/new.py")

    def test_same_path_rejected_and_missing_dir(self):
        with self.assertRaises(compare.CompareError):
            compare.diff_dirs(self.left, self.left)
        with self.assertRaises(compare.CompareError):
            compare.diff_dirs(self.left, os.path.join(self.tmp.name, "缺"))

    def test_symlink_not_followed(self):
        real = _touch(self.left, "real.txt", b"x")
        try:
            os.symlink(real, os.path.join(self.left, "link.txt"))
        except (OSError, NotImplementedError):
            self.skipTest("本环境不支持符号链接")
        _touch(self.right, "real.txt", b"x")
        res = compare.diff_dirs(self.left, self.right)
        self.assertEqual(res["stats"]["left_only_total"], 0)
        self.assertEqual(res["stats"]["same"], 1)   # link.txt 未被当作文件

    def test_detail_cap_keeps_exact_totals(self):
        # 左侧 5 个独有文件：明细上限不动它，但把上限调小验证截断标记
        for i in range(5):
            _touch(self.left, f"f{i}.txt", b"x")
        orig = compare.DIR_ENTRY_LIMIT
        compare.DIR_ENTRY_LIMIT = 2
        try:
            res = compare.diff_dirs(self.left, self.right)
        finally:
            compare.DIR_ENTRY_LIMIT = orig
        self.assertEqual(len(res["left_only"]), 2)
        self.assertEqual(res["stats"]["left_only_total"], 5)
        self.assertTrue(res["truncated"]["left_only"])


class CompareDirsApiTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def test_endpoint_validation(self):
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/compare/dirs", {}, {"left": "", "right": ""})
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/compare/dirs", {},
                            {"left": "C:\\不存在的目录", "right": "C:\\也不存在"})


class DirTabCountContractTest(unittest.TestCase):
    """前端目录对比：三个页签各自显示自己的总数（契约测试）。

    真实 bug（截图复现）：totalKey 按「当前选中的页签」取，导致三个页签一起显示
    当前页签的数字——chips 明明写着「11 仅在 A / 16 仅在 B」，页签却全是 0，
    看起来就像对比结果算错了。
    """

    @staticmethod
    def _jsx() -> str:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "frontend", "src", "features", "compare", "CompareDirResult.jsx")
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def test_tab_count_follows_its_own_key(self):
        src = self._jsx()
        self.assertIn("s[DIR_TOTAL_KEY[key]]", src,
                      "页签总数必须按该页签自己的 key 取")
        self.assertNotIn("s[totalKey]", src,
                         "三个页签不能共用「当前页签」的总数键")

    def test_total_key_map_covers_all_three_tabs(self):
        src = self._jsx()
        for key, total in (("changed", "changed_total"),
                           ("left_only", "left_only_total"),
                           ("right_only", "right_only_total")):
            self.assertIn(f"{key}: '{total}'", src, f"{key} 缺少总数键映射")


if __name__ == "__main__":
    unittest.main()
