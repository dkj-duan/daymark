"""跨设备同步：快照 push / pull + LWW 合并 + 附件上传下载队列。

云上对象布局（每台设备只写自己的那一个对象 → 天然无并发写冲突）：
  <prefix>/<space_id>/v1/meta.json                     空间元信息 + format 版本
  <prefix>/<space_id>/v1/devices/<device_id>.json      该设备全量快照（gzip）
  <prefix>/<space_id>/v1/files/<aa>/<bb>/<sha>         内容寻址附件

全量快照不做增量日志：1000 篇笔记 gzip 后约几百 KB，换掉"日志截断 / 游标回退 /
事件重放"这一整类事故；新设备填好密钥 LIST 一下就能发现已有空间，不需要扫码。

合并语义（本模块唯一"错了会丢用户数据"的地方，因此 merge_rows 是不碰
storage 的纯函数，用表驱动测试覆盖）：
- 胜出 = max((rev_at, device_id))，LWW；rev_at 是混合逻辑钟，本机时钟被
  NTP 回拨也不会把新写"退回"旧写之前；
- 跨设备写入覆盖本机编辑时，用版本历史识别已包含本机编辑的后续版本。
  无法确认历史时先保存本机旧版本，UI 顶栏提供版本对照入口；
- 删除是一次普通写（墓碑参与同一 LWW 比较），墓碑永不清理——宁可多存
  几十字节，也不赌"离线机器复活已删笔记"这类经典坑。

线程纪律：Storage 是单连接全串行，这里持锁期间绝不做网络 I/O；
hash 阶段完全脱离锁；分片并发出 oss2 自己做。
"""
import gzip
import json
import logging
import os
import threading

from .storage import now_ms, to_int
from .storage.note_lineage import read_ancestry

log = logging.getLogger("vigil.sync")

SNAPSHOT_FORMAT = 4      # 4 = 可选扩展 todos/proxy_rules/auto_tasks/ssh_snips；3 = gh_favs；2 = countdowns
PROGRESS_STALE_MS = 5 * 60_000

ALL_SYNC_MODULES = ("notes", "uploads", "countdowns", "gh_favs",
                    "todos", "proxy_rules", "auto_tasks", "ssh_snips")

DEFAULT_SYNC = {
    "enabled": False,
    "provider": "oss",
    "region": "oss-cn-hangzhou",
    "bucket": "",
    "prefix": "daymark",
    "space_id": "default",
    "webdav_url": "",
    "webdav_user": "",
    "image_pull_max_mb": 20,          # ≤该大小的图片拉取时自动补；视频/大图手动
    "auto_sync": False,               # 自动同步：脏了自动 push，按间隔自动 pull
    "auto_sync_sec": 300,             # 自动拉取间隔（秒），钳制见 settings()
    "modules": list(ALL_SYNC_MODULES),
}


class SnapshotError(Exception):
    """快照不可用（格式过新 / 内容损坏）。"""


def settings(storage) -> dict:
    raw = storage.get_setting("sync", {}) or {}
    if not isinstance(raw, dict):
        raw = {}
    out = {**DEFAULT_SYNC, **{k: v for k, v in raw.items() if v is not None}}
    try:
        out["image_pull_max_mb"] = max(0, min(2048, int(out["image_pull_max_mb"])))
    except (TypeError, ValueError):
        out["image_pull_max_mb"] = 20
    try:
        out["auto_sync_sec"] = max(60, min(3600, int(out["auto_sync_sec"])))
    except (TypeError, ValueError):
        out["auto_sync_sec"] = 300
    return out


def cfg_ready(cfg: dict) -> tuple:
    """(是否可用, 缺什么的人话)。"""
    provider = (cfg.get("provider") or "oss").strip()
    if provider == "webdav":
        if not (cfg.get("webdav_url") or "").strip():
            return False, "还没有填写 WebDAV 地址：到 设置 → 云同步 填写"
        if not (cfg.get("webdav_user") or "").strip() or not (cfg.get("webdav_password") or "").strip():
            return False, "缺少 WebDAV 账号或密码：到 设置 → 云同步 填写"
        return True, ""
    if not (cfg.get("bucket") or "").strip():
        return False, "还没有配置云存储：到 设置 → 数据与隐私 → 云同步 填写桶与密钥"
    if not (cfg.get("access_key_id") or "").strip() \
            or not (cfg.get("access_key_secret") or "").strip():
        return False, "缺少 AccessKey：到 设置 → 数据与隐私 → 云同步 填写"
    return True, ""


