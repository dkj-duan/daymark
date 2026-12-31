"""OCR / 截图工具：状态探测与 base64 编解码（不真截图、不真 OCR）。"""
import importlib.util
import os
import sys
import threading
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools import ocr_tools

HAS_PIL = importlib.util.find_spec("PIL") is not None


class SnipSessionTest(unittest.TestCase):
    """连按热键以最后一次为准：旧会话收到 stop，新会话登记为当前。

    历史 bug：全局锁硬互斥，旧遮罩一旦卡在 Win32/Tk 调用里就永久占锁，
    用户再按热键只会得到「截图框选已在进行中」。
    """

    def tearDown(self):
        with ocr_tools._snip_state_lock:
            cur = ocr_tools._snip_current
            ocr_tools._snip_current = None
        if cur is not None:
            cur["done"].set()

    def test_new_session_preempts_previous(self):
        a = ocr_tools._begin_snip_session()
        b = ocr_tools._begin_snip_session()
        self.assertTrue(a["stop"].is_set())
        self.assertFalse(ocr_tools._snip_is_current(a))
        self.assertTrue(ocr_tools._snip_is_current(b))
        self.assertGreater(b["gen"], a["gen"])

    def test_stuck_previous_does_not_block_new_session(self):
        ocr_tools._begin_snip_session()          # done 永不 set，模拟卡死会话
        t0 = time.monotonic()
        b = ocr_tools._begin_snip_session()
        elapsed = time.monotonic() - t0
        self.assertLessEqual(elapsed, ocr_tools.SNIP_PREEMPT_WAIT_SEC + 0.3)
        self.assertTrue(ocr_tools._snip_is_current(b))

    def test_finished_session_clears_current(self):
        session = ocr_tools._begin_snip_session()
        holder = {}
        with unittest.mock.patch.object(ocr_tools.SnipTool, "_snip_overlay",
                                        side_effect=RuntimeError("boom")):
            ocr_tools.SnipTool()._run(holder, threading.Event(), session)
        self.assertIsNone(ocr_tools._snip_current)
        self.assertTrue(session["done"].is_set())
        self.assertEqual(holder["result"], {"ok": False, "cancelled": True})

    def test_api_timeout_requests_overlay_cleanup(self):
        with unittest.mock.patch.object(ocr_tools.threading, 'Thread'):
            result = ocr_tools.SnipTool().show_and_wait(timeout=0)
        self.assertTrue(result['timeout'])
        self.assertTrue(ocr_tools._snip_current['stop'].is_set())


class SnipShutdownRootTest(unittest.TestCase):
    """被顶替的遮罩必须总能拆掉：收尾链抛错不许让 mainloop 空转烧 CPU。

    2026-12 真实反馈：vigil-snip-N 卡在 Tcl_DoOneEvent，进程约 10% CPU，
    屏幕记忆根本没开。根因是 finish 中途抛错后 watch_stop 不再续订、
    root.destroy() 也跑不到。

    **绝不 quit()**：_tkinter 退出旗标是进程级的，会误停其它 Tk 线程。
    """

    def test_destroy_success_is_enough(self):
        root = unittest.mock.Mock()
        ocr_tools._destroy_snip_root(root)
        root.destroy.assert_called_once()
        root.quit.assert_not_called()

    def test_repeated_destroy_does_not_quit(self):
        """finish 已拆过、finally 再拆：TclError 后绝不能 quit。"""
        root = unittest.mock.Mock()
        root.destroy.side_effect = RuntimeError("invalid command name")
        root.winfo_exists.side_effect = RuntimeError("invalid command name")
        ocr_tools._destroy_snip_root(root)
        root.destroy.assert_called_once()
        root.quit.assert_not_called()

    def test_alive_destroy_failure_never_quits(self):
        """窗口仍活着但 destroy 失败：不许 quit，按根路径 "." 拆当前解释器。"""
        root = unittest.mock.Mock()
        root.destroy.side_effect = RuntimeError("boom")
        root.winfo_exists.return_value = True
        ocr_tools._destroy_snip_root(root)
        root.destroy.assert_called_once()
        root.quit.assert_not_called()
        # 根窗 Tcl 路径是 "."；winfo_name() 是 "tk"，按它拆不掉根（Codex 实测）
        root.tk.call.assert_called_once_with("destroy", ".")

    def test_alive_path_clears_python_refs(self):
        """destroy "." 成功后递归清子控件回调，再断引用、清默认根。"""
        root = unittest.mock.Mock()
        root.destroy.side_effect = RuntimeError("boom")
        root.winfo_exists.return_value = True
        child = unittest.mock.Mock()
        grand = unittest.mock.Mock()
        child.children = {"g": grand}
        child._tclCommands = ["child_cmd"]
        grand.children = {}
        grand._tclCommands = ["grand_cmd"]
        root.children = {"c": child}
        root._tclCommands = ["root_cmd"]
        import tkinter as _tk
        old = getattr(_tk, "_default_root", None)
        _tk._default_root = root
        try:
            ocr_tools._destroy_snip_root(root)
            root.tk.call.assert_called_once_with("destroy", ".")
            # 子/孙先删命令再断引用
            child.tk.deletecommand.assert_any_call("child_cmd")
            grand.tk.deletecommand.assert_any_call("grand_cmd")
            root.tk.deletecommand.assert_any_call("root_cmd")
            self.assertEqual(root.children, {})
            self.assertIsNone(root._tclCommands)
            self.assertIsNone(child._tclCommands)
            self.assertIsNone(grand._tclCommands)
            self.assertIsNot(getattr(_tk, "_default_root", None), root)
        finally:
            _tk._default_root = old

    def test_tcl_destroy_failure_keeps_python_refs(self):
        """根窗 Tcl destroy 也失败（窗口仍活着）：不许清 _default_root。"""
        root = unittest.mock.Mock()
        root.destroy.side_effect = RuntimeError("boom")
        root.winfo_exists.return_value = True
        root.tk.call.side_effect = RuntimeError("tcl destroy boom")
        root.children = {"c": object()}
        root._tclCommands = ["root_cmd"]
        import tkinter as _tk
        old = getattr(_tk, "_default_root", None)
        _tk._default_root = root
        try:
            ocr_tools._destroy_snip_root(root)
            self.assertIs(getattr(_tk, "_default_root", None), root)
            self.assertTrue(root.children)
            self.assertEqual(root._tclCommands, ["root_cmd"])
            root.quit.assert_not_called()
        finally:
            _tk._default_root = old

    def test_never_raises_even_if_everything_fails(self):
        root = unittest.mock.Mock()
        root.destroy.side_effect = RuntimeError("destroy boom")
        root.winfo_exists.return_value = True
        root.tk.call.side_effect = RuntimeError("call boom")
        root.children = None
        root._tclCommands = None
        ocr_tools._destroy_snip_root(root)   # 不许向外抛
        root.quit.assert_not_called()

    def test_finish_isolates_steps_before_destroy(self):
        """源码契约：finish 里 destroy 之前的关键步骤要各自兜住异常。"""
        import inspect
        src = inspect.getsource(ocr_tools.SnipTool._snip_overlay)
        block = src[src.index("def finish(res):"):src.index("def on_action")]
        self.assertIn("_destroy_snip_root", block)
        self.assertIn('log.debug("收尾：停止翻译扫光失败"', block)
        self.assertIn('st["panel"] = None', block)

    def test_destroy_helper_never_calls_quit(self):
        """源码契约：_destroy_snip_root 全文不许出现 quit()（进程级旗标）。"""
        import inspect
        src = inspect.getsource(ocr_tools._destroy_snip_root)
        self.assertNotIn(".quit(", src)
        self.assertIn("绝不调用 quit", src)


