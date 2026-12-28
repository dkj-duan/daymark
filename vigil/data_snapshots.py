"""Portable local snapshots for data-directory moves and scheduled backups.

Only SQLite is accessed through Storage. Copying and verification use the standard
library and run outside the shared database lock.
"""
from __future__ import annotations

from collections import Counter
from contextlib import closing
from datetime import datetime
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile
import threading
import time

from .settings_contract import DEFAULTS

log = logging.getLogger('vigil.backup')
DATABASE = 'vigil.db'
MANIFEST = 'snapshot-manifest.json'
_RUNTIME_ROOTS = frozenset({'.git', 'tmp', 'logs', 'file_index.db', 'file_index.db-wal',
                            'file_index.db-shm', 'desktop.lock', 'port.txt', MANIFEST,
                            'webview'})
_TRANSIENT_NOTES = frozenset({'tmp', '.oss-store', 'exports'})
_BACKUP_NAME = re.compile(r'vigil-\d{8}-\d{6}(?:-\d{3})?(?:\.db)?\Z')
_SNAPSHOT_LOCK = threading.Lock()
_COPY_BLOCK = 1024 * 1024
_FILE_COLUMNS = (
    ('', "SELECT DISTINCT file FROM clipboard_items WHERE file <> ''"),
    ('memory', "SELECT DISTINCT file FROM screen_frames WHERE file <> ''"),
)
_BLOB_FILES = "SELECT rel_path FROM blobs WHERE download_state = 'present' AND rel_path <> '' AND "


class SnapshotError(ValueError):
    """The selected directory or snapshot cannot be activated safely."""