def auto_sync_on(storage) -> bool:
    """自动同步总判定（唯一入口）：开关开启且云配置就绪。
    调度器心跳与上传完成触发都走这里，别处不要再拼同样的条件。"""
    cfg = settings(storage)
    return bool(cfg.get("auto_sync")) and cfg_ready(cfg)[0]


def device_id(storage) -> str:
    """本机在同步空间里的身份（实现在 Storage.sync_device_id，写入侧也要盖戳）。"""
    return storage.sync_device_id()


# ---------- 云端对象键 ----------

def root_prefix(cfg: dict) -> str:
    prefix = (cfg.get("prefix") or "daymark").strip("/")
    space = (cfg.get("space_id") or "default").strip("/")
    return f"{prefix}/{space}/v1"


def device_key(cfg: dict, device: str) -> str:
    return f"{root_prefix(cfg)}/devices/{device}.json"


def meta_key(cfg: dict) -> str:
    return f"{root_prefix(cfg)}/meta.json"


def file_key(cfg: dict, sha256: str) -> str:
    return f"{root_prefix(cfg)}/files/{sha256[:2]}/{sha256[2:4]}/{sha256}"


def discover_spaces(client, cfg: dict) -> list:
    """LIST <prefix>/ 找云端已有空间：新设备一键恢复的第一步。"""
    prefix = (cfg.get("prefix") or "daymark").strip("/") + "/"
    out = []
    for d in client.list_dirs(prefix):
        sp = d[len(prefix):].strip("/")
        if sp and "/" not in sp:
            out.append(sp)
    return sorted(out)


def clean_cloud(client, cfg: dict) -> int:
    """清空本空间云端对象（用户手动确认后才调用）。只删云端，本机不动。"""
    root = root_prefix(cfg)
    n = 0
    for key in client.list_keys(root, limit=100_000):
        client.delete_object(key)
        n += 1
    return n


# ---------- 进度（全局单槽：同一时刻只有一轮同步在跑，单飞锁保证） ----------

_PROGRESS = {"kind": "", "status": "idle", "phase": "", "percent": 0,
             "bytes_done": 0, "bytes_total": 0, "message": "", "updated_at": 0}
_PROGRESS_LOCK = threading.Lock()


def set_progress(kind: str = "", status: str = "running", phase: str = "",
                 percent: int = 0, bytes_done: int = 0, bytes_total: int = 0,
                 message: str = ""):
    with _PROGRESS_LOCK:
        _PROGRESS.update(kind=kind, status=status, phase=phase,
                         percent=int(percent or 0), bytes_done=int(bytes_done or 0),
                         bytes_total=int(bytes_total or 0), message=message,
                         updated_at=now_ms())


def get_progress() -> dict:
    with _PROGRESS_LOCK:
        p = dict(_PROGRESS)
    if p["status"] == "running" and now_ms() - (p["updated_at"] or 0) > PROGRESS_STALE_MS:
        p["status"] = "stale"   # 卡死的任务别让前端一直转圈
    return p


# ---------- 快照 ----------

def build_snapshot(storage, device: str, space_id: str) -> dict:
    snap = {"format": SNAPSHOT_FORMAT, "app": "daymark",
            "device_id": device, "space_id": space_id, "generated_at": now_ms()}
    cfg = settings(storage)
    mods = set(cfg.get("modules") or ALL_SYNC_MODULES)
    snap.update(storage.snapshot_rows())
    # v4 可选扩展域（不含任何明文密码/私钥/API Key）
    if "todos" in mods and hasattr(storage, "todos"):
        open_todos = storage.todos(view="all", limit=350) or []
        done_todos = storage.todos(view="done", limit=150) or []
        snap["todos"] = [
            {
                "title": t.get("title", ""),
                "notes": t.get("notes", ""),
                "subtasks": t.get("subtasks", "[]"),
                "done": bool(t.get("done")),
                "priority": int(t.get("priority", 1) if isinstance(t.get("priority"), int) else 1),
                "tags": t.get("tags", ""),
                "due_at": t.get("due_at"),
                "remind_at": t.get("remind_at"),
                "repeat": t.get("repeat", ""),
                "pinned": bool(t.get("pinned")),
                "source": t.get("source", "manual"),
                "source_note_uid": t.get("source_note_uid", ""),
                "created_at": int(t.get("created_at") or 0),
                "updated_at": int(t.get("updated_at") or 0),
                "completed_at": t.get("completed_at"),
            }
            for t in (*open_todos, *done_todos)
        ]
    if "proxy_rules" in mods and hasattr(storage, "list_proxy_rules"):
        snap["proxy_rules"] = [
            {k: v for k, v in r.items() if k not in ("id", "created_at", "updated_at")}
            for r in (storage.list_proxy_rules() or [])
        ]
    if "ssh_snips" in mods and hasattr(storage, "list_ssh_snips"):
        snap["ssh_snips"] = [
            {"name": s.get("name", ""), "command": s.get("command", "")}
            for s in (storage.list_ssh_snips() or [])
        ]
    if "auto_tasks" in mods and hasattr(storage, "list_auto_tasks"):
        snap["auto_tasks"] = [
            {
                "name": t.get("name", ""),
                "goal": t.get("goal", ""),
                "schedule": t.get("schedule") or {"kind": "daily", "time": "09:00"},
                "graph": t.get("graph") or {"nodes": [], "edges": []},
                "updated_at": int(t.get("updated_at") or 0),
            }
            for t in (storage.list_auto_tasks() or [])
        ]
    # 本机写（device_id 为空）在快照里盖上设备戳：对端才能判"谁的写"、
    # LWW 平局才有 tie-break。只改快照不动本库（库里 '' 永远表示"我的写"）。
    for r in snap["notes"]:
        if not r.get("device_id"):
            r["device_id"] = device
    for a in snap["attachments"]:
        if not a.get("device_id"):
            a["device_id"] = device
    for c in snap.get("countdowns") or []:
        if not c.get("device_id"):
            c["device_id"] = device
    for f in snap.get("gh_favs") or []:
        if not f.get("device_id"):
            f["device_id"] = device
    for u in snap.get("uploads") or []:
        if not u.get("device_id"):
            u["device_id"] = device
    return snap


