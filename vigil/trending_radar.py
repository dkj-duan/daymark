"""Run persistent GitHub project searches and deliver new matches."""
import datetime as dt
import logging
import re
import threading

from . import trending_search

log = logging.getLogger("vigil.trending_radar")

RADAR_LINK = "#/trending?tab=radar"
RUN_TIME_RE = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
_inflight = set()
_inflight_lock = threading.Lock()


def is_radar_due(task: dict, now_dt: dt.datetime | None = None) -> bool:
    now = now_dt if now_dt is not None else dt.datetime.now()
    schedule = task.get("schedule")
    if not task.get("enabled") or schedule not in ("daily", "weekly"):
        return False
    if schedule == "weekly" and task.get("run_weekday") != now.isoweekday():
        return False
    run_time = task.get("run_time") or ""
    if not RUN_TIME_RE.fullmatch(run_time) or now.strftime("%H:%M") < run_time:
        return False
    last_run = task.get("last_run_at")
    return not last_run or dt.datetime.fromtimestamp(last_run / 1000, now.tzinfo).date() != now.date()


def _activity_date(item: dict) -> dt.date | None:
    for field in ("pushed_at", "updated_at"):
        value = item.get(field)
        if value:
            try:
                return dt.date.fromisoformat(value[:10])
            except ValueError:
                log.debug("雷达忽略无法解析的项目日期 %s=%r", field, value)
    return None


def _matching_items(task: dict, items: list[dict], excluded_repos: set[str]) -> list[dict]:
    language = task["language"].casefold()
    keywords = [word.casefold() for word in task["exclude_keywords"] if word]
    max_age = task["max_stale_months"] * 30
    today = dt.date.today()
    matches = []
    for item in items:
        repo = (item.get("full_name") or item.get("repo") or "").strip()
        if not repo or repo.casefold() in excluded_repos:
            continue
        if language and language != (item.get("lang") or "").casefold():
            continue
        if (item.get("stars") or 0) < task["min_stars"]:
            continue
        if max_age:
            activity = _activity_date(item)
            if activity is None or (today - activity).days > max_age:
                continue
        text_fields = (repo, item.get("desc") or "", *(item.get("topics") or []))
        if any(word in field.casefold() for field in text_fields for word in keywords):
            continue
        matches.append(item)
        excluded_repos.add(repo.casefold())
    return matches


def _notification(task: dict, hits: list[dict]) -> tuple[str, str]:
    title = f"寻宝雷达 · {task['name']}"
    preview = "、".join(hit["repo"] for hit in hits[:3])
    if len(hits) > 3:
        preview += "等"
    return title, f"发现 {len(hits)} 个新项目：{preview}"


def run_radar_task(storage, task_id, *, notifier=None, searcher=None, due_only=False) -> dict:
    """Serialize a task's manual and scheduled runs within the local process."""
    # Storage is shared by the HTTP handler and scheduler.
    key = (storage, task_id)
    with _inflight_lock:
        if key in _inflight:
            return {"ok": False, "code": "busy", "error": "这项雷达正在寻宝"}
        _inflight.add(key)
    try:
        task = storage.radar_task_get(task_id)
        if task is None:
            return {"ok": False, "code": "missing", "error": "寻宝雷达不存在"}
        if due_only and not is_radar_due(task):
            return {"ok": False, "code": "not_due"}
        return _run_search(storage, task, searcher or trending_search.search_repos, notifier)
    finally:
        with _inflight_lock:
            _inflight.remove(key)


def _run_search(storage, task, searcher, notifier) -> dict:
    task_id = task["id"]
    try:
        result = searcher(
            storage, task["goal"], mode=task["mode"], limit=20, rerank=True,
            exclude_archived=True, exclude_awesome=True,
        )
        if not result.get("ok"):
            return _run_failed(storage, task_id, result.get("error") or "GitHub 项目搜索失败")
        items = result.get("items") or []
        with storage.transaction():
            current_task = storage.radar_task_get(task_id)
            if current_task is None:
                return {"ok": False, "code": "missing", "error": "寻宝雷达已删除"}
            excluded = storage.gh_fav_repos() | storage.radar_hits_seen_repos(task_id)
            matches = _matching_items(task, items, {repo.casefold() for repo in excluded})
            # Insert from the lowest-ranked result first so the newest-first feed preserves ranking.
            hits = storage.radar_hits_add(task_id, list(reversed(matches)))
            hits.reverse()
            updated = storage.radar_task_mark_run(task_id, "ok", new_count=len(hits))
            if hits and updated["notify_inbox"]:
                title, summary = _notification(updated, hits)
                lines = [f"• {hit['repo']}" + (f" · {hit['reason']}" if hit['reason'] else "")
                         for hit in hits]
                storage.add_inbox_item(
                    source="github_radar", title=title,
                    body=f"{summary}\n\n" + "\n".join(lines), source_ref=RADAR_LINK, assets=[],
                )
    except Exception:
        log.warning("寻宝雷达 %s 执行异常", task_id, exc_info=True)
        return _run_failed(storage, task_id, "寻宝失败，请稍后重试")

    if hits and updated["notify_desktop"] and notifier is not None:
        title, summary = _notification(updated, hits)
        try:
            notifier.send_state({"name": title, "url": RADAR_LINK}, "remind", summary, local_only=True)
        except Exception:
            log.warning("寻宝雷达 %s 的桌面通知失败", task_id, exc_info=True)
    return {"ok": True, "task": updated, "new_hits": hits, "total_candidates": len(items)}


def _run_failed(storage, task_id: int, error: str) -> dict:
    updated = storage.radar_task_mark_run(task_id, "error", error=error)
    if updated is None:
        return {"ok": False, "code": "missing", "error": "寻宝雷达已删除"}
    return {"ok": False, "error": error, "task": updated, "new_hits": [], "total_candidates": 0}
