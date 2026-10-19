"""出网代理刷新契约（`vigil/net.py`）。

**为什么要锁这些**：2026-10-17 真实反馈「先开程序、后开代理，这软件不走代理，
必须关掉重开」。根因是 urllib 的全局 opener 在第一次出网时把
`getproxies()` 的结果拷进 `ProxyHandler` 实例，之后注册表再变也不看。
这类失败不报错、只表现为「网络用不了」，所以必须用测试把三个行为钉住：
① 代理变了即刻重建 opener；② 本机/ProxyOverride 直连不被代理吃掉；
③ `install()` 幂等、`refresh()` 不重复重建（不能每请求都重建 opener）。

作用域注意：`install()` 是**进程级**的（替换 `urllib.request.urlopen`），
它的副作用本就该全局生效；本模块所有用例都用 mock 包住，跑完即还原。
"""
import http.server
import os
import socket
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import net  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _StubServer:
    """本地 HTTP 桩：固定回一个由构造参数决定的状态码与正文。"""

    def __init__(self, status=200, body=b"ok"):
        self.status, self.body = status, body
        stub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(stub.status)
                self.send_header("Content-Length", str(len(stub.body)))
                self.end_headers()
                self.wfile.write(stub.body)

            def log_message(self, *a):
                pass

        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._srv.server_address[1]
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)
        self._thread.start()

    def stop(self):
        self._srv.shutdown()
        self._srv.server_close()
        self._thread.join(timeout=5)


def _dead_port() -> int:
    """拿一个「有人 listen 过但已关闭」的端口号，用来当连不上的代理。"""
    sk = socket.socket()
    sk.bind(("127.0.0.1", 0))
    port = sk.getsockname()[1]
    sk.close()
    return port


class RefreshTest(unittest.TestCase):
    """refresh()：代理变了才重建，读不到注册表时不乱动。"""

    def setUp(self):
        self._seen, self._probe = net._seen, net.current_proxies

    def tearDown(self):
        net._seen, net.current_proxies = self._seen, self._probe

    def test_rebuilds_only_when_proxy_changed(self):
        net._seen = {}
        net.current_proxies = lambda: {"http": "http://127.0.0.1:7890"}
        self.assertTrue(net.refresh(), "代理从无到有必须重建 opener")
        self.assertEqual(net._seen, {"http": "http://127.0.0.1:7890"})
        self.assertFalse(net.refresh(), "代理没变不该重复重建（每请求都调它）")

    def test_read_failure_keeps_current_state(self):
        """读不到注册表＝返回 None，不能当成「没有代理」。"""
        net._seen = {"http": "http://127.0.0.1:7890"}
        net.current_proxies = lambda: None
        self.assertFalse(net.refresh())
        self.assertEqual(net._seen, {"http": "http://127.0.0.1:7890"})

    def test_current_proxies_returns_none_on_error(self):
        """读失败要留痕（WARNING），不是静默当「没代理」。"""
        with mock.patch.object(urllib.request, "getproxies",
                               side_effect=OSError("registry denied")):
            with self.assertLogs("vigil.net", level="WARNING") as cm:
                self.assertIsNone(net.current_proxies())
        self.assertIn("读取系统代理失败", "\n".join(cm.output))

    def test_current_proxies_reads_live_registry(self):
        """真注册表路径必须返回 dict（本机开了 Clash 就是 7890 三项）。"""
        self.assertIsInstance(net.current_proxies(), dict)


class LocalHostBypassTest(unittest.TestCase):
    """本机地址判定：不依赖用户的 ProxyOverride 是否配全。"""

    def test_loopback_is_local(self):
        for host in ("127.0.0.1", "127.0.0.1:8686", "localhost", "localhost:9000",
                     "LocalHost", "::1", "[::1]:8686", "app.localhost"):
            self.assertTrue(net._is_local_host(host), host)

    def test_public_is_not_local(self):
        for host in ("example.com", "api.deepseek.com:443", "8.8.8.8",
                     "192.168.1.10"):
            self.assertFalse(net._is_local_host(host), host)

    def test_host_of_reads_request_and_str(self):
        req = urllib.request.Request("http://127.0.0.1:8686/api/x")
        self.assertEqual(net._host_of(req), "127.0.0.1:8686")
        self.assertEqual(net._host_of("https://example.com/a"), "example.com")