@unittest.skipUnless(os.name == "nt", "双 Tk 线程回归依赖 Windows 消息泵")
class SnipDualTkThreadTest(unittest.TestCase):
    """子进程里跑双真实 Tk mainloop：收尾只拆目标，且补 Python 侧清理。

    同进程双 Tcl 解释器退出时极易 Tcl_AsyncDelete（0x80000003），整段放子进程。
    Codex 2026-12：quit() 是进程级旗标；destroy "." 后必须清 _default_root 等。
    """

    def test_destroy_failure_exits_only_target_and_cleans_refs(self):
        import subprocess
        import sys
        import textwrap

        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        script = textwrap.dedent(r"""
            import gc, sys, threading, time
            import tkinter as tk
            sys.path.insert(0, sys.argv[1])
            from vigil.tools import ocr_tools

            errors = []
            target_exited = threading.Event()
            other_done = threading.Event()
            other_alive_during_target = {"ok": False}

            def other_loop():
                try:
                    root = tk.Tk()
                    root.withdraw()
                    seen = {"flag": False}

                    def tick():
                        if not target_exited.is_set():
                            seen["flag"] = True
                        if time.time() < other_loop.deadline:
                            root.after(50, tick)
                        else:
                            root.destroy()

                    other_loop.deadline = time.time() + 2.5
                    root.after(50, tick)
                    root.mainloop()
                    other_alive_during_target["ok"] = seen["flag"]
                except Exception as exc:
                    errors.append("other: %s" % exc)
                finally:
                    other_done.set()

            def target_loop():
                try:
                    root = tk.Tk()
                    root.withdraw()
                    real_destroy = root.destroy

                    def boom():
                        raise RuntimeError("injected destroy failure")

                    def fire():
                        root.destroy = boom
                        ocr_tools._destroy_snip_root(root)

                    root.after(150, fire)
                    root.mainloop()
                    target_exited.set()
                    # 不在双线程热路径里 gc.collect/断言引用：
                    # 跨线程 cyclic GC 正是 Tcl_AsyncDelete 的来源（AGENTS）。
                    # Python 侧清理由 SnipShutdownRootTest 的 mock 用例覆盖。
                    root.destroy = real_destroy
                except Exception as exc:
                    errors.append("target: %s" % exc)
                    target_exited.set()

            t_o = threading.Thread(target=other_loop, daemon=True)
            t_t = threading.Thread(target=target_loop, daemon=True)
            t_o.start()
            time.sleep(0.1)
            t_t.start()
            if not target_exited.wait(8):
                errors.append("target mainloop did not exit")
            # 同伴必须在目标退出后仍多活一阵（防「碰巧同时收尾」假绿）
            time.sleep(0.5)
            if other_done.is_set():
                errors.append("other stopped too soon after target")
            elif not other_done.wait(8):
                errors.append("other thread did not finish")
            if not other_alive_during_target["ok"]:
                errors.append("other did not run while target alive")
            t_o.join(timeout=1)
            t_t.join(timeout=1)
            if errors:
                sys.stderr.write("FAIL: " + "; ".join(errors) + "\n")
                sys.stderr.flush()
                import os as _os
                _os._exit(1)
            # 双 Tcl 解释器在正常解释器退出的 cycle GC 里会 Tcl_AsyncDelete
            # （AGENTS 已记：必须在创建线程收干净；进程级 teardown 仍可能踩）。
            # 断言已做完，用 os._exit 跳过 shutdown GC，避免假红。
            import os as _os
            _os._exit(0)
        """)
        proc = subprocess.run(
            [sys.executable, "-c", script, repo],
            capture_output=True, timeout=40, cwd=repo,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        stdout = (proc.stdout or b"").decode("utf-8", "replace")
        stderr = (proc.stderr or b"").decode("utf-8", "replace")
        if proc.returncode != 0:
            self.fail(
                "双 Tk 子进程回归失败 rc=%s\nstdout=%s\nstderr=%s"
                % (proc.returncode, stdout, stderr)
            )


@unittest.skipUnless(os.name == "nt", "真实 Tk 依赖 Windows 消息泵")
class SnipChildBindingCleanupTest(unittest.TestCase):
    """单线程真实 Tk：destroy 失败兜底后，子孙控件的 Tcl 回调已删。

    Codex 2026-12：只清 root 不够，Canvas/Button 的 _tclCommands 会残留。
    """

    def test_child_tcl_commands_removed_after_fallback(self):
        import subprocess
        import sys
        import textwrap

        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        script = textwrap.dedent(r"""
            import sys, tkinter as tk
            sys.path.insert(0, sys.argv[1])
            from vigil.tools import ocr_tools

            root = tk.Tk()
            root.withdraw()
            canvas = tk.Canvas(root)
            btn = tk.Button(canvas, text="x")
            canvas.pack()
            # 让 root.destroy 在子控件阶段失败（Codex 同类注入）
            real_children = root.children
            def boom_destroy():
                raise RuntimeError("injected root destroy failure")
            root.destroy = boom_destroy
            # winfo_exists 仍 True；随后走 tk.call("destroy", ".")
            ocr_tools._destroy_snip_root(root)

            problems = []
            if getattr(tk, "_default_root", None) is root:
                problems.append("_default_root still set")
            if getattr(root, "children", None):
                problems.append("root.children not empty")
            # 子/孙的命令表应已清（对象可能还在 Python 侧）
            if getattr(canvas, "_tclCommands", None):
                problems.append("canvas._tclCommands still set")
            if getattr(btn, "_tclCommands", None):
                problems.append("btn._tclCommands still set")
            # 默认父不应再指向死窗：能读且不是 root
            dr = getattr(tk, "_default_root", None)
            if dr is root:
                problems.append("default root identity")

            if problems:
                sys.stderr.write("FAIL: " + "; ".join(problems) + "\n")
                import os
                os._exit(1)
            import os
            os._exit(0)
        """)
        proc = subprocess.run(
            [sys.executable, "-c", script, repo],
            capture_output=True, timeout=30, cwd=repo,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        stdout = (proc.stdout or b"").decode("utf-8", "replace")
        stderr = (proc.stderr or b"").decode("utf-8", "replace")
        if proc.returncode != 0:
            self.fail(
                "子控件清理子进程失败 rc=%s\nstdout=%s\nstderr=%s"
                % (proc.returncode, stdout, stderr)
            )


class OcrToolsTest(unittest.TestCase):
    def test_status_shape(self):
        d = ocr_tools.ocr_status()
        self.assertIn("available", d)
        self.assertIn("engines", d)

    def test_base64_roundtrip(self):
        png = b"\x89PNG\r\n\x1a\n" + b"x" * 32
        b64 = ocr_tools.png_to_base64(png)
        self.assertEqual(ocr_tools.base64_to_bytes(b64), png)
        self.assertEqual(ocr_tools.base64_to_bytes("data:image/png;base64," + b64), png)

    def test_bad_base64(self):
        with self.assertRaises(ocr_tools.OcrError):
            ocr_tools.base64_to_bytes("!!!not-b64")


@unittest.skipUnless(HAS_PIL, "需要 Pillow")
class RenderAnnotationsTest(unittest.TestCase):
    """标注烙图：矩形描边落在坐标上、裁剪原点平移正确、马赛克区域被像素化。"""

    def _img(self):
        from PIL import Image
        return Image.new("RGB", (100, 100), "white")

    def test_rect_border_rendered(self):
        from vigil.tools.ocr_tools import _render_annotations
        out = _render_annotations(self._img(), [
            {"type": "rect", "x0": 10, "y0": 10, "x1": 50, "y1": 40,
             "color": "#ff0000"}], 0, 0)
        self.assertEqual(out.size, (100, 100))
        px = out.getpixel((11, 25))          # 左描边（宽 3）中点
        self.assertGreater(px[0], 180)       # 偏红
        self.assertLess(px[1], 120)

    def test_origin_offset(self):
        from vigil.tools.ocr_tools import _render_annotations
        base = self._img()
        annot = {"type": "rect", "x0": 10, "y0": 10, "x1": 50, "y1": 40,
                 "color": "#ff0000"}
        out = _render_annotations(base.crop((5, 5, 55, 45)), [annot], 5, 5)
        self.assertEqual(out.size, (50, 40))
        px = out.getpixel((6, 20))           # 屏幕坐标 (11,25) → 裁剪坐标 (6,20)
        self.assertGreater(px[0], 180)

    def test_mosaic_pixelates(self):
        from vigil.tools.ocr_tools import _render_annotations
        img = self._img()
        for x in range(30, 70):
            for y in range(30, 70):
                img.putpixel((x, y), (x * 4 % 256, y * 4 % 256, 128))
        out = _render_annotations(img, [
            {"type": "mosaic", "pts": [(30, 30), (70, 70)],
             "size": 28, "block": 10}], 0, 0)
        # 像素化后细节丢失：区域内至少有一处像素被替换
        changed = any(out.getpixel((x, y)) != img.getpixel((x, y))
                      for x in range(32, 68) for y in range(32, 68))
        self.assertTrue(changed)

    def test_unknown_type_no_crash(self):
        from vigil.tools.ocr_tools import _render_annotations
        out = _render_annotations(self._img(), [{"type": "???", "x0": 0}], 0, 0)
        self.assertEqual(out.size, (100, 100))


class OcrImageNormalizationTest(unittest.TestCase):
    def test_ocr_image_normalizes_line_breaks(self):
        """识别引擎的视觉折行要在返回前合并并断句，面板/接口拿到的是整理稿。"""
        from vigil.tools import ocr_tools
        raw = "模型图片审核的时候删\n除、流程优化\n10-19"
        with unittest.mock.patch.object(ocr_tools, "_ocr_rapidocr",
                                        return_value=raw):
            out = ocr_tools.ocr_image(b"\x89PNG\r\n\x1a\nfake")
        self.assertEqual(out["text"],
                         "模型图片审核的时候删除、流程优化\n10-19")


class SnipOcrResultDeliveryContractTest(unittest.TestCase):
    """无头环境不能直接打开桌面结果窗；检查交付路径，真实时序另跑 Tk 子进程。"""

    def test_fallback_delivers_result_when_overlay_gone(self):
        import inspect
        from vigil.tools import ocr_tools
        src = inspect.getsource(ocr_tools)
        self.assertIn("改为直接开结果窗", src)
        self.assertIn('_open_result_panel(text, err, {', src)
        self.assertIn('"parent": None})', src)
        self.assertIn("_copy_text_clipboard(text)", src)
        self.assertIn('st["ocr_busy"] = False', src)

    def test_result_panel_receives_same_screenshot_as_recognition(self):
        """Tk 截图闭包没有无头窗口测试；锁定截图字节在识别与两条结果窗路径之间的传递。"""
        import inspect
        from vigil.tools import ocr_tools
        src = inspect.getsource(ocr_tools)
        block = src.split("        def do_ocr():", 1)[1].split("        def do_pin():", 1)[0]
        self.assertIn("image = _img_bytes(render_final())", block)
        self.assertIn("ocr_image(image)", block)
        self.assertEqual(block.count('"image": image'), 2)


class SnipWindowPickContractTest(unittest.TestCase):
    """遮罩打开时枚举窗口，悬停高亮、单击截整窗；拖动仍走自由框选。"""

    def test_overlay_uses_window_candidates(self):
        import inspect
        from vigil.tools import ocr_tools
        src = inspect.getsource(ocr_tools)
        self.assertIn("snip_windows.window_candidates", src)
        self.assertIn("update_window_hover", src)
        self.assertIn('("window", win, e.x, e.y)', src)
        self.assertIn('mode[0] == "window"', src)


class SnipMosaicBrushContractTest(unittest.TestCase):
    """马赛克是画笔轨迹而不是矩形：改回去会丢掉涂抹预览与路径命中。"""

    def test_mosaic_uses_path_brush(self):
        import inspect
        from vigil.tools import ocr_tools
        src = inspect.getsource(ocr_tools)
        self.assertIn("def start_mosaic", src)
        self.assertIn("def mosaic_add", src)
        self.assertIn("def mosaic_render", src)
        self.assertIn('"type": "mosaic", "pts"', src)
        self.assertNotIn("pixelate_region", src)


class SnipCanvasColorTest(unittest.TestCase):
    """tkinter 颜色不支持 8 位 #RRGGBBAA——混入即在交互时 TclError 崩回调
    （曾把工具条炸成花屏、吞掉确认按钮）。锁定为源码级禁用。"""

    def test_no_alpha_hex_colors(self):
        import inspect
        import re
        from vigil.tools import ocr_tools
        src = inspect.getsource(ocr_tools)
        bad = re.findall(r'["\']#[0-9a-fA-F]{8}["\']', src)
        self.assertEqual(bad, [], f"tk 颜色不允许 8 位 alpha：{bad}")


class SnipPhotoImageMasterTest(unittest.TestCase):
    """PhotoImage 不传 master 会绑到 tkinter 跨线程全局 _default_root：
    钉图窗口活着时再截图，图片挂到钉图解释器上，create_image 直接
    "image doesn't exist"。锁定为必须显式 master=。"""

    def test_photomaster_always_explicit(self):
        import inspect
        import re
        from vigil.tools import ocr_tools
        src = inspect.getsource(ocr_tools)
        for m in re.finditer(r"ImageTk\.PhotoImage\(([^)]*)\)", src, re.S):
            self.assertIn("master=", m.group(1),
                          f"PhotoImage 缺 master={m.group(0)}")


class SnipOcrPanelMultiMonitorTest(unittest.TestCase):
    """识别结果浮窗（show_ocr_panel）定位必须带虚拟屏原点 (vx,vy) 偏移：
    选区坐标是画布坐标（相对虚拟屏原点），结果窗要屏幕坐标。多显示器下
    副屏在主屏左/上时虚拟原点为负，漏加偏移结果窗就整体错开一块屏宽度，
    不跟着截图走（prompt_text_input 的坐标折算就是正确写法）。
    折算收口在 show_ocr_panel 一处，antd 小窗 / Tk 兜底两条渲染路共用。"""

    def test_panel_geometry_offsets_virtual_origin(self):
        import inspect
        from vigil.tools import ocr_tools
        src = inspect.getsource(ocr_tools)
        seg = src.split("def panel_position", 1)[1].split("\n        def ", 1)[0]
        self.assertIn('"x": px + vx', seg,
                      "OCR 结果窗屏幕坐标漏加虚拟屏原点偏移（多显示器不跟随截图）")
        self.assertIn('"y": py + vy', seg,
                      "OCR 结果窗屏幕坐标漏加虚拟屏原点偏移（多显示器不跟随截图）")


class DragTargetTest(unittest.TestCase):
    """拖动选区的绝对定位算法（真 bug 回归锁）：

    曾经把「当前指针 − 按下点」累加到已被上个事件更新过的位置上，选区
    每个事件都多走一截、甩开鼠标越跑越偏。_drag_target 必须以按下时
    记录的基准 (base/press) 做绝对定位。"""

    def test_follows_mouse_exactly_without_accumulation(self):
        base, press = 50, 100        # 按下时：选区原点 50、指针 100
        # 连续拖动事件（每步 +2）：位置必须严格 = base + (cur - press)
        for i, cur in enumerate(range(102, 112, 2)):
            x = ocr_tools._drag_target(base, press, cur, 20, 200)
            self.assertEqual(x, 50 + (cur - 100), f"第 {i + 1} 拖动事件位置漂移")

    def test_clamps_to_bounds(self):
        # 往左拖过头：钳在 0；往右拖过头：钳在 limit - extent
        self.assertEqual(ocr_tools._drag_target(50, 100, 0, 20, 200), 0)
        self.assertEqual(ocr_tools._drag_target(50, 100, 400, 20, 200), 180)

    def test_grab_offset_preserved(self):
        # 抓在选区中间拖动：抓点偏移保持不变（跟手）
        base, press = 30, 140       # 抓点在选区内偏右 110
        x = ocr_tools._drag_target(base, press, 150, 20, 200)
        self.assertEqual(x, 40)     # 指针 +10，选区 +10


class OcrPanelDispatchTest(unittest.TestCase):
    """识别结果窗分发：antd 小窗优先，缺席/打开失败回 Tk 兜底。"""

    def tearDown(self):
        ocr_tools.set_panel_opener(None)

    def test_opener_preferred_and_handle_returned(self):
        calls = {}

        def opener(text, err, geom):
            calls["args"] = (text, err, geom)
            return object()          # 有 close() 的句柄

        ocr_tools.set_panel_opener(opener)
        with unittest.mock.patch.object(ocr_tools, "_show_result_panel_tk") as tk:
            handle = ocr_tools._open_result_panel("你好", "", {"x": 1, "y": 2,
                                                              "w": 480, "h": 320})
        self.assertIsNotNone(handle)
        self.assertEqual(calls["args"][0], "你好")
        self.assertEqual(calls["args"][2]["x"], 1)
        tk.assert_not_called()

    def test_opener_none_falls_back_to_tk(self):
        ocr_tools.set_panel_opener(None)
        with unittest.mock.patch.object(ocr_tools, "_show_result_panel_tk") as tk:
            handle = ocr_tools._open_result_panel("你好", "", {})
        self.assertIs(handle, tk.return_value)
        tk.assert_called_once()

    def test_opener_failure_falls_back_to_tk(self):
        def opener(text, err, geom):
            raise RuntimeError("webview 不可用")

        ocr_tools.set_panel_opener(opener)
        with unittest.mock.patch.object(ocr_tools, "_show_result_panel_tk") as tk:
            handle = ocr_tools._open_result_panel("你好", "", {})
        self.assertIs(handle, tk.return_value)
        tk.assert_called_once()

    def test_opener_returning_none_falls_back_to_tk(self):
        ocr_tools.set_panel_opener(lambda text, err, geom: None)
        with unittest.mock.patch.object(ocr_tools, "_show_result_panel_tk") as tk:
            ocr_tools._open_result_panel("你好", "", {})
        tk.assert_called_once()

    def test_panel_save_passes_original_image_and_edited_text(self):
        from vigil.desktop.ocr_panel import _PanelApi
        image = b"\x89PNG\r\n\x1a\nscreenshot"
        saver = unittest.mock.Mock(return_value={"uid": "note-123"})
        ocr_tools.set_ocr_note_saver(saver)
        self.addCleanup(ocr_tools.set_ocr_note_saver, None)
        api = _PanelApi("原文", "", image)
        self.assertTrue(api.get_result()["has_image"])
        self.assertEqual(api.save_note("编辑后的文字"), {"ok": True, "uid": "note-123"})
        saver.assert_called_once_with(image, "编辑后的文字")

    def test_panel_save_reports_failure(self):
        from vigil.desktop.ocr_panel import _PanelApi
        ocr_tools.set_ocr_note_saver(unittest.mock.Mock(side_effect=OSError("磁盘不可写")))
        self.addCleanup(ocr_tools.set_ocr_note_saver, None)
        result = _PanelApi("文字", "", b"image").save_note("文字")
        self.assertFalse(result["ok"])
        self.assertIn("磁盘不可写", result["error"])


class OcrPanelLifetimeTest(unittest.TestCase):
    def setUp(self):
        from vigil.desktop import ocr_panel

        self.module = ocr_panel
        self.api = ocr_panel._PanelApi("识别结果", "", b"image")
        self.win = unittest.mock.Mock()
        self.closed = unittest.mock.MagicMock()
        self.closed.__iadd__.return_value = self.closed
        self.closed.is_set.return_value = False
        self.win.events.closed = self.closed
        self.win.destroy.side_effect = self.close_native_window

    def close_native_window(self):
        self.closed.is_set.return_value = True
        self.closed.__iadd__.call_args.args[0]()

    def test_placement_timeout_closes_hidden_window_and_releases_image(self):
        panel = self.module.OcrResultPanel(self.win, self.api)
        with unittest.mock.patch("ctypes.windll", create=True), \
                unittest.mock.patch.object(self.module, "PANEL_HANDLE_WAIT_SEC", 0), \
                self.assertLogs("vigil.desktop.ocr_panel", level="WARNING"):
            self.module._place(panel, self.win, 0, 0, 480, 440)
        self.win.destroy.assert_called_once_with()
        self.assertIsNone(self.api._panel)
        self.assertFalse(self.api.get_result()["has_image"])

    def test_close_requested_before_attach_still_destroys_window(self):
        self.api.close()
        panel = self.module.OcrResultPanel(self.win, self.api)
        panel.close()
        self.win.destroy.assert_called_once_with()
        self.assertIsNone(self.api._panel)

    def test_native_close_releases_payload_and_is_idempotent(self):
        panel = self.module.OcrResultPanel(self.win, self.api)
        self.close_native_window()
        panel.close()
        self.win.destroy.assert_not_called()
        self.assertIsNone(self.api._panel)
        self.assertEqual(self.api.get_result(), {"text": "", "err": "", "has_image": False})


class OcrPanelDesignTokenTest(unittest.TestCase):
    """识别结果窗配色必须取自前端设计令牌（frontend/src/styles/palettes.css 的
    [data-theme="dark"]——面板悬浮在压暗截图上走黑夜令牌）。两边一起改，
    防止 Tk 面板和 Web 界面漂移成两套设计语言。"""

    def _dark_token(self, name):
        import re
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(root, "frontend", "src", "styles", "palettes.css")
        with open(path, encoding="utf-8") as f:
            css = f.read()
        dark = css.split('html[data-theme="dark"] {', 1)[1].split('}', 1)[0]
        m = re.search(r"--%s:\s*(#[0-9a-fA-F]{6}|rgba\([^)]+\))" % re.escape(name), dark)
        self.assertIsNotNone(m, f"palettes.css 黑夜主题缺 --{name}")
        val = m.group(1).lower()
        if val.startswith("#"):
            return val
        # Tk 不支持 rgba：半透明令牌按 --card 底色做 alpha 合成校验
        card_m = re.search(r"--card:\s*(#[0-9a-fA-F]{6})", dark)
        self.assertIsNotNone(card_m)
        bg_hex = card_m.group(1).lstrip("#")
        br, bg, bb = int(bg_hex[0:2], 16), int(bg_hex[2:4], 16), int(bg_hex[4:6], 16)
        nums = [float(x.strip()) for x in val[5:-1].split(",")]
        r, g, b, a = nums[0], nums[1], nums[2], nums[3]
        return "#{:02x}{:02x}{:02x}".format(
            round(br + (r - br) * a),
            round(bg + (g - bg) * a),
            round(bb + (b - bb) * a),
        )

    def test_panel_tokens_match_dark_theme(self):
        from vigil.tools import ocr_tools
        pairs = [("_PN_CARD", "card"), ("_PN_BORDER", "border"),
                 ("_PN_TEXT", "text"), ("_PN_TEXT2", "text2"),
                 ("_PN_TEXT3", "text3"), ("_PN_PRIMARY", "primary"),
                 ("_PN_PRIMARY_HOVER", "primary-hover"), ("_PN_HOVER", "hover")]
        for attr, token in pairs:
            self.assertEqual(getattr(ocr_tools, attr).lower(),
                             self._dark_token(token),
                             f"ocr_tools.{attr} 与 base.css --{token} 不一致")


class OcrPanelWiringContractTest(unittest.TestCase):
    """识字结果窗 antd 化的接线契约：desktop GUI 注入打开器、前端小窗入口
    在构建表里、打开器加载的就是那个入口（防三处漂移成两套窗）。"""

    def _read(self, *parts):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, *parts), encoding="utf-8") as f:
            return f.read()

    def test_desktop_injects_panel_opener(self):
        src = self._read("vigil", "desktop", "__init__.py")
        self.assertIn("set_panel_opener", src,
                      "desktop.py 未注入识别结果窗打开器（识字面板会退回 Tk）")
        self.assertIn("ocr_panel", src)

    def test_frontend_entry_registered(self):
        vite = self._read("frontend", "vite.config.js")
        self.assertIn("ocr-panel.html", vite, "vite 构建表缺 ocr-panel.html 入口")
        html = self._read("frontend", "ocr-panel.html")
        self.assertIn("/src/entries/ocr-panel.jsx", html)

    def test_opener_loads_frontend_entry(self):
        src = self._read("vigil", "desktop", "ocr_panel.py")
        self.assertIn("/static/ocr-panel.html", src,
                      "打开器加载的小窗地址与前端入口不一致")

    def test_panel_window_not_draggable(self):
        """无边框窗必须显式关 easy_drag（pywebview 默认 True＝任意位置按住拖动
        都移窗，文本选区都会拽走窗口）；定位由 _place 摆，窗不许拖。"""
        src = self._read("vigil", "desktop", "ocr_panel.py")
        self.assertIn("easy_drag=False", src)

    def test_panel_follows_theme_without_poisoning_shared_cache(self):
        """识字面板跟随 app.theme，但绝不写共享 localStorage 快取：桌面所有窗口
        共用一份 WebView2 存储（private_mode=False + storage_path），同源小窗写进去
        会被主窗 watchTheme 当成「用户切了主题」，接着 reportTheme 落库
        app.theme——截图一次，整个界面就被改了主题（2026-10 真实反馈）。"""
        src = self._read("frontend", "src", "entries", "ocr-panel.jsx")
        self.assertIn("getStoredTheme", src)
        self.assertIn("watchTheme", src)
        self.assertIn("applyTheme(mode, { persist: false })", src)
        self.assertNotIn("applyTheme('dark'", src)
        util = self._read("frontend", "src", "lib", "util.js")
        self.assertIn("persist = true", util)
        self.assertIn("if (!persist) return t;", util)

    def test_opener_passes_current_theme(self):
        panel = self._read("vigil", "desktop", "ocr_panel.py")
        self.assertIn("theme_getter", panel)
        self.assertIn("?theme=", panel)
        desktop = self._read("vigil", "desktop", "__init__.py")
        self.assertIn("theme_getter=_panel_theme", desktop)

    def test_panel_marks_auto_sentence_format(self):
        src = self._read("frontend", "src", "components", "OcrResultPanel.jsx")
        self.assertIn("自动断句", src)
        self.assertIn("charCount", src)
        self.assertIn("setEdited(true)", src)

    def test_result_panel_waits_for_js_bridge(self):
        """取识别文字必须等桥真的能用：一次性调用失败就降级读 URL，而生产路径
        URL 里根本没有文字 → 第一次识字显示「未识别到文字」（2026-10 真实反馈）。
        要求：有等待预算 + 单次调用超时（未就绪的 Promise 可能永不 settle）。"""
        src = self._read("frontend", "src", "components", "OcrResultPanel.jsx")
        self.assertIn("BRIDGE_WAIT_MS", src)
        self.assertIn("CALL_TIMEOUT_MS", src)
        self.assertIn("isResult", src)

    def test_panel_layout_does_not_use_percent_height_chain(self):
        """面板必须 position:fixed 直接铺视口——antd <App> 在 #root 与面板之间
        包一层 .ant-app（高度 auto），height:100% 链在它那儿断掉，面板会塌成
        内容高（正文被折叠）。"""
        css = self._read("frontend", "src", "styles", "ocr-panel.css")
        seg = css.split(".ocrp {", 1)[1].split("}", 1)[0]
        self.assertIn("position: fixed", seg,
                      ".ocrp 不再是 position:fixed——百分比高度链会随 antd 包装层塌陷")
        self.assertIn("inset: 0", seg)


