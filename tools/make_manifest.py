#!/usr/bin/env python3
"""生成/更新发布清单 update.json（含安装包 sha256）。

用法：
    python tools/make_manifest.py dist/DaymarkSetup-1.0.2.exe --notes "本次更新说明"
    python tools/make_manifest.py dist/DaymarkSetup-1.0.3.exe --out update.json
    python tools/make_manifest.py dist/DaymarkSetup-lite-1.0.3.exe --out update-lite.json

发布流程：
    1. build_desktop.bat 出安装包；
    2. 安装包上传 Gitee Release（标签 v<版本>，附件名 DaymarkSetup-<版本>.exe）；
    3. 运行本脚本重新生成 update.json（自动算 sha256）；
    4. 提交推送 update.json —— 应用内「检查更新」即指向新版本。
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys

REPO = "duan_kangjia/vigil"
GITHUB_REPO = "dkj-duan/daymark"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELEASE_DATA = os.path.join(ROOT, "frontend", "scripts", "release-data.mjs")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_release_notes(version: str) -> str:
    try:
        result = subprocess.run(["node", RELEASE_DATA, "notes", version], check=True,
                                capture_output=True, encoding="utf-8", timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("无法读取更新日志，请安装 Node.js 或显式传入 --notes") from exc
    return result.stdout.strip()


def main() -> int:
    ap = argparse.ArgumentParser(description="生成 update.json 发布清单")
    ap.add_argument("installer", help="安装包路径（DaymarkSetup-[lite-|slim-]<版本>.exe，兼容旧 VigilSetup-）")
    ap.add_argument("--notes", default=None, help="更新说明（缺省使用本版更新日志标题）")
    ap.add_argument("--url", default=None, help="主下载地址（默认按 Gitee Release 约定生成）")
    ap.add_argument("--fallback-url", action="append", default=None,
                    help="备用下载地址（可多次指定；缺省自动附带 GitHub Release 地址）")
    ap.add_argument("--out", default=None, help="输出路径（默认仓库根 update.json）")
    args = ap.parse_args()

    path = args.installer
    if not os.path.isfile(path):
        print(f"找不到安装包：{path}", file=sys.stderr)
        return 1
    fname = os.path.basename(path)
    m = re.search(r"(?:Daymark|Vigil)Setup-(?:(?:lite|slim)-)?(.+?)\.exe$", fname)
    if not m:
        print("文件名应符合 DaymarkSetup-<版本>.exe（轻量包 DaymarkSetup-lite-、精简包 DaymarkSetup-slim-，兼容旧 VigilSetup-）",
              file=sys.stderr)
        return 1
    version = m.group(1)
    if "-slim-" in fname:
        channel = "slim"
    elif "-lite-" in fname:
        channel = "lite"
    else:
        channel = "full"

    url = args.url or (
        f"https://gitee.com/{REPO}/releases/download/v{version}/{fname}")
    if args.fallback_url is not None:
        fallback_urls = [u.strip() for u in args.fallback_url if u and u.strip() and u.strip() != url]
    else:
        gh_url = f"https://github.com/{GITHUB_REPO}/releases/download/v{version}/{fname}"
        fallback_urls = [gh_url] if gh_url != url else []

    out = args.out or os.path.join(ROOT, "update.json")
    notes = args.notes
    if notes is None:
        try:
            notes = read_release_notes(version)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1

    manifest = {
        "version": version,
        "channel": channel,
        "notes": notes or "",
        "url": url,
        "fallback_urls": fallback_urls,
        "size": os.path.getsize(path),
        "published_at": datetime.date.today().isoformat(),
        "sha256": sha256_file(path),
    }
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"已生成 {out}")
    print(f"  version: {version}")
    print(f"  url    : {url}")
    print(f"  sha256 : {manifest['sha256']}")
    print("提醒：确认 Gitee Release 附件与本文件是同一次构建（哈希一致）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