def snapshot_bytes(snap: dict) -> bytes:
    return gzip.compress(json.dumps(snap, ensure_ascii=False).encode("utf-8"))


def parse_snapshot(data: bytes) -> dict:
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    try:
        snap = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise SnapshotError(f"云端快照不是合法 JSON：{e}") from e
    if not isinstance(snap, dict) or "notes" not in snap:
        raise SnapshotError("云端快照内容不合法")
    try:
        fmt = int(snap.get("format") or 0)
    except (TypeError, ValueError):
        fmt = 0
    if fmt > SNAPSHOT_FORMAT:
        raise SnapshotError(
            f"云端快照格式（{fmt}）比本机支持的（{SNAPSHOT_FORMAT}）新，"
            "请先升级日迹再拉取，否则旧版本会把新字段弄丢")
    return snap


# ---------- 合并（纯函数） ----------

def note_content(row: dict) -> tuple:
    """参与冲突判定的用户可见内容。"""
    return (row.get("title") or "", row.get("body") or "", row.get("tags") or "",
            row.get("folder") or "", row.get("day") or "", bool(row.get("pinned")))


def countdown_content(row: dict) -> tuple:
    """倒数日的冲突判定内容（没有正文，字段少）。"""
    return (row.get("title") or "", row.get("day") or "", row.get("kind") or "",
            row.get("note") or "", row.get("cover_sha") or "",
            int(row.get("remind") or 0), row.get("remind_at") or "")


def fav_content(row: dict) -> tuple:
    """收藏的冲突判定内容：元数据与 AI 解读都算用户可见内容。"""
    return (row.get("name") or "", row.get("desc") or "", row.get("url") or "",
            to_int(row.get("stars")), row.get("lang") or "",
            row.get("topics") or "[]", row.get("ai") or "")


def _lww_key(row: dict) -> tuple:
    # rev_at 过 to_int：对端/本机脏行可能是日期字符串，直接 int() 会让
    # merge_rows（纯函数、拉取第一步）抛 ValueError 打死整轮 pull
    return (to_int(row.get("rev_at")), str(row.get("device_id") or ""))


def merge_rows(local_by_uid: dict, remote_rows: list, my_device: str = "",
               content=note_content, id_key: str = "uid") -> dict:
    """LWW 合并计划（纯函数，不碰 storage）。

    my_device：本机在同步空间的设备 ID；device_id 为空串的行也视为本机写
    （本地编辑会清空 device_id）。冲突只在"本机写 vs 别的设备写"之间判定——
    两台远端设备的时间线差异会在它们各自的拉取里判，不归我操心。

    id_key：行的跨设备身份字段。笔记/倒数日/附件是 uid；收藏用 repo
    （id 是各机自增，不能当身份）。

    返回 {"apply": [远端行]， "conflicts": [{uid, local, remote}], "skipped": n}。
    调用方（apply_merge）先把冲突的本地版写进 note_revisions，再逐条落远端行。
    """
    plan = {"apply": [], "conflicts": [], "skipped": 0}
    for rem in remote_rows:
        uid = rem.get(id_key)
        if not uid:
            continue
        loc = local_by_uid.get(uid)
        if loc is None:
            plan["apply"].append(rem)
            continue
        same_state = (content(loc) == content(rem)
                      and bool(loc.get("deleted_at")) == bool(rem.get("deleted_at")))
        if _lww_key(loc) == _lww_key(rem) and same_state:
            plan["skipped"] += 1          # 同一次写入的两份拷贝：幂等
            continue
        if _lww_key(loc) >= _lww_key(rem):
            plan["skipped"] += 1          # 远端是旧版本
            continue
        loc_mine = (loc.get("device_id") or "") in ("", my_device)
        rem_mine = (rem.get("device_id") or "") == my_device
        preserve = (content is note_content and loc_mine and not rem_mine
                    and not same_state and loc.get("deleted_at") is None
                    and list(_lww_key(loc)) not in read_ancestry(rem.get("ancestry")))
        if preserve:
            plan["conflicts"].append({"uid": uid, "local": loc, "remote": rem})
        plan["apply"].append(rem)
    return plan