class OcrInstallApiTest(unittest.TestCase):
    """一键安装端点：已装 rapidocr 时直接短路返回就绪；
    路由必须注册（防契约漂移）。未装 rapidocr 的环境跳过——
    真跑安装会触发 pip 下载，不属于单元测试。"""

    def test_short_circuit_when_ready(self):
        import importlib.util
        if importlib.util.find_spec("rapidocr_onnxruntime") is None:
            self.skipTest("rapidocr 未安装")
        from vigil.api.ocr import OcrApiMixin
        code, body = OcrApiMixin().ocr_install(None, None, {})
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertIn("就绪", body["message"])

    def test_route_registered(self):
        import inspect
        from vigil import api
        # routes 是实例属性，取源码里的字面路由表做契约检查
        self.assertIn("^/api/ocr/install$", inspect.getsource(api.Api.__init__))


class OcrWarmUpTest(unittest.TestCase):
    """桌面启动后台预热 RapidOCR：首个识字不再等引擎冷加载。
    缺包/失败都只返回 False，绝不触发系统引擎兜底（会起 PowerShell）。"""

    def test_skips_without_rapidocr(self):
        with unittest.mock.patch.object(ocr_tools, "rapid_ocr_available",
                                        return_value=False), \
                unittest.mock.patch.object(
                    ocr_tools, "_ocr_rapidocr",
                    side_effect=AssertionError("缺包时不该调用识别引擎")):
            self.assertFalse(ocr_tools.warm_up())

    def test_prewarms_engine(self):
        calls = []
        with unittest.mock.patch.object(ocr_tools, "rapid_ocr_available",
                                        return_value=True), \
                unittest.mock.patch.object(
                    ocr_tools, "_ocr_rapidocr",
                    side_effect=lambda png: calls.append(png) or ""):
            self.assertTrue(ocr_tools.warm_up())
        self.assertEqual(len(calls), 1)
        self.assertGreater(len(calls[0]), 8)      # 真的喂了一张 PNG

    def test_failure_is_quiet(self):
        with unittest.mock.patch.object(ocr_tools, "rapid_ocr_available",
                                        return_value=True), \
                unittest.mock.patch.object(ocr_tools, "_ocr_rapidocr",
                                           side_effect=RuntimeError("boom")):
            self.assertFalse(ocr_tools.warm_up())