def _is_link(path: Path) -> bool:
    try:
        entry = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(entry.st_mode) or bool(
        getattr(entry, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _safe_relative(value: str) -> Path | None:
    relative = Path(value.replace('\\', '/'))
    if not relative.parts or relative.anchor or '..' in relative.parts:
        return None
    return relative


def _manifest_items(root: Path, source_db: Path, include_backups: bool):
    excluded = set(_RUNTIME_ROOTS)
    excluded.update({source_db.name, source_db.name + '-wal', source_db.name + '-shm',
                     source_db.name + '-journal'})
    if not include_backups:
        excluded.add('backups')
    for directory, folders, files in os.walk(root, onerror=_raise_walk_error):
        current = Path(directory)
        relative = current.relative_to(root)
        ignored = excluded if not relative.parts else _TRANSIENT_NOTES if relative.parts == ('notes',) else ()
        folders[:] = [name for name in folders if name not in ignored and not _is_link(current / name)]
        for name in files:
            if name in ignored or name.endswith('.part'):
                continue
            path = current / name
            if not _is_link(path) and path.is_file():
                yield path.relative_to(root)


def _raise_walk_error(error):
    raise error


def _digest(stream, destination=None) -> str:
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(_COPY_BLOCK), b''):
        digest.update(block)
        if destination is not None:
            destination.write(block)
    return digest.hexdigest()


def _copy_file(source: Path, target: Path) -> dict:
    with source.open('rb') as original, target.open('xb') as replica:
        checksum = _digest(original, replica)
        size = replica.tell()
    shutil.copystat(source, target)
    return {'size': size, 'sha256': checksum}


def _copy_payload(source_db: Path, staging: Path, include_backups: bool) -> tuple[dict, dict]:
    counts = Counter()
    inventory = {}
    for relative in _manifest_items(source_db.parent, source_db, include_backups):
        target = staging / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        source = source_db.parent / relative
        try:
            inventory[relative.as_posix()] = _copy_file(source, target)
        except FileNotFoundError:
            if source.exists():
                raise
            # 保留期清理可能刚好删缓存帧。数据库引用检查会区分原目录缺件和漏复制。
            log.debug('快照扫描期间源文件已删除：%s', relative)
            if target.exists():
                target.unlink()
            continue
        counts[relative.parts[0]] += 1
    return dict(counts), inventory


def _managed_record_path(value: str, source: Path) -> Path | None:
    original = Path(value)
    if not original.is_absolute():
        return None
    original = original.resolve()
    return original.relative_to(source) if original.is_relative_to(source) else None


def _check_reference(relative: Path, staging: Path, source: Path, missing: list):
    if (staging / relative).is_file():
        return
    original = source / relative
    if original.is_file() and original.resolve().is_relative_to(source):
        raise SnapshotError(f'快照缺少源目录仍存在的文件：{relative.as_posix()}')
    missing.append(relative.as_posix())


def _relocate_path(value, source, target):
    if not isinstance(value, str) or not value:
        return value
    relative = _managed_record_path(value, source)
    return str(target / relative) if relative is not None else value


def _json_object(value, origin):
    if not value:
        return None
    try:
        decoded = json.loads(value)
        return decoded if isinstance(decoded, dict) else None
    except ValueError:
        log.warning('快照中的 %s 无法解析，保留原值', origin)
        return None


def _relocate_media_tasks(conn, source, target):
    def relocate(value):
        return _relocate_path(value, source, target)

    for task_id, path, request_json, result_json in conn.execute('SELECT id, path, request, result FROM media_tasks'):
        request = _json_object(request_json, f'任务 {task_id} 的参数')
        result = _json_object(result_json, f'任务 {task_id} 的结果')
        if request is not None:
            for key in ('paths', 'srcs'):
                if isinstance(request.get(key), list):
                    request[key] = [relocate(value) for value in request[key]]
            if 'target_dir' in request:
                request['target_dir'] = relocate(request['target_dir'])
        if result is not None:
            for key in ('files', 'results'):
                for item in result.get(key) or []:
                    if isinstance(item, dict) and 'path' in item:
                        item['path'] = relocate(item['path'])
            if 'path' in result:
                result['path'] = relocate(result['path'])
        conn.execute('UPDATE media_tasks SET path = ?, request = ?, result = ? WHERE id = ?',
                     (relocate(path),
                      json.dumps(request, ensure_ascii=False) if request is not None else request_json,
                      json.dumps(result, ensure_ascii=False) if result is not None else result_json, task_id))


def _relocate_output_settings(conn, source, target):
    domains = [name for name, config in DEFAULTS.items() if isinstance(config, dict) and 'output_dir' in config]
    markers = ', '.join('?' for _ in domains)
    for key, raw in conn.execute(f'SELECT key, value FROM settings WHERE key IN ({markers})', domains):
        config = _json_object(raw, f'设置 {key}')
        if config is None or 'output_dir' not in config:
            continue
        updated = _relocate_path(config['output_dir'], source, target)
        if updated != config['output_dir']:
            config['output_dir'] = updated
            conn.execute('UPDATE settings SET value = ? WHERE key = ?',
                         (json.dumps(config, ensure_ascii=False), key))


def _check_database(staging: Path, source: Path, relocate_to: Path | None, *,
                    file_source=None, check_files: bool = True) -> dict:
    missing = []
    file_source = file_source or source
    with closing(sqlite3.connect(staging / DATABASE)) as conn, conn:
        if conn.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise SnapshotError('SQLite 快照完整性检查失败')
        tables = {name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if check_files:
            refs = "(refs > 0 OR EXISTS (SELECT 1 FROM inbox_assets i WHERE i.sha256 = blobs.sha256))"
            blob_query = _BLOB_FILES + (refs if 'inbox_assets' in tables else "refs > 0")
            for prefix, query in (*_FILE_COLUMNS, ('', blob_query)):
                for (value,) in conn.execute(query):
                    relative = _safe_relative(value)
                    if relative is None:
                        raise SnapshotError('数据库包含无效的本地文件引用')
                    _check_reference(Path(prefix) / relative, staging, file_source, missing)
        if check_files or relocate_to is not None:
            for record_id, value in conn.execute("SELECT id, path FROM captures WHERE deleted_at = 0 AND path <> ''"):
                relative = _managed_record_path(value, source)
                if relative is None:
                    continue
                if check_files:
                    _check_reference(relative, staging, file_source, missing)
                if relocate_to is not None:
                    conn.execute('UPDATE captures SET path = ? WHERE id = ?',
                                 (str(relocate_to / relative), record_id))
        if relocate_to is not None:
            _relocate_output_settings(conn, source, relocate_to)
            if 'media_tasks' in tables:
                _relocate_media_tasks(conn, source, relocate_to)
        monitors = conn.execute('SELECT COUNT(*) FROM monitors').fetchone()[0]
    return {'monitors': monitors, 'missing': sorted(set(missing))}


def _publish(staging: Path, target: Path, *, keep_empty: bool = False):
    was_empty = target.exists()
    if was_empty:
        target.rmdir()  # 只移除空文件夹；并发添加了文件就拒绝覆盖。
    try:
        staging.rename(target)
    except OSError:
        if was_empty and keep_empty:
            target.mkdir(exist_ok=True)
        raise


def _write_snapshot(storage, target: Path, *, is_move: bool, database_only: bool = False) -> dict:
    source_db = Path(storage.path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.daymark-snapshot-', dir=target.parent) as temp:
        staging = Path(temp) / 'payload'
        staging.mkdir()
        copied, inventory = {}, {}
        if not database_only:
            copied, inventory = _copy_payload(source_db, staging, include_backups=is_move)
        storage.backup_to(str(staging / DATABASE))
        summary = _check_database(staging, source_db.parent, target if is_move else None,
                                  check_files=not database_only)
        with (staging / DATABASE).open('rb') as db_file:
            inventory[DATABASE] = {'size': (staging / DATABASE).stat().st_size,
                                   'sha256': _digest(db_file)}
        manifest = {'format': 1, 'database_only': database_only, 'created_at': int(time.time() * 1000),
                    'source': str(source_db.parent), 'copied': copied, 'files': inventory, **summary}
        (staging / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        _publish(staging, target, keep_empty=is_move)
    return {k: v for k, v in manifest.items() if k != 'files'}


def _new_directory(storage, destination: str) -> tuple[Path, Path]:
    requested = Path(destination)
    if requested.exists() and _is_link(requested):
        raise SnapshotError('请选择实际文件夹')
    target = requested.resolve()
    source = Path(storage.path).resolve().parent
    if target == source or target.is_relative_to(source) or source.is_relative_to(target):
        raise SnapshotError('新目录需要独立于当前数据目录')
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise SnapshotError('请选择空文件夹保存迁移数据')
    return source, target


def move_snapshot(storage, destination: str) -> dict:
    source, target = _new_directory(storage, destination)
    if not _SNAPSHOT_LOCK.acquire(blocking=False):
        raise SnapshotError('已有备份或迁移正在进行')
    try:
        result = _write_snapshot(storage, target, is_move=True)
    finally:
        _SNAPSHOT_LOCK.release()
    return {**result, 'target': str(target), 'old_dir': str(source)}


def _backup_root(storage) -> Path:
    root = Path(storage.path).resolve().parent / 'backups'
    if _is_link(root) or (root.exists() and not root.is_dir()):
        raise SnapshotError('备份目录需要是本机数据目录内的实际文件夹')
    return root


def _backup_paths(root: Path) -> list[Path]:
    if not root.exists():
        return []
    snapshots = [p for p in root.iterdir() if _BACKUP_NAME.fullmatch(p.name) and not _is_link(p)
                 and (p.is_file() or (p / MANIFEST).is_file())]
    return sorted(snapshots, key=lambda path: path.stat().st_mtime)


DEFAULT_BACKUP_KEEP = 4


def _prune_old_backups(root: Path, existing: list[Path], keep_previous: int) -> None:
    """保留最近 keep_previous 份旧快照（加上刚写入的新快照，总共保留 keep_previous + 1 份）。"""
    keep_n = max(0, int(keep_previous))
    to_remove = existing[:-keep_n] if keep_n > 0 else list(existing)
    for expired in to_remove:
        try:
            if expired.is_dir():
                if expired.resolve().parent == root.resolve() and not _is_link(expired):
                    shutil.rmtree(expired)
            else:
                expired.unlink()
        except OSError:
            log.warning('清理历史备份失败：%s', expired, exc_info=True)


def _scheduled_backup(storage, *, keep: int | None = None) -> Path | None:
    root = _backup_root(storage)
    root.mkdir(exist_ok=True)
    snapshots = _backup_paths(root)
    if snapshots and time.time() - snapshots[-1].stat().st_mtime < 7 * 86400:
        return None
    if keep is None:
        app_cfg = storage.get_setting('app', {}) or {}
        try:
            keep = max(1, min(20, int(app_cfg.get('backup_keep', DEFAULT_BACKUP_KEEP))))
        except (TypeError, ValueError):
            keep = DEFAULT_BACKUP_KEEP
    target = root / f'vigil-{datetime.now():%Y%m%d-%H%M%S}'
    _write_snapshot(storage, target, is_move=False, database_only=True)
    # 先发布新快照再滚动清理超出保留份数的更早快照，保证写失败时旧副本完好。
    _prune_old_backups(root, snapshots, keep_previous=max(0, keep - 1))
    return target


def scheduled_backup(storage, *, keep: int | None = None) -> Path | None:
    if not _SNAPSHOT_LOCK.acquire(blocking=False):
        return None  # 当前快照完成后，下次调度检查会再确认是否需要备份。
    try:
        return _scheduled_backup(storage, keep=keep)
    finally:
        _SNAPSHOT_LOCK.release()


def create_manual_backup(storage, *, database_only: bool = False, keep: int = 6) -> dict:
    """立即创建一份本地备份（可选含笔记/收件箱附件），并按 keep 份滚动保留。"""
    if not _SNAPSHOT_LOCK.acquire(blocking=False):
        raise SnapshotError('已有备份或迁移正在进行')
    try:
        root = _backup_root(storage)
        root.mkdir(exist_ok=True)
        snapshots = _backup_paths(root)
        base_name = f'vigil-{datetime.now():%Y%m%d-%H%M%S}'
        target = root / base_name
        seq = 1
        while target.exists():
            target = root / f'{base_name}-{seq:03d}'
            seq += 1
        meta = _write_snapshot(storage, target, is_move=False, database_only=database_only)
        _prune_old_backups(root, snapshots, keep_previous=max(0, int(keep) - 1))
        return {'id': target.name, 'path': str(target), **meta}
    finally:
        _SNAPSHOT_LOCK.release()


def list_backups(storage) -> list[dict]:
    return [{'id': path.name, 'legacy': path.is_file(), 'created_at': int(path.stat().st_mtime * 1000)}
            for path in reversed(_backup_paths(_backup_root(storage)))]


def _read_backup(storage, backup_id: str) -> tuple[Path, dict]:
    if not isinstance(backup_id, str) or not _BACKUP_NAME.fullmatch(backup_id):
        raise SnapshotError('无效的备份编号')
    backup = _backup_root(storage) / backup_id
    if not backup.exists() or _is_link(backup):
        raise SnapshotError('备份不存在')
    if backup.is_file():
        return backup, {}
    manifest = backup / MANIFEST
    try:
        if _is_link(manifest):
            raise SnapshotError('备份清单必须是本地文件')
        metadata = json.loads(manifest.read_text(encoding='utf-8'))
        if (not isinstance(metadata, dict) or metadata.get('format') != 1
                or not isinstance(metadata.get('files'), dict) or DATABASE not in metadata['files']
                or not isinstance(metadata.get('source'), str)
                or not Path(metadata['source']).is_absolute()):
            raise SnapshotError('无法识别备份清单')
        if metadata.get('database_only') is True and metadata['files'].keys() != {DATABASE}:
            raise SnapshotError('仅数据库备份的清单不符合预期')
        return backup, metadata
    except (OSError, json.JSONDecodeError) as exc:
        raise SnapshotError('备份清单无法读取') from exc


def _check_backup_files(backup: Path, inventory: dict, staging: Path | None = None) -> list[str]:
    problems = []
    for name, expected in inventory.items():
        relative = _safe_relative(name)
        if relative is None or not isinstance(expected, dict):
            problems.append(name)
            continue
        original = backup / relative
        try:
            if _is_link(original) or not original.resolve().is_relative_to(backup):
                problems.append(name)
                continue
            if staging is None:
                with original.open('rb') as stream:
                    record = {'size': original.stat().st_size, 'sha256': _digest(stream)}
            else:
                target = staging / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                record = _copy_file(original, target)
        except OSError:
            log.debug('读取备份文件失败：%s', name, exc_info=True)
            problems.append(name)
            continue
        if record != expected:
            problems.append(name)
    return problems


def preview_backup(storage, backup_id: str) -> dict:
    backup, metadata = _read_backup(storage, backup_id)
    if not metadata:
        with closing(sqlite3.connect(f'{backup.as_uri()}?mode=ro', uri=True)) as conn:
            healthy = conn.execute('PRAGMA quick_check').fetchall() == [('ok',)]
        return {'legacy': True, 'can_restore': False, 'database_ok': healthy, 'problems': []}
    problems = _check_backup_files(backup, metadata['files'])
    return {'legacy': False, 'database_only': metadata.get('database_only') is True,
            'can_restore': not problems, 'problems': problems,
            'copied': metadata.get('copied', {}), 'missing': metadata.get('missing', []),
            'created_at': metadata.get('created_at')}


def restore_backup(storage, backup_id: str, destination: str) -> dict:
    _source, target = _new_directory(storage, destination)
    if not _SNAPSHOT_LOCK.acquire(blocking=False):
        raise SnapshotError('已有备份或迁移正在进行')
    try:
        backup, metadata = _read_backup(storage, backup_id)
        if not metadata:
            raise SnapshotError('旧版备份只含 SQLite 文件，无法作为完整备份恢复')
        return _restore_to_directory(backup, metadata, target)
    finally:
        _SNAPSHOT_LOCK.release()


def _restore_to_directory(backup: Path, metadata: dict, target: Path) -> dict:
    database_only = metadata.get('database_only') is True
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.daymark-restore-', dir=target.parent) as directory:
        staging = Path(directory) / 'payload'
        staging.mkdir()
        problems = _check_backup_files(backup, metadata['files'], staging)
        if problems:
            raise SnapshotError(f'备份含缺失或已损坏的文件：{problems[0]}')
        summary = _check_database(staging, Path(metadata['source']), target,
                                  file_source=backup, check_files=not database_only)
        _publish(staging, target, keep_empty=True)
    return {'target': str(target), 'database_only': database_only, **summary}
