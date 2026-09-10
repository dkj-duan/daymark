"""测试用的本地 HTTP 假目标服务器，模拟各种正常/异常响应。"""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass  # 超时用例中客户端主动断开，忽略这类噪音


class Fixture:
    def __init__(self):
        self.server = QuietServer(("127.0.0.1", 0), FixtureHandler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def url(self, path="/"):
        return f"http://127.0.0.1:{self.port}{path}"


class FixtureHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/ok":
            self._send(200, "hello vigil")
        elif self.path == "/kw":
            self._send(200, "before expected-keyword after")
        elif self.path == "/slow":
            time.sleep(0.8)
            self._send(200, "slow response")
        elif self.path == "/hang":
            time.sleep(3)
            self._send(200, "finally")
        elif self.path == "/fail":
            self._send(500, "boom")
        elif self.path == "/redirect":
            self._redirect("/ok")
        elif self.path == "/loop":
            self._redirect("/loop")
        else:
            self._send(404, "not found")

    def _send(self, code, text):
        body = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, loc):
        self.send_response(302)
        self.send_header("Location", loc)
        self.send_header("Content-Length", "0")
        self.end_headers()