def merge_remote_favorites(storage, remote_rows: list, local_by_repo: dict,
                           device: str) -> int:
    """收藏逐条 LWW 落库（与倒数日同口径：远端更新者胜，不留版本历史）。
    返回应用条数；local_by_repo 随应用结果更新，供下一台设备的快照比较。"""
    applied = 0
    for fav in remote_rows or []:
        plan = merge_rows(local_by_repo, [fav], my_device=device,
                          content=fav_content, id_key="repo")
        for row in plan["apply"]:
            storage.apply_remote_fav(row)
            local_by_repo[row["repo"]] = row
            applied += 1
    return applied


def apply_merge(storage, plan: dict) -> tuple:
    """把 merge_rows 的计划落库：冲突本地版进 note_revisions，远端行覆盖。
    返回 (应用行数, 冲突摘要列表)。"""
    infos = []
    for c in plan.get("conflicts") or []:
        rid = storage.add_note_revision(c["local"], reason="conflict")
        infos.append({
            "uid": c["uid"],
            "title": (c["local"].get("title")
                      or c["remote"].get("title") or "无标题")[:60],
            "revision_id": rid,
        })
    n = 0
    for row in plan.get("apply") or []:
        storage.apply_remote_note(row)
        n += 1
    return n, infos


# ---------- 推 / 拉 ----------

def is_dirty(storage) -> bool:
    """本机是否有没推上去的改动（笔记/附件/文件库/倒数日/收藏）。

    只算「本机写」：拉取落库的远端行（device_id 是别的设备）已经在云端，
    再按它的 updated_at 判脏会让刚拉完的界面一直显示待上传。附件另有坑：
    远端只带元数据的 blob 是 upload_state=local / download_state=missing，
    本机没有字节可传，必须和 blob_state_counts 一样加 present 条件。
    """
    last = to_int(storage.get_sync_state("last_push_at"))
    return storage.has_sync_changes(last, storage.sync_device_id())


def run_push(storage, client, cfg: dict) -> dict:
    set_progress(kind="push", phase="snapshot", percent=5)
    device = device_id(storage)
    space = (cfg.get("space_id") or "default").strip("/")
    snap = build_snapshot(storage, device, space)
    data = snapshot_bytes(snap)
    key = device_key(cfg, device)
    # 对象键只属于本设备：整快照覆盖写，写一半失败下次重来，无需临时对象
    set_progress(kind="push", phase="upload", percent=30,
                 bytes_done=len(data), bytes_total=len(data), message=key)
    client.put_object(key, data)
    mk = meta_key(cfg)
    try:
        if not client.object_exists(mk):
            client.put_object(mk, json.dumps({
                "app": "daymark", "space_id": space, "format": SNAPSHOT_FORMAT,
                "created_at": now_ms(), "creator": device,
            }, ensure_ascii=False).encode("utf-8"))
    except Exception as e:      # meta 写失败不影响快照已推上的事实
        log.warning("meta.json 写入失败：%s", e)
    # 水位取快照生成时刻：上传期间（T0–T1）被编辑的行 updated_at 可能 < now，
    # 若盖 now 会被 is_dirty 误判为已同步而漏推到下一轮才带上。
    storage.set_sync_state("last_push_at", int(snap.get("generated_at") or now_ms()))
    n_notes = sum(1 for n in snap["notes"] if n.get("deleted_at") is None)
    n_notes_del = len(snap["notes"]) - n_notes
    storage.set_sync_state("last_push_count", n_notes)
    storage.set_sync_state("last_push_bytes", len(data))
    storage.set_sync_state("last_error", "")
    # uploads 用 0/NULL 表示未删除；gh_favs 与 notes 用 NULL 表示未删除
    n_files = sum(1 for u in snap.get("uploads") or [] if not u.get("deleted_at"))
    n_favs = sum(1 for f in snap.get("gh_favs") or []
                 if f.get("deleted_at") is None)
    push_msg = (f"{n_notes} 篇笔记"
                + (f"（含 {n_notes_del} 条回收站/删除同步记录）" if n_notes_del else "")
                + (f"、{n_files} 条文件记录" if n_files else "")
                + (f"、{n_favs} 个收藏" if n_favs else "")
                + f" · {len(data)} 字节")
    set_progress(kind="push", status="done", phase="done", percent=100,
                 bytes_done=len(data), bytes_total=len(data), message=push_msg)
    log.info("快照已推送：%s（%s 篇笔记/%s 条删除记录、%s 条文件记录、%s 个收藏，gzip %s 字节）",
             key, n_notes, n_notes_del, n_files, n_favs, len(data))
    return {"notes": n_notes, "notes_deleted": n_notes_del, "files": n_files,
            "favs": n_favs, "bytes": len(data), "key": key}


