"""ModelDownloader 状态机的特征测试：mark_failed 兜底语义。

下载线程的 except 兜底靠 mark_failed 把状态从 downloading 捞出来——
不兜的话 wrapper 在进入 download() 之前抛错（如清单没地址）会让界面
永远停在「正在下载」且没有任何错误出口。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools.model_download import ModelDownloader  # noqa: E402


class MarkFailedTest(unittest.TestCase):

    def test_mark_failed_pulls_state_out_of_downloading(self):
        dl = ModelDownloader("m.onnx", [], label="测试模型")
        dl.mark_started()
        self.assertEqual(dl.state()["status"], "downloading")
        dl.mark_failed("清单里没有可用下载地址")
        st = dl.state()
        self.assertEqual(st["status"], "error")
        self.assertIn("可用下载地址", st["error"])
        self.assertEqual(st["message"], st["error"])

    def test_mark_failed_empty_message_falls_back(self):
        dl = ModelDownloader("m.onnx", [], label="测试模型")
        dl.mark_failed("   ")
        self.assertEqual(dl.state()["error"], "下载失败")

    def test_mark_started_resets_previous_error(self):
        dl = ModelDownloader("m.onnx", [], label="测试模型")
        dl.mark_failed("上一轮失败")
        dl.mark_started()
        st = dl.state()
        self.assertEqual(st["status"], "downloading")
        self.assertEqual(st["error"], "")


if __name__ == "__main__":
    unittest.main()
