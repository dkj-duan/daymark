#!/usr/bin/env python3
"""Vigil 桌面端入口：python desktop.py（等价于 python vigil.py --desktop）。

依赖（可选，缺哪个降级哪个）：
    pip install -r requirements-desktop.txt
打包 exe：
    pyinstaller vigil_desktop.spec --noconfirm
"""
import importlib.util
import logging
import os
import subprocess
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ROOT)


def _maybe_reexec_venv() -> None:
    """双击 .py 时 Windows 的 py.exe 默认会选最高版本 Python；若当前环境缺 pywebview
    且项目旁存在 .venv-desktop，自动切换过去启动，避免降级为浏览器模式。"""
    if getattr(sys, "frozen", False) or os.environ.get("VIGIL_DESKTOP_REEXEC") == "1":
        return
    if importlib.util.find_spec("webview") is not None:
        return
    exe_name = "pythonw.exe" if sys.executable.lower().endswith("pythonw.exe") else "python.exe"
    candidates = [
        os.path.join(_ROOT, ".venv-desktop", "Scripts", exe_name),
        os.path.join(_ROOT, ".venv-desktop", "Scripts", "python.exe"),
        os.path.join(_ROOT, ".venv-desktop", "bin", "python"),
    ]
    cur = os.path.normcase(os.path.abspath(sys.executable))
    for venv_py in candidates:
        if not os.path.isfile(venv_py):
            continue
        if os.path.normcase(os.path.abspath(venv_py)) == cur:
            continue
        env = os.environ.copy()
        env["VIGIL_DESKTOP_REEXEC"] = "1"
        sys.exit(subprocess.call([venv_py, os.path.abspath(__file__), *sys.argv[1:]], env=env))


def main():
    _maybe_reexec_venv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s",
                        datefmt="%H:%M:%S")
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        logging.getLogger("vigil.desktop").debug("终端不支持 UTF-8 重配置，沿用默认编码", exc_info=True)
    from vigil.desktop import run_desktop
    sys.exit(run_desktop(start_hidden="--tray" in sys.argv, argv=sys.argv[1:]) or 0)


if __name__ == "__main__":
    main()