class OcrPanelStartupContractTest(unittest.TestCase):
    """启动早期的识字结果窗契约（2026-10 用户反馈「启动后一段时间内点识字不出窗」）：

    ① wv.start 还没跑起来时不许建 pywebview 子窗——它只会排进 children 队列，
       等主窗 shown 才创建，摆位线程等不到句柄会让窗口永远隐藏；这时必须返回
       None 走 Tk 兜底，保证文字一定显示出来。
    ② 句柄等待要覆盖冷启动（主窗/WebView2 初始化慢），不许死守 5 秒。
    ③ 桌面启动要后台预热 OCR 引擎，首个识字不再吃冷加载延迟。"""

    def _read(self, *parts):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, *parts), encoding="utf-8") as f:
            return f.read()

    def test_opener_waits_for_gui_loop(self):
        src = self._read("vigil", "desktop", "ocr_panel.py")
        self.assertIn("_gui_loop_ready(webview)", src)
        self.assertIn("return None", src)

    def test_handle_wait_covers_cold_start(self):
        import re
        src = self._read("vigil", "desktop", "ocr_panel.py")
        self.assertIn("int(PANEL_HANDLE_WAIT_SEC / 0.05)", src)
        m = re.search(r"PANEL_HANDLE_WAIT_SEC\s*=\s*(\d+)", src)
        self.assertIsNotNone(m, "句柄等待时长常量缺失")
        self.assertGreaterEqual(int(m.group(1)), 20)

    def test_desktop_warms_up_ocr_engine(self):
        src = self._read("vigil", "desktop", "__init__.py")
        self.assertIn("_ocr_tools.warm_up()", src)
        self.assertIn("vigil-ocr-warm", src)

    def test_show_panel_never_silently_drops_text(self):
        """Tk 回调异常会被 Tkinter 吞进 stderr：show_ocr_panel 必须自己留痕，
        并在结果窗不可用时把文字放进剪贴板。"""
        src = self._read("vigil", "tools", "ocr_tools.py")
        block = src.split("def show_ocr_panel", 1)[1].split("\n        def ", 1)[0]
        self.assertIn("except Exception", block)
        self.assertIn("_copy_text_clipboard(text)", block)
        self.assertIn("log.exception", block)


