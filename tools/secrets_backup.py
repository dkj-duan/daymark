"""凭据备份：导出 / 还原（口令加密，可跨机迁移）。

用法（在仓库根执行）：
    python tools/secrets_backup.py export --out D:\backup\vigil-secrets.json
    python tools/secrets_backup.py import D:\backup\vigil-secrets.json

数据库默认 `%APPDATA%\\vigil\\vigil.db`，可用 `--db` 指定；口令至少 8 位，
也可用环境变量 `VIGIL_SECRET_PASSPHRASE` 免交互。

为什么需要它：数据库里的凭据用 Windows DPAPI 按「当前用户 + 本机」加密，
换机/重装后旧库解不开。导出包用口令派生密钥（scrypt）加密，与机器无关，
还原时再按新机器的 DPAPI 重新封装。
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import secrets                      # noqa: E402
from vigil.storage import Storage              # noqa: E402


def _default_db() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "vigil", "vigil.db")


def _passphrase(confirm: bool) -> str:
    env = os.environ.get("VIGIL_SECRET_PASSPHRASE")
    if env:
        return env
    value = getpass.getpass("备份口令（至少 8 位）：")
    if confirm and value != getpass.getpass("再输一次："):
        sys.exit("两次口令不一致")
    return value


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="日迹凭据备份（口令加密）")
    parser.add_argument("--db", default=_default_db(), help="vigil.db 路径")
    sub = parser.add_subparsers(dest="cmd", required=True)

    exp = sub.add_parser("export", help="导出凭据到文件")
    exp.add_argument("--out", required=True, help="输出文件路径")

    imp = sub.add_parser("import", help="从文件还原凭据")
    imp.add_argument("path", help="备份文件路径")

    args = parser.parse_args(argv)
    if not os.path.isfile(args.db):
        sys.exit(f"找不到数据库：{args.db}（用 --db 指定，或先启动一次应用）")
    if not secrets.available():
        sys.exit("当前环境不支持 DPAPI（需要在 Windows 上运行）")

    storage = Storage(args.db)
    try:
        if args.cmd == "export":
            out = secrets.export_bundle(storage, args.out, _passphrase(True))
            print(f"已导出：{out['path']}（设置域 {out['domains']} 个，SSH {out['ssh_hosts']} 台）")
        else:
            got = secrets.import_bundle(storage, args.path, _passphrase(False))
            print(f"已还原：设置域 {got['domains']} 个，SSH {got['ssh_hosts']} 台")
    except (RuntimeError, ValueError, OSError) as e:
        sys.exit(f"失败：{e}")
    finally:
        storage.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