def _pull_snapshot(storage, snap, device):
    """读取、对照和落库在同一事务内，网络等待留在调用方。"""
    notes = snap.get("notes") or []
    countdowns = snap.get("countdowns") or []
    favorites = snap.get("gh_favs") or []
    with storage.transaction():
        local = storage.sync_snapshot_lookup("notes", notes)
        plan = merge_rows(local, notes, my_device=device)
        applied, conflicts = apply_merge(storage, plan)
        storage.append_sync_conflicts(conflicts)
        local_cd = storage.sync_snapshot_lookup("countdowns", countdowns)
        cd_rows = merge_rows(local_cd, countdowns, my_device=device, content=countdown_content)["apply"]
        for row in cd_rows:
            storage.apply_remote_countdown(row)
        local_fav = storage.sync_snapshot_lookup("gh_favs", favorites)
        fav_applied = merge_remote_favorites(storage, favorites, local_fav, device)
        for attachment in snap.get("attachments") or []:
            storage.apply_remote_attachment(attachment)
        storage.merge_remote_blobs(snap.get("blobs") or [])
        files = storage.merge_remote_uploads(snap.get("uploads") or [])
        # v4 可选扩展域幂等合并（按自然键去重，不覆写本机密钥）
        _merge_v4_extras(storage, snap)
    return applied, len(conflicts), len(cd_rows), fav_applied, files