class SnipClipboardNativeTest(unittest.TestCase):
    """截图/识字的剪贴板写入必须走原生直写（clipboard.write_*），不许起子进程：
    曾经拉起 powershell.exe 写剪贴板，启动 + 加载 WinForms/Drawing 实测 0.5~1.5s，
    且 subprocess.run 阻塞 Tk 主线程——截图点「确认」后遮罩卡 ~1s 才收就是它。
    写失败必须降级（图片存文件），不许静默丢截图。"""

    def test_copy_image_delegates_without_subprocess(self):
        from vigil import clipboard
        calls = []
        with unittest.mock.patch.object(
                clipboard, "write_image",
                side_effect=lambda img: calls.append(img) or True):
            with unittest.mock.patch.object(
                    ocr_tools.subprocess, "run",
                    side_effect=AssertionError("剪贴板写入不许起子进程")):
                ok = ocr_tools._copy_image_clipboard(object())
        self.assertTrue(ok)
        self.assertEqual(len(calls), 1)

    def test_copy_image_falls_back_to_file(self):
        from vigil import clipboard
        saved = []
        with unittest.mock.patch.object(clipboard, "write_image", return_value=False):
            with unittest.mock.patch.object(
                    ocr_tools, "_save_image_file",
                    side_effect=lambda img: saved.append(img) or "C:/x.png"):
                ok = ocr_tools._copy_image_clipboard(object())
        self.assertEqual(ok, "C:/x.png")
        self.assertEqual(len(saved), 1)

    def test_copy_and_backup_failure_is_explicit(self):
        from vigil import clipboard
        with unittest.mock.patch.object(clipboard, "write_image", return_value=False), \
                unittest.mock.patch.object(ocr_tools, "_save_image_file", side_effect=OSError("full")):
            self.assertFalse(ocr_tools._copy_image_clipboard(object(), png=b"png"))

    def test_backup_does_not_overwrite_even_with_fixed_clock(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder, patch.object(Path, "home", return_value=Path(folder)):
            first = Path(ocr_tools._save_image_file(None, png=b"first"))
            second = Path(ocr_tools._save_image_file(None, png=b"second"))
            self.assertNotEqual(first, second)
            self.assertEqual(first.read_bytes(), b"first")
            self.assertEqual(second.read_bytes(), b"second")

    def test_pin_also_writes_clipboard(self):
        """钉图 = 钉到桌面 + 进剪贴板（截图页与框选工具条共用 pin_image）。"""
        from vigil import clipboard
        calls = []
        with unittest.mock.patch.object(
                clipboard, "write_image",
                side_effect=lambda img: calls.append(img) or True):
            ok = ocr_tools.pin_copy_to_clipboard(object())
        self.assertTrue(ok)
        self.assertEqual(len(calls), 1)

    def test_pin_clipboard_failure_does_not_save_file(self):
        """钉图写剪贴板失败只记日志：不许像截图确认那样悄悄往 Pictures 落盘。"""
        from vigil import clipboard
        saved = []
        with unittest.mock.patch.object(clipboard, "write_image", return_value=False), \
                unittest.mock.patch.object(
                    ocr_tools, "_save_image_file",
                    side_effect=lambda img: saved.append(img) or "C:/x.png"):
            ok = ocr_tools.pin_copy_to_clipboard(object())
        self.assertFalse(ok)
        self.assertEqual(saved, [])

    def test_pin_image_contract_copies_to_clipboard(self):
        import inspect
        self.assertIn("pin_copy_to_clipboard(orig, png=png)",
                      inspect.getsource(ocr_tools.pin_image))

    def test_copy_text_delegates_without_subprocess(self):
        from vigil import clipboard
        calls = []
        with unittest.mock.patch.object(
                clipboard, "write_text",
                side_effect=lambda t: calls.append(t) or True):
            with unittest.mock.patch.object(
                    ocr_tools.subprocess, "run",
                    side_effect=AssertionError("剪贴板写入不许起子进程")):
                ok = ocr_tools._copy_text_clipboard("hello")
        self.assertTrue(ok)
        self.assertEqual(calls, ["hello"])
        self.assertFalse(ocr_tools._copy_text_clipboard(""))


class SnipTextCommitContractTest(unittest.TestCase):
    """文字标注不许丢 + 标注可编辑的接线契约（源码级，Tk 闭环无头测不了）：

    失焦=提交（点击别处不再消失）、动作/取消前先落盘、双击再编辑、Delete 删除。"""

    def _src(self):
        import inspect
        return inspect.getsource(ocr_tools)

    def test_focus_out_commits_text(self):
        # 曾经只绑 Return/Esc：点击别处输入框被丢弃，打的字直接消失（真反馈）
        self.assertIn('entry.bind("<FocusOut>", on_focus_out)', self._src())

    def test_pending_text_flushed_before_action(self):
        src = self._src()
        self.assertIn("flush_text_prompt()          # 正在输入的文字先落盘，绝不静默丢", src)
        self.assertIn("flush_text_prompt()          # 正在输入的文字先落盘，再执行动作", src)

    def test_double_click_edits_text(self):
        self.assertIn('canvas.bind("<Double-Button-1>", on_double)', self._src())

    def test_delete_key_removes_selected_annot(self):
        src = self._src()
        self.assertIn('root.bind("<Delete>", on_delete)', src)
        self.assertIn('root.bind("<BackSpace>", on_delete)', src)


class SnipPanelRegressionContractTest(unittest.TestCase):
    """识字结果窗「不出现」事故的防回归契约（2026-10 真实反馈）：

    ① 摆位线程不许在隐藏窗上调 evaluate_js——JS 永不回包时 win.show() 永远
    执行不到，现象是「面板不出现、日志零报错」；dpr 必须走 Win32；
    ② flush_text_prompt 是每次点击的必经路，commit 抛错只许记日志并清挂起
    输入框，绝不能把工具条点击整个打断（识字按钮从此点了没反应）；
    ③ 识字结果回不到主线程时必须自愈 ocr_busy 并留痕（按钮不许永久卡死）。"""

    def _src(self, *parts):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, *parts), encoding="utf-8") as f:
            return f.read()

    def test_place_takes_dpr_without_evaluate_js(self):
        src = self._src("vigil", "desktop", "ocr_panel.py")
        place = src[src.index("def _place"):]
        self.assertNotIn("win.evaluate_js", place,
                         "摆位不许依赖页面 JS（隐藏窗 evaluate_js 可能永不返回）")
        self.assertIn("GetDpiForWindow", place)

    def test_flush_text_prompt_never_breaks_clicks(self):
        src = self._src("vigil", "tools", "ocr_tools.py")
        block = src[src.index("def flush_text_prompt"):]
        block = block[:block.index("def ", 1)]
        self.assertIn("except Exception", block)
        self.assertIn('st["text_prompt"] = None', block)

    def test_do_ocr_selfheals_when_thread_cannot_report(self):
        src = self._src("vigil", "tools", "ocr_tools.py")
        block = src[src.index("def do_ocr"):]
        block = block[:block.index("def show_ocr_panel")]
        self.assertIn('st["ocr_busy"] = False', block)
        self.assertIn("log.exception", block)


