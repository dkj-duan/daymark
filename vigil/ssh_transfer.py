"""SFTP 传输的暂存、校验和发布。仅用标准库，由 ssh_tools 注入已连接的 SFTP。"""
from __future__ import annotations

import errno
import logging
import os
import secrets
import stat
import tempfile
from contextlib import contextmanager

log = logging.getLogger(__name__)


def _remove_remote(sftp, path):
    try:
        sftp.remove(path)
    except Exception as exc:
        log.warning("远程临时文件未清理 %s：%s", path, exc)


def _publish(sftp, staged, target, replace):
    # 标准 SFTP rename 要求目的不存在，适用于新文件和不覆盖模式。
    if not replace:
        sftp.rename(staged, target)
        return
    rename = getattr(sftp, "posix_rename", None)
    if rename is not None:
        try:
            rename(staged, target)
            return
        except OSError as exc:
            # 断网或权限失败不能当成扩展缺失，更不能先删除目标再试。
            if exc.errno not in (errno.ENOSYS, errno.ENOTSUP) and str(exc).lower() not in (
                    "operation unsupported", "operation not supported", "unsupported operation"):
                raise
    backup = f"{target}.vigil-backup-{secrets.token_hex(8)}"
    log.warning("服务器不支持原子替换，使用可回滚备份 %s", backup)
    sftp.rename(target, backup)
    try:
        sftp.rename(staged, target)
    except Exception as exc:
        log.warning("发布失败，恢复原文件 %s：%s", target, exc)
        try:
            sftp.rename(backup, target)
        except Exception as restore_error:
            log.exception("原文件无法自动恢复，备份在 %s", backup)
            raise OSError(f"请检查远程原文件备份 {backup}（{restore_error}）") from exc
        raise
    _remove_remote(sftp, backup)


@contextmanager
def staged_remote(sftp, target, *, previous=None, default_mode=None):
    """只有调用方正常完成写入与校验才提交，失败时永远不删除原路径。"""
    if previous is not None:
        if stat.S_ISDIR(previous.st_mode):
            raise IsADirectoryError(target)
        default_mode = stat.S_IMODE(previous.st_mode)
    staged = f"{target}.vigil-edit-{secrets.token_hex(8)}"
    try:
        yield staged
        if default_mode is not None:
            sftp.chmod(staged, default_mode)
        _publish(sftp, staged, target, previous is not None)
    except Exception:
        log.warning("未能完成远端写入 %s，清理暂存文件", target)
        _remove_remote(sftp, staged)
        raise


def download_file(sftp, item, target, callback, should_stop):
    """同目录暂存，发布时也不覆盖在扫描之后出现的同名文件。"""
    with tempfile.NamedTemporaryFile(dir=os.path.dirname(target), delete=False,
                                     prefix=".vigil-", suffix=".part") as partial:
        path = partial.name
    try:
        sftp.get(item["remote"], path, callback=callback)
        size = os.path.getsize(path)
        if size != item["size"]:
            raise IOError(f"下载大小不符（预期 {item['size']}，实际 {size}）")
        if should_stop is not None and should_stop():
            return None
        if os.name == "nt":
            os.rename(path, target)
        else:
            os.link(path, target)
        return size
    finally:
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError as exc:
            log.warning("清理下载临时文件失败 %s：%s", path, exc)
