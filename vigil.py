#!/usr/bin/env python3
"""日迹 Daymark —— 本地日报周报与个人效率工具。

零第三方依赖，直接运行：
    python vigil.py
可选参数：
    --host 0.0.0.0     对局域网开放（建议配合设置里的访问密码）
    --port 8686        指定端口
    --data-dir PATH    数据目录（默认 ./data）
    --no-browser       启动时不自动打开浏览器
    --desktop          桌面模式：原生窗口 + 托盘常驻 + 全局热键
"""
import argparse
import logging
import os
import sys
import threading
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from vigil.app import VigilApp, VigilServer
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


def main():
    parser = argparse.ArgumentParser(description="日迹 Daymark · 本地日报与效率工具")
    parser.add_argument("--host", default="127.0.0.1",
                        help="监听地址（默认 127.0.0.1，对局域网开放用 0.0.0.0）")
    parser.add_argument("--port", type=int, default=None,
                        help="监听端口（默认 8686；桌面模式不指定时自动挑选空闲端口）")
    parser.add_argument("--data-dir", default=None, help="数据目录（默认 ./data）")
    parser.add_argument("--no-browser", action="store_true", help="启动时不打开浏览器")
    parser.add_argument("--tray", action="store_true",
                        help="随 --desktop 使用：启动后隐藏到托盘（可选；开机自启默认打开主窗口）")
    parser.add_argument("--desktop", action="store_true",
                        help="桌面模式：原生窗口 + 托盘常驻 + 全局热键（需 pip install -r requirements-desktop.txt）")
    args = parser.parse_args()

    # 出网代理在发第一个请求之前接管：先开程序、后开代理也能即时生效
    # （urllib 默认 opener 会缓存第一次出网时的代理快照，见 vigil/net.py）
    from vigil.net import install as _install_net
    _install_net()

    if args.desktop:
        from vigil.desktop import run_desktop
        logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s",
                            datefmt="%H:%M:%S")
        return run_desktop(port=args.port or 0, data_dir=args.data_dir,
                           start_hidden=args.tray)

    try:  # 保证中文日志在各类终端下不乱码
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        logging.getLogger("vigil").debug("终端不支持 UTF-8 重配置，沿用默认编码", exc_info=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s",
                        datefmt="%H:%M:%S")
    log = logging.getLogger("vigil")

    data_dir = args.data_dir or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    os.makedirs(data_dir, exist_ok=True)
    from vigil import paths as _paths, vigil_logging
    _paths.set_model_data_dir(data_dir)   # 应用内下载的 AI 模型落在 <数据目录>/bin
    log_file = vigil_logging.setup(data_dir)
    port = args.port or 8686

    storage = Storage(os.path.join(data_dir, "vigil.db"))
    shown_host = "127.0.0.1" if args.host in ("0.0.0.0", "") else args.host
    notifier = Notifier(storage, dashboard_url=f"http://{shown_host}:{port}")
    stop_event = threading.Event()
    scheduler = Scheduler(storage, notifier, stop_event)
    app = VigilApp(storage, scheduler, notifier, self_port=port)

    try:
        server = VigilServer((args.host, port), app)
    except OSError as e:
        log.error("监听 %s:%s 失败（%s）。换个端口试试：python vigil.py --port %d",
                  args.host, port, e, port + 1)
        sys.exit(1)

    scheduler.start()
    url = f"http://{shown_host}:{port}"
    log.info("日迹 Daymark 已启动：%s", url)
    log.info("数据目录：%s（日志 %s）", data_dir, log_file or "仅 stderr")
    log.info("按 Ctrl+C 退出。")
    if not args.no_browser:
        threading.Timer(0.8, webbrowser.open, (url,)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        server.shutdown()
        scheduler.stop()
        storage.close()
        log.info("已退出，数据已保存。")


if __name__ == "__main__":
    sys.exit(main() or 0)