class SnipTkThreadCleanupContractTest(unittest.TestCase):
    """2026-10 闪退事故防回归：后台线程里的 Tk 必须在创建线程收尾。

    Tk 控件/绑定/闭包容易残留引用环（文字编辑器的 (win, entry, commit) →
    st → commit 是典型），root.destroy() 拆不干净；环被主线程的 cycle GC
    回收时，_tkinter 在错误线程 dealloc Tcl 解释器 → Tcl_AsyncDelete →
    整个进程 0x80000003（崩在 tcl86t!Tcl_PanicVA）。所以遮罩/钉图销毁后
    要清掉 state 里的闭包引用并在本线程 gc.collect()，且后台线程不许用
    tkfont.Font（无 master 时会绑定全局 _default_root）。"""

    def _src(self, fn):
        import inspect
        return inspect.getsource(fn)

    def test_overlay_releases_cycles_in_own_thread(self):
        src = self._src(ocr_tools.SnipTool._snip_overlay)
        self.assertIn("def release_tk_refs", src)
        self.assertIn('st["text_prompt"] = None', src)
        # 销毁收口到 _destroy_snip_root：finish/finally 共用，
        # 中途抛错也必须拆窗（否则被顶替的遮罩 mainloop 空转烧 CPU）。
        self.assertIn("_destroy_snip_root", src)
        self.assertIn("gc.collect()", src)

    def test_pin_releases_cycles_in_own_thread(self):
        src = self._src(ocr_tools.pin_image)
        self.assertIn("gc.collect()", src)
        self.assertIn("_pin_windows.remove(pin)", src)

    def test_overlay_has_no_tkfont_objects(self):
        src = self._src(ocr_tools.SnipTool._snip_overlay)
        self.assertNotIn("tkfont.Font(", src)
        self.assertNotIn("import font as tkfont", src)
        self.assertIn('"font", "measure"', src)

    def test_hover_photo_released_after_canvas_update(self):
        # 反例：先置 win_ph["ph"]=None 再 itemconfig(state=...)，Tcl 会报
        # image "pyimageN" doesn't exist；回调异常会把 Tk root 留成环（闪退源）
        src = self._src(ocr_tools.SnipTool._snip_overlay)
        hide = src[src.index("def hide_window_hover"):src.index("def hide_hint")]
        self.assertLess(hide.index('canvas.itemconfig(item, state="hidden")'),
                        hide.index('win_ph["ph"] = None'))
        show = src[src.index("def show_window_hover"):src.index("def update_window_hover")]
        self.assertLess(show.index('canvas.itemconfig(win_bright, image=ph'),
                        show.index('win_ph["ph"] = ph'))

    def test_toolbar_position_uses_shared_geometry(self):
        # Tk 闭包无法无头运行，位置算法的行为由 test_snip_toolbar 覆盖。
        src = self._src(ocr_tools.SnipTool._snip_overlay)
        block = src[src.index("def layout_toolbar"):src.index("def hit_toolbar")]
        self.assertIn('snip_toolbar.toolbar_position(', block)


class PinOriginalSizeTest(unittest.TestCase):
    def test_large_image_starts_at_original_pixel_size(self):
        import io
        from unittest import mock
        from PIL import Image
        image = Image.new('RGB', (2400, 1400), 'white')
        stream = io.BytesIO()
        image.save(stream, format='PNG')
        with mock.patch.object(ocr_tools, 'pin_copy_to_clipboard', return_value=True), \
             mock.patch('tkinter.Tk') as make_root, mock.patch('tkinter.Label'), \
             mock.patch('PIL.ImageTk.PhotoImage'):
            root = make_root.return_value
            def dispatch(_flags):
                callbacks = dict(call.args for call in root.bind.call_args_list)
                callbacks["<Map>"](mock.Mock(widget=root))
                callbacks["<Destroy>"](mock.Mock(widget=root))
                return 1

            root.tk.dooneevent.side_effect = dispatch
            result = ocr_tools.pin_image(stream.getvalue())
        self.assertEqual((result['w'], result['h']), (2400, 1400))
        make_root.assert_called_once()

    def test_pin_startup_error_does_not_report_success(self):
        from unittest.mock import patch
        from PIL import Image
        png = ocr_tools._img_bytes(Image.new("RGB", (10, 10)))
        with patch.object(ocr_tools, "pin_copy_to_clipboard"), patch("tkinter.Tk", side_effect=RuntimeError("failed")):
            with self.assertRaises(ocr_tools.OcrError):
                ocr_tools.pin_image(png)


