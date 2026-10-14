"""桌面门面拆分回归：run_desktop 引用的名字必须真实可解析。

背景：desktop.py 拆成 runtime/win32/feature_windows/jsapi 后，run_desktop
靠门面 re-export 拿工具函数。漏 import 一个（如 _persist_port）单元测试
全绿、一真启动就 NameError——这里用 AST 静态解析兜住这一类错误。
"""
import ast
import builtins
import unittest
from pathlib import Path

import vigil.desktop


def _module_global_names(tree: ast.Module) -> set:
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Import):
            for a in node.names:
                names.add(a.asname or a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                names.add(a.asname or a.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.add(t.id)
    return names


def _local_names(fn: ast.FunctionDef) -> set:
    """函数内可见的局部名：参数、一切 Store 上下文的名字（赋值/for/推导式/
    with-as/walrus）、except as、lazy import、内嵌 def/class。

    刻意取超集：本测试只抓"Load 了但全函数没有任何来源"的名字——
    正是拆分后漏 re-export 的那一类。
    """
    names = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.arguments):
            for a in (node.posonlyargs + node.args + node.kwonlyargs
                      + [node.vararg, node.kwarg]):
                if a:
                    names.add(a.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.Import):
            for a in node.names:
                names.add(a.asname or a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                names.add(a.asname or a.name)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
    return names


class RunDesktopReferencesTest(unittest.TestCase):
    def test_run_desktop_has_no_undefined_global(self):
        source = Path(vigil.desktop.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        fn = next(n for n in tree.body
                  if isinstance(n, ast.FunctionDef) and n.name == "run_desktop")
        known = (_module_global_names(tree)
                 | _local_names(fn)
                 | set(dir(builtins)))
        loads = {n.id for n in ast.walk(fn)
                 if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        missing = sorted(loads - known)
        self.assertFalse(
            missing,
            f"run_desktop 引用了未定义的全局名：{missing}（拆分后漏 re-export？）")

    def test_facade_reexports_split_names(self):
        """历史导入路径必须继续可用（tests 与根入口都 from vigil.desktop import）。"""
        for name in ("run_desktop", "WebviewFeaturePopup", "MainPanelPopup",
                     "PalettePopup", "_make_js_api_class", "_file_dialog_kind",
                     "SingleInstance", "default_data_dir", "app_base_dir",
                     "free_port", "port_in_use", "can_bind", "_persist_port",
                     "window_hwnd", "_center_xy", "_force_topmost",
                     "_FOCUS_INPUT_JS", "_focus_page_input", "_foreground_hwnd",
                     "_send_ctrl_v", "_restore_focus_and_paste", "_steal_foreground",
                     "tray_icon_image"):
            self.assertTrue(hasattr(vigil.desktop, name),
                            f"vigil.desktop 缺少历史导出名：{name}")


class FileDialogFiltersTest(unittest.TestCase):
    """文件对话框过滤器格式回归。

    pywebview 要求过滤器形如 '描述 (*.a;*.b)'（每项必须 * 开头），格式非法
    会让整个对话框抛 ValueError——FFmpeg 的「浏览」按钮曾因
    'FFmpeg (ffmpeg.exe;ffmpeg)' 这个写法从来就点不出对话框。
    """

    def test_all_file_types_match_pywebview_format(self):
        import re

        import vigil.desktop.jsapi

        source = Path(vigil.desktop.jsapi.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        # 不按 file_types 关键字定位（可能经变量/字典中转），直接扫描模块内
        # 所有形如 "描述 (含 * 的模式串)" 的字符串常量——那就是过滤器
        candidates = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                s = node.value
                if "(" in s and "*." in s and ")" in s and "\n" not in s:
                    candidates.append(s)
        self.assertTrue(candidates, "没有收集到任何过滤器样式的字符串，测试目标可能已变")
        valid = re.compile(r"^([\w ]+)\((\*(?:\.(?:\w+|\*))*(?:;\*(?:\.(?:\w+|\*))*)*)\)$")
        for f in candidates:
            self.assertRegex(f, valid, f"过滤器格式非法（pywebview 会抛 ValueError）：{f}")


if __name__ == "__main__":
    unittest.main()
