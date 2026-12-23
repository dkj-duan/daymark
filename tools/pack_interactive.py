"""Interactive Windows packaging entry called by pack.cmd.

Delegates actual build/release work to tools/release.py so all CLI contracts
and version checks stay single-sourced.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT_PY = ROOT / "vigil" / "__init__.py"
RELEASE_PY = ROOT / "tools" / "release.py"


def _force_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _read_current_version() -> str:
    text = INIT_PY.read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', text)
    if not m:
        raise RuntimeError(f"无法从 {INIT_PY} 读取 __version__")
    return m.group(1)


def _ver_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


def _prompt(label: str, default: str = "") -> str:
    try:
        raw = input(label)
    except EOFError:
        return default
    val = raw.lstrip("\ufeff").strip()
    return val if val else default


def _clear_screen() -> None:
    if sys.stdout.isatty():
        os.system("cls")


def _select_mode(current: str) -> tuple[str, str, bool] | None:
    while True:
        _clear_screen()
        print("============================================")
        print("  日迹 Daymark 交互式打包工具")
        print(f"  当前版本：{current}")
        print("============================================")
        print()
        print("  [1] 精简包（最小约 142MB：仅人脸检测随包，大模型按需下载，生成 update-slim.json）")
        print("  [2] 轻量包（约 530MB：带修补/抠图/清晰化，不含上色/人脸增强，生成 update-lite.json）")
        print("  [3] 离线完整包（全部 AI 模型随包，适合无网络环境，生成 update.json）")
        print("  [4] 演练检查（Dry-run，不改版本号、不实际构建）")
        print("  [0] 退出")
        print()
        choice = _prompt("请选择打包模式 [1/2/3/4/0，默认 1]: ", default="1")
        if choice == "0":
            return None
        if choice == "1":
            return ("精简包", "slim", False)
        if choice == "2":
            return ("轻量包", "lite", False)
        if choice == "3":
            return ("离线完整包", "full", False)
        if choice == "4":
            print()
            print("  [1] 演练精简包")
            print("  [2] 演练轻量包")
            print("  [3] 演练离线完整包")
            sub = _prompt("请选择演练类型 [1/2/3，默认 1]: ", default="1")
            if sub == "1":
                return ("精简包（演练）", "slim", True)
            if sub == "2":
                return ("轻量包（演练）", "lite", True)
            if sub == "3":
                return ("离线完整包（演练）", "full", True)
            print(f"[提示] 无效的演练类型：{sub}")
            continue
        print(f"\n[提示] 无效选择：{choice}，请输入 1 / 2 / 3 / 4 / 0。")


def _ask_version(current: str, dry_run: bool) -> str:
    print()
    while True:
        ver = _prompt(f"请输入版本号 x.y.z（直接回车沿用 {current}）: ", default=current)
        if not re.fullmatch(r"\d+\.\d+\.\d+", ver):
            print(f"[错误] 版本号格式无效：{ver}，请输入 x.y.z（例如 2.4.0）。")
            continue
        if _ver_tuple(ver) < _ver_tuple(current):
            print(f"[错误] 新版本 {ver} 不能低于当前版本 {current}。")
            continue
        if ver != current and not dry_run:
            print(f"[提示] 升级到 {ver} 前，请确认已同步更新 frontend/src/features/changelog/releases.js 首条版本号。")
        return ver


def main() -> int:
    _force_utf8()
    try:
        current = _read_current_version()
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] {exc}", file=sys.stderr)
        return 1

    picked = _select_mode(current)
    if picked is None:
        return 0
    mode_name, pack_mode, dry_run = picked

    ver = _ask_version(current, dry_run)
    print()
    notes = _prompt("更新说明（可选，直接回车默认取更新日志标题）: ", default="")

    cmd = [sys.executable, str(RELEASE_PY), ver]
    if pack_mode == "slim":
        cmd.append("--slim")
    elif pack_mode == "lite":
        cmd.append("--lite")
    if dry_run:
        cmd.append("--dry-run")
    cmd.append("--no-pause")
    if notes:
        cmd.extend(["--notes", notes])

    print()
    print("--------------------------------------------")
    print("  打包确认")
    print(f"  模式：{mode_name}")
    print(f"  版本：{ver}（当前 {current}）")
    print(f"  说明：{notes if notes else '（默认取更新日志标题）'}")
    print(f"  命令：{' '.join(cmd)}")
    print("--------------------------------------------")
    confirm = _prompt("确认开始？[y/N，默认 N 取消]: ", default="N")
    if confirm.lower() != "y":
        print("[取消] 未开始打包。")
        return 0

    print()
    rc = subprocess.call(cmd, cwd=str(ROOT))
    print()
    if rc == 0:
        print("[完成] 演练检查结束，未修改任何文件。" if dry_run else "[完成] 打包流程已完成！")
    else:
        print(f"[失败] 打包未完成，退出码：{rc}。")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