def _merge_v4_extras(storage, snap: dict):
    cfg = settings(storage)
    mods = set(cfg.get("modules") or ALL_SYNC_MODULES)
    if "todos" in mods and snap.get("todos") and hasattr(storage, "todos"):
        local_all = [
            *(storage.todos(view="all", limit=500) or []),
            *(storage.todos(view="done", limit=300) or []),
        ]
        by_created = {}
        by_due = {}
        for lt in local_all:
            tt = str(lt.get("title") or "").strip()
            if not tt:
                continue
            ca = int(lt.get("created_at") or 0)
            if ca:
                by_created[(tt, ca)] = lt
            by_due[(tt, str(lt.get("due_at") or ""))] = lt

        for t in snap["todos"]:
            title = str(t.get("title") or "").strip()
            if not title:
                continue
            r_created = int(t.get("created_at") or 0)
            r_updated = int(t.get("updated_at") or 0)
            r_due = t.get("due_at")
            r_pri = t.get("priority", 1)
            if not isinstance(r_pri, int):
                r_pri = {"low": 0, "normal": 1, "high": 2}.get(str(r_pri).lower(), 1)
            local = (by_created.get((title, r_created)) if r_created else None) or by_due.get((title, str(r_due or "")))
            if local is None:
                tid = storage.add_todo(
                    title,
                    notes=t.get("notes") or "",
                    subtasks=t.get("subtasks") or "[]",
                    priority=r_pri,
                    tags=t.get("tags") or "",
                    due_at=r_due,
                    remind_at=t.get("remind_at"),
                    repeat=t.get("repeat") or "",
                    pinned=bool(t.get("pinned")),
                    source=t.get("source") or "sync",
                    source_note_uid=t.get("source_note_uid") or "",
                )
                if t.get("done") and hasattr(storage, "apply_remote_todo_patch"):
                    storage.apply_remote_todo_patch(
                        tid,
                        notes=t.get("notes") or "",
                        subtasks=t.get("subtasks") or "[]",
                        priority=r_pri,
                        tags=t.get("tags") or "",
                        due_at=r_due,
                        remind_at=t.get("remind_at"),
                        repeat=t.get("repeat") or "",
                        pinned=bool(t.get("pinned")),
                        done=True,
                        completed_at=t.get("completed_at") or r_updated or now_ms(),
                        updated_at=r_updated or now_ms(),
                    )
                stub = {"id": tid, "title": title, "created_at": r_created, "updated_at": r_updated, "due_at": r_due}
                if r_created:
                    by_created[(title, r_created)] = stub
                by_due[(title, str(r_due or ""))] = stub
            elif r_updated > int(local.get("updated_at") or 0) and hasattr(storage, "apply_remote_todo_patch"):
                # LWW 合并：远端更新更晚时同步完成态、子任务、优先级、标签、截止与置顶
                storage.apply_remote_todo_patch(
                    int(local["id"]),
                    notes=t.get("notes") or "",
                    subtasks=t.get("subtasks") or "[]",
                    priority=r_pri,
                    tags=t.get("tags") or "",
                    due_at=r_due,
                    remind_at=t.get("remind_at"),
                    repeat=t.get("repeat") or "",
                    pinned=bool(t.get("pinned")),
                    done=bool(t.get("done")),
                    completed_at=(t.get("completed_at") or r_updated) if t.get("done") else None,
                    updated_at=r_updated,
                )
                local["updated_at"] = r_updated
    if "proxy_rules" in mods and snap.get("proxy_rules") and hasattr(storage, "list_proxy_rules"):
        existing = {(r.get("name"), r.get("rule_type") or r.get("kind"), r.get("pattern"))
                    for r in (storage.list_proxy_rules() or [])}
        for r in snap["proxy_rules"]:
            rtype = r.get("rule_type") or r.get("kind")
            key = (r.get("name"), rtype, r.get("pattern"))
            if key not in existing:
                rule_in = dict(r)
                if rtype and not rule_in.get("rule_type"):
                    rule_in["rule_type"] = rtype
                storage.add_proxy_rule(rule_in)
                existing.add(key)
    if "ssh_snips" in mods and snap.get("ssh_snips") and hasattr(storage, "list_ssh_snips"):
        existing = {(s.get("name"), s.get("command"))
                    for s in (storage.list_ssh_snips() or [])}
        for s in snap["ssh_snips"]:
            key = (s.get("name"), s.get("command"))
            if key[0] and key[1] and key not in existing:
                storage.add_ssh_snip(key[0], key[1])
                existing.add(key)
    if "auto_tasks" in mods and snap.get("auto_tasks") and hasattr(storage, "list_auto_tasks") and hasattr(storage, "add_auto_task"):
        by_name = {str(t.get("name") or "").strip(): t
                   for t in (storage.list_auto_tasks() or [])}
        for t in snap["auto_tasks"]:
            name = str(t.get("name") or "").strip()
            if not name:
                continue
            local = by_name.get(name)
            if local is None:
                storage.add_auto_task(
                    name=name, goal=t.get("goal") or "",
                    schedule=t.get("schedule") or {"kind": "daily", "time": "09:00"},
                    graph=t.get("graph") or {"nodes": [], "edges": []},
                    enabled=False,
                )
                by_name[name] = {"name": name, "updated_at": int(t.get("updated_at") or 0)}
            elif hasattr(storage, "update_auto_task"):
                remote_ts = int(t.get("updated_at") or 0)
                local_ts = int(local.get("updated_at") or 0)
                # 仅当远端编排严格更新时增量合并 goal/schedule/graph；
                # 绝不覆写本机 enabled、last_run、last_status 与执行历史。
                if remote_ts > local_ts and local.get("id"):
                    storage.update_auto_task(
                        int(local["id"]),
                        goal=t.get("goal") or "",
                        schedule=t.get("schedule") or local.get("schedule") or {"kind": "daily", "time": "09:00"},
                        graph=t.get("graph") or local.get("graph") or {"nodes": [], "edges": []},
                    )
                    local["updated_at"] = remote_ts