class PinResizeBoxTest(unittest.TestCase):
    """钉图四角缩放：等比、固定对角、主轴跟手（Tk 闭包外的纯几何）。"""

    def _box(self, **kw):
        args = dict(w0=100, h0=50, rx=300, ry=200, dx=0, dy=0,
                    aspect=2.0, corner="se", min_w=10, max_w=1000)
        args.update(kw)
        return ocr_tools.pin_resize_box(**args)

    def test_se_keeps_topleft(self):
        w, h, x, y = self._box(dx=40)
        self.assertEqual((x, y), (300, 200))
        self.assertEqual((w, h), (140, 70))      # 2:1 等比

    def test_sw_keeps_right_edge(self):
        w, h, x, y = self._box(corner="sw", dx=-40)
        self.assertEqual(w, 140)
        self.assertEqual(x + w + 2, 300 + 100 + 2)

    def test_ne_keeps_bottom_edge(self):
        w, h, x, y = self._box(corner="ne", dy=-30)
        self.assertEqual((w, h), (160, 80))
        self.assertEqual(y + h + 2, 200 + 50 + 2)

    def test_nw_keeps_bottom_right(self):
        w, h, x, y = self._box(corner="nw", dx=-20, dy=-10)   # 主轴 dx
        self.assertEqual((w, h), (120, 60))
        self.assertEqual(x + w + 2, 300 + 100 + 2)
        self.assertEqual(y + h + 2, 200 + 50 + 2)

    def test_vertical_drag_follows_height(self):
        w, h, x, y = self._box(dx=0, dy=40)      # se 向下拖：主轴是 dy
        self.assertEqual((w, h), (180, 90))

    def test_size_is_clamped(self):
        self.assertEqual(self._box(dx=10000)[0], 1000)
        self.assertEqual(self._box(dx=-10000)[0], 10)


class PinZoomBudgetTest(unittest.TestCase):
    """钉图滚轮上限：硬顶 4×，超大图按像素预算收窄（避免大图缩放卡顿/闪烁）。"""

    def test_hard_cap_for_small_images(self):
        self.assertEqual(ocr_tools.pin_max_scale(800, 600, 0.8), 4.0)

    def test_large_images_respect_pixel_budget(self):
        for w, h, fit in ((1920, 1080, 0.6), (3840, 2160, 0.45),
                          (7680, 4320, 0.11)):
            scale = ocr_tools.pin_max_scale(w, h, fit)
            self.assertGreaterEqual(scale, fit)
            self.assertLessEqual(scale, 4.0)
            if fit * fit * w * h <= ocr_tools.PIN_MAX_PIXELS:
                self.assertLessEqual(
                    scale * scale * w * h,
                    ocr_tools.PIN_MAX_PIXELS * 1.0001)

    def test_never_shrinks_below_fit(self):
        self.assertGreaterEqual(ocr_tools.pin_max_scale(10000, 10000, 0.5), 0.5)


class PinZoomRenderContractTest(unittest.TestCase):
    """滚轮缩放不能每格都跑 LANCZOS 并同步改窗口：4K 图单帧要 0.2~0.4 秒，
    连发滚轮时会整窗一顿一顿地闪。钉图必须真线程 mainloop，没有无头 Tk
    可跑行为断言，所以这里锁源码里的关键路径。
    """

    def test_zoom_preview_is_fast_and_settles(self):
        import inspect
        src = inspect.getsource(ocr_tools.pin_image)
        self.assertIn("Image.BILINEAR if fast else Image.LANCZOS", src)
        self.assertIn("render_scale(target, fast=True)", src)
        self.assertIn("root.after(10, flush_wheel)", src)
        self.assertIn("PIN_SETTLE_MS, settle", src)

    def test_zoom_anchors_on_tracked_rect(self):
        import inspect
        src = inspect.getsource(ocr_tools.pin_image)
        self.assertIn('state["box"]', src)
        self.assertIn("box[0] + box[2] // 2", src)

    def test_frame_updates_image_before_geometry_and_skips_unchanged_geometry(self):
        from unittest import mock
        root = mock.Mock()
        label = mock.Mock()
        calls = mock.Mock()
        calls.attach_mock(root, 'root')
        calls.attach_mock(label, 'label')
        photo = object()
        ocr_tools._pin_apply_frame(root, label, photo, (10, 20, 302, 202), None)
        self.assertEqual(calls.mock_calls[0], mock.call.label.configure(image=photo))
        self.assertEqual(calls.mock_calls[1], mock.call.root.geometry('302x202+10+20'))
        self.assertIs(label.image, photo)
        calls.reset_mock()
        ocr_tools._pin_apply_frame(root, label, photo, (10, 20, 302, 202), (10, 20, 302, 202))
        root.geometry.assert_not_called()

    def test_zoom_callbacks_do_not_form_closure_cycle(self):
        """render_scale ↔ schedule_settle ↔ settle 成环会把 Tk root 拖到别的
        线程才被 GC，Tcl 解释器在错误线程析构 → Tcl_AsyncDelete 闪退
        （2026-10 收尾时用真实钉图复现）。settle 只能单向挂在 flush_wheel
        与 end_drag 上。"""
        import inspect
        src = inspect.getsource(ocr_tools.pin_image)
        render_block = src[src.index("def render_scale"):src.index("def flush_wheel")]
        settle_block = src[src.index("def settle"):src.index("def schedule_settle")]
        self.assertNotIn("schedule_settle()", render_block)
        self.assertNotIn("schedule_settle(", settle_block)


class ArrowRenderingTest(unittest.TestCase):
    """箭头观感契约：超采样抗锯齿（Tk 画布 / PIL 直画都是硬台阶）。"""

    def test_large_screenshot_small_pen_uses_local_alpha_layer(self):
        from unittest import mock
        from PIL import Image
        base = Image.new('RGB', (2200, 1200), 'white')
        pen = {'type': 'pen', 'pts': [(500, 400), (540, 420)],
               'width': 3, 'color': '#ff0000'}
        with mock.patch.object(Image, 'new', wraps=Image.new) as create:
            result = ocr_tools._render_annotations(base, [pen], 0, 0)
        layers = [call.args[1] for call in create.call_args_list
                  if call.args and call.args[0] == 'RGBA']
        self.assertTrue(layers)
        self.assertTrue(all(w * h < 100_000 for w, h in layers))
        self.assertNotEqual(result.getpixel((520, 410)), (255, 255, 255))
        self.assertEqual(result.getpixel((0, 0)), (255, 255, 255))

    def test_rgba_has_antialiased_edges(self):
        img, left, top = ocr_tools._arrow_rgba(0, 0, 200, 80, "#3b82f6")
        self.assertIsNotNone(img)
        self.assertLessEqual(left, 0)
        self.assertLessEqual(top, 0)
        values = list(img.getchannel("A").getdata())
        self.assertTrue(any(0 < v < 255 for v in values),
                        "边缘没有半透明像素＝没有抗锯齿")
        self.assertTrue(any(v == 255 for v in values))

    def test_path_rgba_has_antialiased_edges(self):
        img, left, top = ocr_tools._path_rgba(
            [(0, 0), (60, 50), (120, 20)], "#3b82f6")
        self.assertIsNotNone(img)
        values = list(img.getchannel("A").getdata())
        self.assertTrue(any(0 < v < 255 for v in values),
                        "笔迹斜边没有半透明像素＝没有抗锯齿")
        self.assertTrue(any(v == 255 for v in values))

    def test_rect_rgba_renders_outline(self):
        img, left, top = ocr_tools._rect_rgba(0, 0, 160, 90, "#22c55e")
        self.assertIsNotNone(img)
        values = list(img.getchannel("A").getdata())
        self.assertTrue(any(v == 255 for v in values))
        self.assertIsNone(ocr_tools._rect_rgba(0, 0, 0, 0, "#22c55e")[0])

    def test_reversed_drag_coords_do_not_raise(self):
        # 从右往左 / 从下往上拖：PIL 的 rectangle/ellipse 要求 x1>=x0，
        # 入口必须自己归一，否则拖动每一帧都抛 ValueError（2026-10 真实报错）
        for fn in (ocr_tools._rect_rgba, ocr_tools._ellipse_rgba):
            self.assertIsNotNone(fn(160, 90, 0, 0, "#22c55e")[0])
            self.assertIsNotNone(fn(0, 90, 160, 0, "#22c55e")[0])
            self.assertIsNotNone(fn(160, 0, 0, 90, "#22c55e")[0])

    def test_ellipse_rgba_has_antialiased_edges(self):
        img, left, top = ocr_tools._ellipse_rgba(0, 0, 200, 120, "#f5b609")
        self.assertIsNotNone(img)
        values = list(img.getchannel("A").getdata())
        self.assertTrue(any(0 < v < 255 for v in values),
                        "椭圆弧线没有半透明像素＝没有抗锯齿")
        self.assertTrue(any(v == 255 for v in values))
        # 退化的框不生成位图（拖动刚开始时不出「小点」）
        self.assertIsNone(ocr_tools._ellipse_rgba(0, 0, 0, 0, "#f5b609")[0])

    def test_export_is_antialiased(self):
        from PIL import Image
        base = Image.new("RGB", (260, 120), "white")
        ann = {"type": "arrow", "x0": 20, "y0": 20, "x1": 240, "y1": 100,
               "color": "#3b82f6"}
        out = ocr_tools._render_annotations(base, [ann], 0, 0)
        colors = set(out.getdata())
        self.assertIn((255, 255, 255), colors)
        # 直画多边形只有蓝/白两种颜色；抗锯齿会产生一串过渡色
        self.assertGreater(len(colors), 20)
        # 椭圆同理（与箭头共用超采样层）
        oval = {"type": "ellipse", "x0": 20, "y0": 20, "x1": 240, "y1": 100,
                "color": "#f5b609"}
        out2 = ocr_tools._render_annotations(base, [oval], 0, 0)
        self.assertGreater(len(set(out2.getdata())), 20)