class BypassAndSwitchTest(unittest.TestCase):
    """真请求验证：本机直连、公网走代理、开关代理即刻生效（核心场景）。"""

    def setUp(self):
        self._seen, self._probe = net._seen, net.current_proxies
        self.local = _StubServer(200, b"local-ok")
        self.proxy = _StubServer(403, b"via-proxy")

    def tearDown(self):
        self.local.stop()
        self.proxy.stop()
        net._seen, net.current_proxies = self._seen, self._probe

    def _switch(self, proxies):
        """模拟用户中途改系统代理：改的是 getproxies() 的返回值。"""
        net.current_proxies = lambda: dict(proxies)
        net.refresh()

    def _hit(self, url, timeout=3):
        req = urllib.request.Request(url, headers={"User-Agent": "test"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()

    def test_proxy_enabled_mid_process_takes_effect(self):
        """这就是用户报的场景：无代理启动 → 中途开代理 → 必须立刻走代理。"""
        local_url = f"http://127.0.0.1:{self.local.port}/local"
        net._seen = net._UNKNOWN
        self._switch({})
        self.assertEqual(self._hit("http://example.com/")[0], 200, "无代理应直连")

        # 中途开启代理：example.com 交给代理桩 → 403
        self._switch({"http": f"http://127.0.0.1:{self.proxy.port}"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self._hit("http://example.com/")
        cm.exception.close()          # 403 也是响应体，不关会留 ResourceWarning
        self.assertEqual(cm.exception.code, 403, "开了代理却没走代理")
        self.assertEqual(self._hit(local_url), (200, b"local-ok"), "本机必须绕过代理")

        # 再关掉：立刻回到直连，不需要重启进程
        self._switch({})
        self.assertEqual(self._hit("http://example.com/")[0], 200, "关掉代理应回到直连")
        self.assertEqual(self._hit(local_url), (200, b"local-ok"))

    def test_local_host_survives_dead_proxy(self):
        """代理端口是死的时，本机请求不能被它拖死（局域网共享/自更新回环）。"""
        self._switch({"http": f"http://127.0.0.1:{_dead_port()}"})
        with self.assertRaises(urllib.error.URLError) as cm:
            self._hit("http://example.com/")     # 公网确实被死代理拦下
        close = getattr(cm.exception, "close", None)   # 纯 URLError 没有响应体可关
        if close:
            close()
        self.assertEqual(
            self._hit(f"http://127.0.0.1:{self.local.port}/local"),
            (200, b"local-ok"))

    def test_concurrent_refresh_never_leaves_torn_opener(self):
        """多线程出网时反复刷新代理：不能读到半更新的 opener（见 net 的锁）。

        应用里报告 / 热榜 / 更新可能同时在跑，而 `install_opener` 是两次赋值
        （`_opener` 与 `opener`）——不串行化就会出现「opener 换了但 urlopen
        还指着旧的」这类撕裂，表现为偶发「明明开了代理却直连」。"""
        errors = []
        stop = threading.Event()
        local_url = f"http://127.0.0.1:{self.local.port}/local"

        def flipper():
            i = 0
            while not stop.is_set():
                net.current_proxies = (lambda p={}: lambda: dict(p))(
                    {"http": f"http://127.0.0.1:{7000 + i % 3}"})
                net.refresh()
                i += 1

        def requester():
            try:
                while not stop.is_set():
                    with urllib.request.urlopen(local_url, timeout=5) as resp:
                        if resp.read() != b"local-ok":
                            errors.append("本机请求被代理改写了")
            except Exception as exc:      # noqa: BLE001 - 断言用
                errors.append(f"{type(exc).__name__}: {exc}")

        threads = [threading.Thread(target=flipper) for _ in range(3)]
        threads += [threading.Thread(target=requester) for _ in range(4)]
        for t in threads:
            t.start()
        time.sleep(1.2)
        stop.set()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(errors, [], f"并发刷新下出现撕裂/错误：{errors[:5]}")


class ProxyHandlerBypassTest(unittest.TestCase):
    """ProxyHandler 自己的 bypass 判定必须用项目口径，而不是 stdlib 的。

    2026-10-19 实测：注册表 ProxyOverride 为空（用户没配 127.*）时，stdlib
    proxy_bypass 对本机返回 False，ProxyHandler 会把刚还原成直连的请求重新
    套上代理——系统代理一挂，局域网共享和自更新回环全断。"""

    def setUp(self):
        self.proxy = "http://127.0.0.1:9"     # 端口 9 必然连不上，只关心判定
        self.handler = net._VigilProxyHandler({"http": self.proxy})

    def test_local_host_bypasses_even_without_proxy_override(self):
        req = urllib.request.Request("http://127.0.0.1:8686/api/x")
        with mock.patch("urllib.request.proxy_bypass", return_value=False):
            # 返回 None 只是「链上继续」，真正要看的是 req 有没有被改写
            self.assertIsNone(self.handler.proxy_open(req, self.proxy, "http"))
        self.assertEqual(req.host, "127.0.0.1:8686")

    def test_public_host_still_uses_proxy(self):
        req = urllib.request.Request("http://example.com/a")
        with mock.patch("urllib.request.proxy_bypass", return_value=False):
            self.handler.proxy_open(req, self.proxy, "http")
        self.assertEqual(req.host, "127.0.0.1:9")


class InstallTest(unittest.TestCase):
    """install()：替换全局 urlopen 且幂等；入口必须真的调用它。"""

    def setUp(self):
        self._seen = net._seen
        self._probe = net.current_proxies

    def tearDown(self):
        net._seen = self._seen
        net.current_proxies = self._probe

    def test_install_replaces_urlopen_and_is_idempotent(self):
        net.current_proxies = lambda: {}
        with mock.patch.object(net, "_installed", False), \
                mock.patch.object(net, "_orig_urlopen", urllib.request.urlopen):
            net.install()
            self.assertIs(urllib.request.urlopen, net._make_opener)
            first_orig = net._orig_urlopen
            net.install()            # 再来一次不能把 urlopen 包成自递归
            self.assertIs(net._orig_urlopen, first_orig)
        # _make_opener 转交给真身：带上 timeout 与不带都要能传对
        with mock.patch.object(net, "_orig_urlopen") as fake, \
                mock.patch.object(net, "refresh"):
            net._make_opener("x")
            fake.assert_called_once_with("x")
            net._make_opener("x", timeout=7)
            self.assertEqual(fake.call_args, mock.call("x", timeout=7))

    def test_entrypoints_call_install(self):
        """契约：桌面入口与 CLI 入口都必须在出网前调 install()。

        漏掉任一个，那条链就退回「必须重启软件才认新代理」的老毛病。"""
        for rel in ("vigil/desktop/__init__.py", "vigil.py"):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                src = f.read()
            self.assertIn("net import install", src, f"{rel} 未接管出网代理")


if __name__ == "__main__":
    unittest.main(verbosity=2)