def run_pull(storage, client, cfg: dict) -> dict:
    set_progress(kind="pull", phase="list", percent=2)
    device = device_id(storage)
    root = f"{root_prefix(cfg)}/devices"
    keys = [k for k in client.list_keys(root) if k.endswith(".json")]
    others = [k for k in keys if os.path.basename(k)[:-len(".json")] != device]
    applied = conflict_total = cd_applied = fav_applied = 0
    files_merged = 0
    for i, key in enumerate(others):
        set_progress(kind="pull", phase="download", percent=int(i * 90 / max(len(others), 1)),
                     message=os.path.basename(key))
        raw = client.get_object(key)
        snap = parse_snapshot(raw)   # 格式过新会抛 SnapshotError，本轮中止不落库
        n, conflicts, countdowns, favorites, files = _pull_snapshot(storage, snap, device)
        applied += n
        conflict_total += conflicts
        cd_applied += countdowns
        fav_applied += favorites
        files_merged += files
    enqueue_missing_downloads(storage, cfg)
    t = now_ms()
    storage.set_sync_state("last_pull_at", t)
    storage.set_sync_state("last_pull_count", applied)
    storage.set_sync_state("last_error", "")
    pull_msg = f"合并 {applied} 篇"
    if cd_applied:
        pull_msg += f"、{cd_applied} 个倒数日"
    if fav_applied:
        pull_msg += f"、{fav_applied} 个收藏"
    if files_merged:
        pull_msg += f"、{files_merged} 个文件"
    if conflict_total:
        pull_msg += f"，{conflict_total} 处冲突已保留旧版本"
    set_progress(kind="pull", status="done", phase="done", percent=100,
                 message=pull_msg)
    log.info("快照拉取完成：%d 台设备，合并 %d 篇笔记、%d 个收藏、%d 条文件，冲突 %d",
             len(others), applied, fav_applied, files_merged, conflict_total)
    return {"devices": len(others), "applied": applied, "conflicts": conflict_total,
            "files": files_merged, "favs": fav_applied}


def enqueue_missing_downloads(storage, cfg: dict):
    """合并后决定自动补拉清单：小图 pending（队列自动拉），视频/大图保持 missing
    等用户点（外网下行 ≈0.5 元/GB，视频是大头，绝不自动拉）。"""
    limit = int(cfg.get("image_pull_max_mb", 20)) * 1024 * 1024
    for b in storage.blobs_missing():
        from . import notes as notes_mod
        if b["size"] and b["size"] <= limit:
            if notes_mod.queue_policy_for(storage, b["sha256"], b["size"],
                                          limit_bytes=limit) == "pending":
                storage.set_blob_download(b["sha256"], "pending")


# ---------- 附件队列（阶段 2） ----------

def process_upload_queue(storage, client, cfg: dict) -> dict:
    """把本地 blob 推上云。进度按字节算——按文件数算的话一个 2GB 视频会让
    进度条冻死。持锁只在小事务里，hash/网络都在锁外。"""
    from . import notes as notes_mod
    blobs = storage.pending_upload_blobs()
    if not blobs:
        return {}
    total = sum((b["size"] or 0) for b in blobs)
    done = 0
    uploaded = failed = 0
    store_root = os.path.join(notes_mod.data_dir_of(storage), "notes", ".oss-store")
    set_progress(kind="upload", phase="files", percent=0,
                 bytes_done=0, bytes_total=max(total, 1))
    for b in blobs:
        full = notes_mod.blob_abspath(storage, b["rel_path"])
        if not full or not os.path.isfile(full):
            storage.set_blob_download(b["sha256"], "missing")   # 只有登记没有字节
            continue
        key = file_key(cfg, b["sha256"])
        base = done
        name = os.path.basename(full)

        def on_prog(bytes_done, _total, base=base, name=name):
            cur = base + bytes_done
            set_progress(kind="upload", phase="files",
                         percent=int(cur * 100 / max(total, 1)),
                         bytes_done=cur, bytes_total=max(total, 1), message=name)

        storage.set_blob_upload(b["sha256"], "uploading")
        try:
            if client.object_exists(key):
                # 同内容另一台设备已经传过：内容寻址存储只占一份，零流量
                storage.set_blob_upload(b["sha256"], "remote", remote_key=key)
                done = base + (b["size"] or 0)
                continue
            client.resumable_upload(full, key, progress=on_prog, store_root=store_root)
            storage.set_blob_upload(b["sha256"], "remote", remote_key=key)
            uploaded += 1
            log.info("附件已上云 %s（%s 字节）", b["sha256"][:12], b["size"])
        except Exception as e:
            storage.blob_upload_fail(b["sha256"], str(e))
            failed += 1
            log.warning("附件上传失败 %s：%s", b["sha256"][:12], e)
        done = base + (b["size"] or 0)
    # 队列跑完必须落「完成」态：进度回调最后一跳常停在 99%，不写 done 前端会一直转
    set_progress(kind="upload", status="done", phase="done", percent=100,
                 bytes_done=total, bytes_total=max(total, 1),
                 message=f"上传完成 {uploaded} 个" + (f"，失败 {failed} 个" if failed else ""))
    return {"uploaded": uploaded, "upload_failed": failed}