class NewAnnotationRenderingTest(unittest.TestCase):
    """高亮 / 测距 / 序号：渲染存在、抗锯齿、导出不炸。"""

    def test_measure_rgba_antialiased(self):
        img, left, top = ocr_tools._measure_rgba(0, 0, 200, 80, "#3b82f6")
        self.assertIsNotNone(img)
        values = list(img.getchannel("A").getdata())
        self.assertTrue(any(0 < v < 255 for v in values))
        self.assertTrue(any(v == 255 for v in values))

    def test_number_rgba_has_dark_circle_and_white_number(self):
        img, left, top = ocr_tools._number_rgba(40, 40, 3)
        self.assertIsNotNone(img)
        colors = list(img.convert("RGB").getdata())
        self.assertTrue(any(r > 240 and g > 240 and b > 240
                            for r, g, b in colors), "缺白色数字")
        self.assertTrue(any(r < 60 and g < 60 and b < 60
                            for r, g, b in colors), "缺深色圆底")

    def test_export_clips_annotations_at_edges(self):
        # 测距文字会在线条上方、序号可能贴着选区边缘：越界部分裁剪而不是报错
        from PIL import Image
        base = Image.new("RGB", (100, 60), "white")
        annots = [
            {"type": "measure", "x0": 10, "y0": 5, "x1": 90, "y1": 5,
             "color": "#3b82f6"},
            {"type": "number", "x": 5, "y": 5, "n": 1, "color": "#1f2328"},
            {"type": "spotlight", "x0": -20, "y0": -10, "x1": 50, "y1": 50},
        ]
        out = ocr_tools._render_annotations(base, annots, 0, 0)
        self.assertEqual(out.size, (100, 60))

    def test_export_spotlight_dims_outside_only(self):
        from PIL import Image
        base = Image.new("RGB", (240, 150), "white")
        annots = [
            {"type": "spotlight", "x0": 50, "y0": 30, "x1": 150, "y1": 90},
            {"type": "measure", "x0": 20, "y0": 120, "x1": 210, "y1": 120,
             "color": "#3b82f6"},
            {"type": "number", "x": 170, "y": 100, "n": 1, "color": "#1f2328"},
        ]
        out = ocr_tools._render_annotations(base, annots, 0, 0)
        self.assertEqual(out.getpixel((100, 60)), (255, 255, 255))  # 亮区不变
        self.assertLess(out.getpixel((10, 10))[0], 200)             # 周围压暗
        self.assertGreater(len(set(out.getdata())), 20)


    def test_export_respects_stroke_width(self):
        from PIL import Image
        base = Image.new("RGB", (120, 60), "white")
        thin = ocr_tools._render_annotations(base, [
            {"type": "rect", "x0": 20, "y0": 20, "x1": 100, "y1": 40,
             "color": "#000000", "width": 2}], 0, 0)
        thick = ocr_tools._render_annotations(base, [
            {"type": "rect", "x0": 20, "y0": 20, "x1": 100, "y1": 40,
             "color": "#000000", "width": 6}], 0, 0)
        inked = lambda im: sum(1 for p in im.getdata() if p != (255, 255, 255))
        self.assertGreater(inked(thick), inked(thin))

    def test_tool_toggle_and_stroke_controls_source_contract(self):
        # 这些是 Tk 闭包行为：没有无头断言，锁住关键入口防止被删/改回去
        import inspect
        src = inspect.getsource(ocr_tools)
        self.assertIn('if prev == act', src)   # 再点已选工具=取消
        self.assertIn("def apply_stroke", src)
        self.assertIn("def apply_brush", src)
        self.assertIn('return "width"', src)
        self.assertIn('"brush"', src)
        # 画完不要自动选中新标注（用户明确不要每次出现虚线框）
        self.assertNotIn('select_annot(len(st["annots"]) - 1)', src)


class SnipToolIconsTest(unittest.TestCase):
    def test_new_tools_registered_and_toolbar_renders(self):
        acts = [act for _label, act in ocr_tools._SNIP_TOOLS]
        for act in ("highlight", "measure", "number", "color"):
            self.assertIn(act, acts)
        from vigil.tools import snip_toolbar
        tb = snip_toolbar.build(acts, ocr_tools._SNIP_COLORS,
                                [a for _l, a in ocr_tools._SNIP_ACTIONS])
        self.assertGreater(tb["w"], 0)
        self.assertIsNotNone(tb["image"])

    @unittest.skipUnless(HAS_PIL, "需要 Pillow")
    def test_bundled_icon_font_has_colorize_glyph(self):
        # 取色图标必须和其余工具一样来自随包 Material Symbols 子集；
        # 字体被重新子集化时漏掉 E3B8 会静默退回手绘图标（风格不一致）。
        from PIL import Image, ImageDraw, ImageFont
        from vigil.paths import static_dir
        path = os.path.join(static_dir(), "fonts", "snip-icons.ttf")
        font = ImageFont.truetype(path, 64)
        img = Image.new("L", (96, 96), 0)
        ImageDraw.Draw(img).text((8, 8), chr(0xE3B8), font=font, fill=255)
        self.assertIsNotNone(img.getbbox())


class ColorPickTest(unittest.TestCase):
    """取色纯函数：HEX/RGB 口径与异常像素的安全回落。"""

    def test_hex_uppercase(self):
        self.assertEqual(ocr_tools.pixel_hex((26, 43, 60)), "#1A2B3C")
        self.assertEqual(ocr_tools.pixel_hex((0, 0, 0)), "#000000")
        self.assertEqual(ocr_tools.pixel_hex((255, 255, 255)), "#FFFFFF")

    def test_rgb_css(self):
        self.assertEqual(ocr_tools.pixel_css((26, 43, 60)), "rgb(26, 43, 60)")

    def test_accepts_rgba_grayscale_and_clamps(self):
        self.assertEqual(ocr_tools.pixel_hex((1, 2, 3, 128)), "#010203")
        self.assertEqual(ocr_tools.pixel_hex(128), "#808080")
        self.assertEqual(ocr_tools.pixel_hex((300, -5, 7)), "#FF0007")

    def test_bad_pixel_falls_back_to_black(self):
        self.assertEqual(ocr_tools.pixel_hex(None), "#000000")
        self.assertEqual(ocr_tools.pixel_hex((1, 2)), "#000000")


class SnipColorPickerContractTest(unittest.TestCase):
    """遮罩是后台线程里的 Tk 巨型闭包，没有无头行为测试可跑。

    这里锁住取色接线本身：原始截图像素取样、系统剪贴板复制、C 快捷键与
    两段式 Esc 退出——它们都是「改坏了也构建通过、只有真机点才暴露」的路径。
    """

    def _src(self):
        import inspect
        return inspect.getsource(ocr_tools.SnipTool._snip_overlay)

    def test_picker_uses_raw_screenshot_and_clipboard(self):
        src = self._src()
        self.assertIn("def pick_color_at", src)
        self.assertIn("full.getpixel", src)
        self.assertIn("_copy_text_clipboard(text)", src)
        self.assertIn("已复制 ", src)
        self.assertIn("复制失败", src)

    def test_shortcuts_and_two_stage_escape(self):
        src = self._src()
        self.assertIn('root.bind("<KeyPress-c>", on_key_color)', src)
        self.assertIn('root.bind("<KeyPress-C>", on_key_color)', src)
        cancel = src[src.index("def on_cancel"):src.index("canvas.bind(")]
        self.assertIn("if exit_color_mode():", cancel)
        self.assertLess(cancel.index("if exit_color_mode():"),
                        cancel.index("finish({"))


if __name__ == "__main__":
    unittest.main()
