"""笔记 Markdown 归档：读取 storage 快照，流式写 ZIP，不依赖可选包。"""
import json
import hashlib
import logging
import os
import re
import zipfile
from urllib.parse import quote

from . import notes as notes_mod
from .note_links import transform_links

log = logging.getLogger("vigil.note_export")
_NOTE_URL = re.compile(r"/api/notes/file/([0-9a-f]{64})(?![0-9a-f])")


def _note_filename(title, uid):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title or "无标题")
    stem = stem.strip(" .")[:80] or "无标题"
    safe_uid = hashlib.sha256(uid.encode("utf-8")).hexdigest()[:16]
    return f"{stem}-{safe_uid}.md"


def _snapshot(storage, note_uids=None):
    """一次持锁取正文与附件清单，避免分页时遗漏并发修改的笔记。"""
    with storage._lock:
        notes = [dict(row) for row in storage._db.execute(
            "SELECT uid, title, body, tags, folder, day, pinned, created_at, updated_at "
            "FROM notes WHERE deleted_at IS NULL ORDER BY created_at, uid")]
        attachments = [dict(row) for row in storage._db.execute(
            "SELECT a.note_uid, a.sha256, a.name, a.kind, b.rel_path, b.ext "
            "FROM attachments a JOIN notes n ON n.uid = a.note_uid "
            "LEFT JOIN blobs b ON b.sha256 = a.sha256 "
            "WHERE n.deleted_at IS NULL AND a.deleted_at IS NULL")]
    if note_uids is not None:
        selected = set(note_uids)
        notes = [note for note in notes if note["uid"] in selected]
        attachments = [item for item in attachments if item["note_uid"] in selected]
    return notes, attachments


def export_single_note(storage, target, uid):
    """导出原始 Markdown；附件仍使用应用内地址。"""
    notes, attachments = _snapshot(storage, [uid])
    if not notes:
        raise ValueError("笔记不存在或已删除")
    note = notes[0]
    with open(target, "w", encoding="utf-8", newline="\n") as output:
        output.write(note["body"] or "")
    return {"notes": 1, "attachments": len(attachments), "missing": 0,
            "filename": _note_filename(note["title"], uid)}


def export_notes(storage, target, should_stop=None, progress=None, note_uids=None):
    """写入归档并返回统计；缺字节写入清单，读写错误则让调用方报失败。"""
    notes, attachments = _snapshot(storage, note_uids)
    assets, missing, links = {}, [], {}
    for attachment in attachments:
        sha = attachment["sha256"]
        path = notes_mod.blob_abspath(storage, attachment.get("rel_path") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", sha or "") or not path or not os.path.isfile(path):
            missing.append({"note_uid": attachment["note_uid"], "sha256": sha,
                            "name": attachment["name"]})
            log.warning("笔记导出缺少本机附件 %s (%s)", sha, attachment["note_uid"])
            continue
        name = f"attachments/{sha}{notes_mod.sanitize_ext(attachment.get('ext'))}"
        assets[sha] = (path, name)
        links[(attachment["note_uid"], sha)] = name
    manifest = {"format": 1, "notes": [], "missing_attachments": missing}
    paths = {note["uid"]: _note_filename(note["title"], note["uid"]) for note in notes}
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
        for index, note in enumerate(notes):
            if should_stop and should_stop():
                raise InterruptedError("笔记导出已取消")
            uid = note["uid"]
            body = _NOTE_URL.sub(lambda m: links.get((uid, m.group(1)), m.group(0)),
                                 note.pop("body") or "")
            body = transform_links(body, lambda link, target: (
                link.rsplit('](#/notes/', 1)[0] + '](' + quote(paths[target]) + ')'
                if target in paths else link))
            note["path"] = paths[uid]
            archive.writestr(note["path"], body.encode("utf-8"))
            manifest["notes"].append(note)
            if progress:
                progress(index + 1, len(notes) + len(assets))
        for index, (path, name) in enumerate(assets.values()):
            if should_stop and should_stop():
                raise InterruptedError("笔记导出已取消")
            with open(path, "rb") as source, archive.open(name, "w", force_zip64=True) as dest:
                while True:
                    if should_stop and should_stop():
                        raise InterruptedError("笔记导出已取消")
                    block = source.read(1024 * 1024)
                    if not block:
                        break
                    dest.write(block)
            if progress:
                progress(len(notes) + index + 1, len(notes) + len(assets))
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return {"notes": len(notes), "attachments": len(assets), "missing": len(missing)}
