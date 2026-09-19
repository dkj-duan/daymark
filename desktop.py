#!/usr/bin/env python3
"""Vigil 桌面端入口：python desktop.py（等价于 python vigil.py --desktop）。

依赖（可选，缺哪个降级哪个）：
    pip install -r requirements-desktop.txt
打包 exe：
    pyinstaller vigil_desktop.spec --noconfirm
"""
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s",
                        datefmt="%H:%M:%S")
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    from vigil.desktop import run_desktop
    sys.exit(run_desktop(start_hidden="--tray" in sys.argv) or 0)


if __name__ == "__main__":
    main()