def process_download_queue(storage, client, cfg: dict) -> dict:
    """补拉队列：pending（图片自动）+ requested（用户点了拉取的视频）。
    写 .part → sha256 校验 → os.replace 启用，坏文件绝不进正式区。"""
    from . import notes as notes_mod
    blobs = storage.pending_download_blobs() + storage.requested_download_blobs()
    if not blobs:
        return {}
    total = sum((b["size"] or 0) for b in blobs)
    done = 0
    fetched = failed = gone = 0
    data_dir = notes_mod.data_dir_of(storage)
    tmp_dir = os.path.join(data_dir, "notes", "tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    set_progress(kind="download", phase="files", percent=0,
                 bytes_done=0, bytes_total=max(total, 1))
    for b in blobs:
        key = file_key(cfg, b["sha256"])
        rel = notes_mod.blob_rel_path(b["sha256"], b["ext"] or "")
        full = notes_mod.safe_abspath(data_dir, rel)
        if not full:
            storage.blob_download_fail(b["sha256"], "目标路径非法")
            failed += 1
            continue
        tmp = os.path.join(tmp_dir, f"dl-{b['sha256'][:16]}.part")
        base = done
        label = f"{b['sha256'][:8]}…（{b['ext'] or 'bin'}）"

        def on_prog(bytes_done, _total, base=base, label=label):
            cur = base + bytes_done
            set_progress(kind="download", phase="files",
                         percent=int(cur * 100 / max(total, 1)),
                         bytes_done=cur, bytes_total=max(total, 1), message=label)

        storage.set_blob_download(b["sha256"], "downloading")
        try:
            client.download_to(key, tmp, progress=on_prog, tmp_dir=tmp_dir)
            got = notes_mod.hash_file(tmp)
            if got != b["sha256"]:
                raise ValueError(f"内容校验不一致（got {got[:12]}…）")
            os.makedirs(os.path.dirname(full), exist_ok=True)
            os.replace(tmp, full)
            storage.ensure_blob(b["sha256"], size=b["size"], rel_path=rel)
            storage.set_blob_download(b["sha256"], "present")
            fetched += 1
            log.info("附件已补拉 %s（%s 字节）", b["sha256"][:12], b["size"])
        except Exception as e:
            msg = str(e)
            # 云端明确 404（对象从没传上去过或已被删除）：落 gone 终态，
            # 不再进补拉队列、不再随快照传染给别的设备——这批孤儿元数据
            # 之前每轮同步都重试一遍并 404，指数退避到 1 小时也永不收敛
            if "404" in msg or "对象或桶不存在" in msg:
                storage.blob_mark_gone(b["sha256"], msg)
                gone += 1
                log.warning("附件补拉 404，标记失效不再重试 %s：%s",
                            b["sha256"][:12], msg)
            else:
                storage.blob_download_fail(b["sha256"], msg)
            failed += 1
            log.warning("附件补拉失败 %s：%s", b["sha256"][:12], msg)
            try:
                os.remove(tmp)
            except OSError as e:
                # 临时文件清不掉通常是杀软占用；不让它打断补拉队列，但要能查到
                log.debug("清理临时文件失败 %s：%s", tmp, e)
        done = base + (b["size"] or 0)
    set_progress(kind="download", status="done", phase="done", percent=100,
                 bytes_done=total, bytes_total=max(total, 1),
                 message=(f"补拉完成 {fetched} 个"
                 + (f"，失败 {failed} 个" if failed else "")
                 + (f"，失效标记 {gone} 个" if gone else "")))
    return {"downloaded": fetched, "download_failed": failed,
            "download_gone": gone}


def run_once(storage, kind: str, client=None) -> dict:
    """跑一轮同步（push 或 pull）。client 供测试注入内存实现。"""
    cfg = settings(storage)
    ok, err = cfg_ready(cfg)
    if not ok:
        raise ValueError(err)
    if client is None:
        from . import cloud
        try:
            client = cloud.build_client(cfg)
        except Exception as e:
            storage.set_sync_state("last_error", str(e))
            raise
    try:
        if kind == "push":
            res = run_push(storage, client, cfg)
            res.update(process_upload_queue(storage, client, cfg))
            return res
        if kind == "pull":
            res = run_pull(storage, client, cfg)
            res.update(process_download_queue(storage, client, cfg))
            return res
        if kind == "downloads":
            # 只跑附件补拉队列（点了"拉取"视频后 kick 过来的场景，不重拉快照）
            return process_download_queue(storage, client, cfg)
        raise ValueError(f"未知的同步动作：{kind}")
    except Exception as e:
        storage.set_sync_state("last_error", str(e))
        set_progress(kind=kind, status="error", message=str(e)[:200])
        raise
