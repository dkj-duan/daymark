"""GitHub 热榜进阶能力模块：
- 本地历史星标趋势曲线（Sparkline + 多仓库对比）
- 仓库详情与 README 预览 + 最新 Release 检测（短时缓存 + 离线/限流降级）
- 描述批量中文翻译（复用 vigil.translate 多引擎 + SQLite 持久化缓存）
- 屏蔽规则与关键词订阅命中提醒
- GitHub 账号 Star 联动与收藏夹 Release 巡检
- 一键生成 Markdown 简报 / 存为日迹笔记 / 创建试用待办
"""
from __future__ import annotations

import ast
import datetime
import hashlib
import html as _html
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import trending
from .settings_contract import _clean_str_list, github_view

log = logging.getLogger("vigil.trending.extra")

_DETAIL_CACHE: dict[str, tuple[float, dict]] = {}
_DETAIL_LOCK = threading.Lock()
_DETAIL_TTL_S = 600.0   # 详情内存缓存 10 分钟，避免反复点击吃 API 配额

_REPO_API_URL = "https://api.github.com/repos/{repo}"
_RELEASE_API_URL = "https://api.github.com/repos/{repo}/releases/latest"
_USER_STARRED_URL = "https://api.github.com/user/starred?per_page=100&page={page}"


# ---------- 历史星标曲线与多仓库对比（零额外网络请求） ----------

def build_history_index(storage, limit_rows: int = 450) -> dict[str, list[dict]]:
    """扫描本地 gh_trending 缓存，按日期聚合每个仓库的星标与排名时序。"""
    rows = storage.gh_trending_history_rows(limit_rows=limit_rows)
    # repo -> date -> {date, stars, rank, scope}
    per_repo: dict[str, dict[str, dict]] = {}
    for row in rows:
        key = str(row.get("key") or "")
        parts = key.split("|")
        date = parts[0] if parts else ""
        scope = parts[1] if len(parts) > 1 else ""
        lang = parts[2] if len(parts) > 2 else ""
        if len(date) != 10:
            continue
        items = (row.get("payload") or {}).get("items") or []
        for idx, it in enumerate(items, 1):
            if not isinstance(it, dict):
                continue
            repo = str(it.get("full_name") or "").strip()
            stars = int(it.get("stars") or 0)
            if not repo or stars <= 0:
                continue
            bucket = per_repo.setdefault(repo, {})
            prev = bucket.get(date)
            # 同一天多口径缓存时保留星标最新/最高值（无语言筛选的官方榜优先）
            if prev is None or stars > prev["stars"] or (not lang and prev.get("lang")):
                bucket[date] = {
                    "date": date,
                    "stars": stars,
                    "rank": idx,
                    "scope": scope,
                    "lang": lang,
                }
    out: dict[str, list[dict]] = {}
    for repo, by_date in per_repo.items():
        pts = sorted(by_date.values(), key=lambda p: p["date"])
        out[repo] = [
            {"date": p["date"], "stars": p["stars"], "rank": p["rank"], "scope": p["scope"]}
            for p in pts
        ]
    return out


def attach_sparklines(storage, items: list[dict], max_points: int = 14) -> None:
    """原地为每条榜单条目挂载迷你趋势数据 spark（纯本地计算，零网络请求）。"""
    if not items:
        return
    try:
        idx = build_history_index(storage)
    except Exception:
        log.warning("构建星标历史趋势失败", exc_info=True)
        return
    for it in items:
        if not isinstance(it, dict):
            continue
        repo = str(it.get("full_name") or it.get("repo") or "").strip()
        pts = idx.get(repo) or []
        if pts:
            tail = pts[-max_points:]
            it["spark"] = [p["stars"] for p in tail]
            it["spark_dates"] = [p["date"] for p in tail]
            it["history_days"] = len(pts)
        else:
            it["spark"] = []
            it["spark_dates"] = []
            it["history_days"] = 0


def repo_history(storage, repo: str) -> list[dict]:
    repo = str(repo or "").strip()
    if not repo:
        return []
    return build_history_index(storage).get(repo) or []


def compare_repos(storage, repos: list[str]) -> dict:
    """汇总 2~4 个仓库的对齐星标历史曲线（无历史数据时用当前收藏/榜单星标兜底单点）。"""
    clean = list(dict.fromkeys(str(r).strip() for r in (repos or []) if str(r).strip() and "/" in str(r)))[:4]
    if not clean:
        return {"ok": False, "error": "请至少选择一个仓库", "dates": [], "series": []}
    idx = build_history_index(storage)
    today = trending._today_str()
    all_dates: set[str] = set()
    series: list[dict] = []
    for repo in clean:
        pts = idx.get(repo) or []
        if not pts:
            fav = storage.gh_fav_get(repo)
            if fav and int(fav.get("stars") or 0) > 0:
                pts = [{"date": today, "stars": int(fav["stars"]), "rank": 0, "scope": "fav"}]
        by_date = {p["date"]: p["stars"] for p in pts}
        all_dates.update(by_date.keys())
        series.append({
            "repo": repo,
            "points": pts,
            "by_date": by_date,
            "latest_stars": pts[-1]["stars"] if pts else 0,
            "gain": (pts[-1]["stars"] - pts[0]["stars"]) if len(pts) >= 2 else 0,
        })
    dates = sorted(all_dates)
    for s in series:
        s["values"] = [s["by_date"].get(d, None) for d in dates]
        s.pop("by_date", None)
    return {"ok": True, "dates": dates, "series": series}


# ---------- 仓库详情 + README 预览 + 最新 Release ----------

def _http_get_json(url: str, token: str = "", timeout: float = 10.0) -> dict:
    req = trending._github_request(url, token)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _local_repo_fallback(storage, repo: str) -> dict:
    """当 GitHub API 限流或离线时，从收藏与最近榜单缓存中拼出基础元数据。"""
    fav = storage.gh_fav_get(repo)
    if fav:
        return {
            "full_name": repo,
            "desc": fav.get("desc") or "",
            "stars": int(fav.get("stars") or 0),
            "forks": 0,
            "open_issues": 0,
            "watchers": 0,
            "lang": fav.get("lang") or "",
            "topics": fav.get("topics") or [],
            "license": "",
            "homepage": "",
            "default_branch": "HEAD",
            "created_at": "",
            "updated_at": "",
            "pushed_at": "",
            "archived": False,
            "url": fav.get("url") or f"https://github.com/{repo}",
            "avatar": "",
            "ai": fav.get("ai") or "",
        }
    for row in storage.gh_trending_recent(limit=40):
        for it in (row.get("payload") or {}).get("items") or []:
            if isinstance(it, dict) and str(it.get("full_name") or "") == repo:
                return {
                    "full_name": repo,
                    "desc": it.get("desc") or "",
                    "stars": int(it.get("stars") or 0),
                    "forks": int(it.get("forks") or 0),
                    "open_issues": 0,
                    "watchers": 0,
                    "lang": it.get("lang") or "",
                    "topics": it.get("topics") or [],
                    "license": "",
                    "homepage": "",
                    "default_branch": "HEAD",
                    "created_at": it.get("created_at") or "",
                    "updated_at": "",
                    "pushed_at": "",
                    "archived": False,
                    "url": it.get("url") or f"https://github.com/{repo}",
                    "avatar": it.get("avatar") or "",
                    "ai": it.get("ai") or "",
                }
    return {
        "full_name": repo, "desc": "", "stars": 0, "forks": 0,
        "open_issues": 0, "watchers": 0, "lang": "", "topics": [],
        "license": "", "homepage": "", "default_branch": "HEAD",
        "created_at": "", "updated_at": "", "pushed_at": "", "archived": False,
        "url": f"https://github.com/{repo}", "avatar": "", "ai": "",
    }


def _find_cached_ai(storage, repo: str) -> str:
    fav = storage.gh_fav_get(repo)
    if fav and fav.get("ai"):
        return str(fav["ai"])
    search_row = storage.gh_trending_get(f"search:{repo}")
    if search_row and search_row.get("ai"):
        return str(search_row["ai"])
    for row in storage.gh_trending_recent(limit=40):
        for it in (row.get("payload") or {}).get("items") or []:
            if isinstance(it, dict) and str(it.get("full_name") or "") == repo and it.get("ai"):
                return str(it["ai"])
    return ""


def repo_detail(storage, repo: str, refresh: bool = False) -> dict:
    """获取仓库详情 + README Markdown + 最新 Release + 本地历史曲线。"""
    repo = str(repo or "").strip()
    if not repo or "/" not in repo:
        return {"ok": False, "error": "缺少有效仓库名（owner/name）"}

    now = time.monotonic()
    cached_remote = None
    if not refresh:
        with _DETAIL_LOCK:
            hit = _DETAIL_CACHE.get(repo)
            if hit and now - hit[0] < _DETAIL_TTL_S:
                cached_remote = dict(hit[1])

    token = trending._gh_token(storage)
    api_warning = ""
    if cached_remote is None:
        from concurrent.futures import ThreadPoolExecutor

        meta = _local_repo_fallback(storage, repo)

        def _fetch_meta():
            raw = _http_get_json(_REPO_API_URL.format(repo=repo), token=token, timeout=10.0)
            if raw.get("private"):
                return None
            lic = raw.get("license") or {}
            owner = raw.get("owner") or {}
            return {
                "full_name": str(raw.get("full_name") or repo),
                "desc": str(raw.get("description") or meta.get("desc") or ""),
                "stars": int(raw.get("stargazers_count") or meta.get("stars") or 0),
                "forks": int(raw.get("forks_count") or meta.get("forks") or 0),
                "open_issues": int(raw.get("open_issues_count") or 0),
                "watchers": int(raw.get("subscribers_count") or raw.get("watchers_count") or 0),
                "lang": str(raw.get("language") or meta.get("lang") or ""),
                "topics": [str(t) for t in (raw.get("topics") or meta.get("topics") or [])][:10],
                "license": str(lic.get("spdx_id") or lic.get("name") or ""),
                "homepage": str(raw.get("homepage") or ""),
                "default_branch": str(raw.get("default_branch") or "HEAD"),
                "created_at": str(raw.get("created_at") or "")[:10],
                "updated_at": str(raw.get("updated_at") or "")[:10],
                "pushed_at": str(raw.get("pushed_at") or "")[:10],
                "archived": bool(raw.get("archived")),
                "url": str(raw.get("html_url") or f"https://github.com/{repo}"),
                "avatar": str(owner.get("avatar_url") or ""),
            }

        def _fetch_release():
            rel = _http_get_json(_RELEASE_API_URL.format(repo=repo), token=token, timeout=8.0)
            tag = str(rel.get("tag_name") or "").strip()
            if not tag:
                return None
            return {
                "tag": tag,
                "name": str(rel.get("name") or tag)[:120],
                "published_at": str(rel.get("published_at") or "")[:10],
                "url": str(rel.get("html_url") or ""),
            }

        def _fetch_readme():
            raw_md = trending.fetch_readme(repo, token=token)
            if len(raw_md) > 80_000:
                return raw_md[:80_000], True
            return raw_md, False

        # 三路并行抓取，冷加载耗时从串行相加降到 max(meta, release, readme)
        latest_release = None
        readme = ""
        readme_truncated = False
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_meta = pool.submit(_fetch_meta)
            f_rel = pool.submit(_fetch_release)
            f_rm = pool.submit(_fetch_readme)

            try:
                meta = f_meta.result()
                if meta is None:
                    return {"ok": False, "error": "热榜仅支持预览公开仓库"}
            except urllib.error.HTTPError as e:
                if e.code == 403:
                    api_warning = "GitHub API 配额已耗尽，已展示本地缓存元数据（可在设置中配置 GitHub Token 提额）"
                elif e.code == 404:
                    api_warning = "仓库不存在或已转为私有"
                else:
                    api_warning = f"GitHub API 返回 HTTP {e.code}，已回退本地缓存"
            except Exception as e:
                log.debug("拉取仓库元数据失败 %s：%s", repo, e)
                api_warning = "暂无法连接 GitHub API，已展示本地缓存信息"

            try:
                latest_release = f_rel.result()
                if latest_release and storage.gh_fav_get(repo) is not None:
                    storage.gh_fav_update_meta(
                        repo,
                        latest_release=latest_release["tag"],
                        release_at=latest_release["published_at"],
                        stars=meta["stars"] or None,
                    )
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    log.debug("拉取 Release 失败 %s：HTTP %s", repo, e.code)
            except Exception as e:
                log.debug("拉取 Release 异常 %s：%s", repo, e)

            try:
                readme, readme_truncated = f_rm.result()
            except Exception as e:
                missing = isinstance(e, urllib.error.HTTPError) and e.code == 404
                if not missing:
                    log.debug("拉取 README 失败 %s：%s", repo, e)

        cached_remote = {
            "meta": meta,
            "latest_release": latest_release,
            "readme": readme,
            "readme_truncated": readme_truncated,
            "warning": api_warning,
        }
        with _DETAIL_LOCK:
            _DETAIL_CACHE[repo] = (now, cached_remote)
            if len(_DETAIL_CACHE) > 200:
                cutoff = now - _DETAIL_TTL_S
                stale = [k for k, (ts, _) in _DETAIL_CACHE.items() if ts < cutoff]
                for k in stale:
                    _DETAIL_CACHE.pop(k, None)

    fav = storage.gh_fav_get(repo)
    storage.gh_read_mark([repo], True)
    return {
        "ok": True,
        "repo": repo,
        **cached_remote,
        "ai": _find_cached_ai(storage, repo),
        "history": repo_history(storage, repo),
        "fav": fav,
        "is_fav": fav is not None,
        "is_starred": repo in storage.gh_starred_set(),
    }


# ---------- 描述批量中文翻译（复用 vigil.translate + SQLite 持久化缓存） ----------

def _i18n_key(text: str, engine: str) -> str:
    h = hashlib.sha1(f"{engine}|{text}".encode("utf-8")).hexdigest()[:24]
    return h


def _clean_translated_text(val, orig: str = "") -> str:
    """从 translate_segments 返回项（dict 或历史脏缓存的 dict repr 字符串）中提取纯文本译文并反转义 HTML 实体。"""
    text = ""
    if isinstance(val, dict):
        text = str(val.get("text") or "")
    elif isinstance(val, str):
        raw = val.strip()
        if raw.startswith("{") and "'text'" in raw or raw.startswith("{") and '"text"' in raw:
            try:
                parsed = json.loads(raw)
            except (ValueError, TypeError):
                try:
                    parsed = ast.literal_eval(raw)
                except (ValueError, SyntaxError):
                    parsed = None
            if isinstance(parsed, dict) and "text" in parsed:
                text = str(parsed.get("text") or "")
            else:
                text = raw
        else:
            text = raw
    else:
        text = str(val or "")
    text = _html.unescape(text).strip()
    # 某些引擎偶尔会给整句包一层多余引号，原文没包时顺手剥掉
    if orig and len(text) >= 2 and text[0] == text[-1] and text[0] in ('"', "'", "“") and orig[0] != text[0]:
        text = text[1:-1].strip()
    return text


def translate_descriptions(storage, items: list[dict]) -> dict:
    """批量将仓库英文描述翻译为中文，命中 SQLite 持久化缓存直接返回。"""
    from . import translate as tr_mod
    from .settings_contract import ai_view

    tr_cfg = ai_view(storage.get_setting("ai", {})).get("translate") or {}
    engine = str(tr_cfg.get("engine") or "ai").strip().lower()
    engine_label = tr_mod.active_engine_label(storage)

    pending_pairs: list[tuple[str, str, str]] = []  # (repo, key, text)
    results: dict[str, str] = {}
    lookup_keys: list[str] = []
    for raw in items or []:
        if not isinstance(raw, dict):
            continue
        repo = str(raw.get("repo") or raw.get("full_name") or "").strip()
        text = str(raw.get("desc") or "").strip()
        if not repo or not text:
            continue
        # 已经是中文为主的描述无需重复翻译
        cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
        if cjk >= 4 and cjk * 2 >= len([c for c in text if c.isascii() and c.isalpha()]):
            results[repo] = text
            continue
        key = _i18n_key(text, engine)
        lookup_keys.append(key)
        pending_pairs.append((repo, key, text))

    cached_map = storage.gh_i18n_get_many(lookup_keys)
    missing_texts: list[str] = []
    missing_idx_map: dict[str, int] = {}
    missing_targets: list[tuple[str, str, str]] = []
    healed_rows: list[tuple[str, str, str, str]] = []
    for repo, key, text in pending_pairs:
        hit = cached_map.get(key)
        if hit and hit.get("translated"):
            raw_cached = str(hit["translated"])
            cleaned = _clean_translated_text(raw_cached, text)
            if cleaned:
                results[repo] = cleaned
                # 自动修复早期误存入库的 "{'id': ..., 'text': ...}" 或 &amp; 脏缓存
                if cleaned != raw_cached:
                    healed_rows.append((key, text, cleaned, engine))
                continue
        missing_targets.append((repo, key, text))
        if text not in missing_idx_map:
            missing_idx_map[text] = len(missing_texts)
            missing_texts.append(text)
    if healed_rows:
        storage.gh_i18n_put_many(healed_rows)

    if not missing_texts:
        return {"ok": True, "engine": engine_label, "translations": results, "cached_count": len(results), "fetched_count": 0}

    # 分批翻译（每批最多 20 条，避免超时）
    translated_texts: dict[str, str] = {}
    last_err = ""
    for i in range(0, len(missing_texts), 20):
        batch = missing_texts[i:i + 20]
        raw_out, err = tr_mod.translate_segments(storage, batch)
        if err:
            last_err = err
            continue
        try:
            arr = json.loads(raw_out or "[]")
            if isinstance(arr, list):
                for pos, item in enumerate(arr):
                    idx = pos
                    if isinstance(item, dict) and isinstance(item.get("id"), int):
                        idx = item["id"]
                    if 0 <= idx < len(batch):
                        orig = batch[idx]
                        tr_s = _clean_translated_text(item, orig)
                        if tr_s:
                            translated_texts[orig] = tr_s
        except (ValueError, TypeError) as exc:
            last_err = f"译文解析失败：{exc}"

    to_save: list[tuple[str, str, str, str]] = []
    fetched = 0
    for repo, key, orig in missing_targets:
        tr_s = translated_texts.get(orig)
        if tr_s:
            results[repo] = tr_s
            to_save.append((key, orig, tr_s, engine))
            fetched += 1
    if to_save:
        storage.gh_i18n_put_many(to_save)

    if not results and last_err:
        return {"ok": False, "engine": engine_label, "error": last_err, "translations": {}}
    return {
        "ok": True,
        "engine": engine_label,
        "translations": results,
        "warning": last_err if fetched < len(missing_targets) and last_err else "",
        "cached_count": len(results) - fetched,
        "fetched_count": fetched,
    }


# ---------- 屏蔽规则与订阅关键词 ----------

def get_prefs(storage) -> dict:
    gv = github_view(storage.get_setting("github", {}))
    return {
        "blocked_repos": gv["blocked_repos"],
        "blocked_owners": gv["blocked_owners"],
        "blocked_keywords": gv["blocked_keywords"],
        "sub_keywords": gv["sub_keywords"],
        "sub_notify": gv["sub_notify"],
        "watch_own_repos": gv["watch_own_repos"],
        "stale_months": gv["stale_months"],
        "has_token": gv["has_token"],
    }


def save_prefs(storage, patch: dict) -> dict:
    """只更新屏蔽与订阅字段，绝不覆盖加密保存的 GitHub Token 或定时抓取设置。"""
    raw = dict(storage.get_setting("github", {}) or {})
    for key in ("blocked_repos", "blocked_owners", "blocked_keywords", "sub_keywords"):
        if key in patch:
            raw[key] = _clean_str_list(patch[key])
    if "sub_notify" in patch:
        raw["sub_notify"] = bool(patch["sub_notify"])
    if "watch_own_repos" in patch:
        raw["watch_own_repos"] = bool(patch["watch_own_repos"])
    if "stale_months" in patch:
        try:
            raw["stale_months"] = max(0, min(60, int(patch["stale_months"])))
        except (TypeError, ValueError):
            pass
    storage.set_setting("github", raw)
    return get_prefs(storage)


def match_subscriptions(storage, items: list[dict]) -> list[tuple[dict, str]]:
    """返回命中的 [(item, matched_keyword), ...]，供调度器每日抓榜后推送通知。"""
    prefs = get_prefs(storage)
    kws = [k.lower() for k in prefs.get("sub_keywords") or [] if k.strip()]
    if not kws or not prefs.get("sub_notify", True):
        return []
    hits: list[tuple[dict, str]] = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        hay = " ".join([
            str(it.get("full_name") or ""),
            str(it.get("desc") or ""),
            str(it.get("lang") or ""),
            " ".join(str(t) for t in (it.get("topics") or [])),
        ]).lower()
        for kw in kws:
            if kw in hay:
                hits.append((it, kw))
                break
    return hits


# ---------- GitHub 账号 Star 联动 & 收藏夹 Release 巡检 ----------

def sync_github_stars(storage, import_to_favs: bool = False, max_pages: int = 3) -> dict:
    """读取用户已配置 Token 对应账号的 Star 仓库（最多 300 个），可选导入收藏夹。"""
    token = trending._gh_token(storage)
    if not token:
        return {"ok": False, "error": "尚未配置 GitHub Token，请先在「设置 → GitHub 热榜 AI」中授权或填写 Token"}
    repos: list[str] = []
    imported = 0
    for page in range(1, max(1, min(5, max_pages)) + 1):
        try:
            req = trending._github_request(_USER_STARRED_URL.format(page=page), token)
            with urllib.request.urlopen(req, timeout=12.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 401:
                return {"ok": False, "error": "GitHub Token 无效或已过期，请重新授权"}
            return {"ok": False, "error": f"拉取 Star 列表失败（HTTP {e.code}）"}
        except Exception as e:
            return {"ok": False, "error": f"拉取 Star 列表失败：{e}"}
        if not isinstance(data, list) or not data:
            break
        for raw in data:
            if not isinstance(raw, dict) or raw.get("private"):
                continue
            fn = str(raw.get("full_name") or "").strip()
            if not fn or "/" not in fn:
                continue
            repos.append(fn)
            pushed_day = str(raw.get("pushed_at") or raw.get("updated_at") or "")[:10]
            if import_to_favs:
                existing = storage.gh_fav_get(fn)
                if existing is None:
                    storage.gh_fav_add({
                        "repo": fn,
                        "name": fn,
                        "desc": str(raw.get("description") or "")[:300],
                        "url": str(raw.get("html_url") or f"https://github.com/{fn}"),
                        "stars": int(raw.get("stargazers_count") or 0),
                        "lang": str(raw.get("language") or ""),
                        "topics": [str(t) for t in (raw.get("topics") or [])][:6],
                        "pushed_at": pushed_day,
                    })
                    imported += 1
                elif pushed_day and not existing.get("pushed_at"):
                    storage.gh_fav_update_meta(
                        fn,
                        pushed_at=pushed_day,
                        stars=int(raw.get("stargazers_count") or existing.get("stars") or 0),
                    )
        if len(data) < 100:
            break
    count = storage.gh_starred_replace(repos)
    return {
        "ok": True,
        "count": count,
        "imported": imported,
        "starred_repos": sorted(storage.gh_starred_set()),
    }


def _valid_repo_slug(repo: str) -> str:
    from . import github_repos as gh

    parts = str(repo or "").strip().split("/")
    if len(parts) != 2 or not gh.LOGIN.fullmatch(parts[0]) or not gh._valid_name(parts[1]):
        return ""
    return f"{parts[0]}/{parts[1]}"


def github_set_star(storage, repo: str, starred: bool) -> dict:
    """在 GitHub 账号上真实 Star / Unstar 公开仓库，并同步本地 gh_starred 缓存。"""
    from . import github_repos as gh

    repo = _valid_repo_slug(repo)
    if not repo:
        return {"ok": False, "error": "仓库名称无效（应为 owner/name）"}
    try:
        token = gh._credential(storage)
        method = "PUT" if starred else "DELETE"
        gh._request(token, method, f"/user/starred/{repo}")
        cur = storage.gh_starred_set()
        if starred:
            cur.add(repo)
        else:
            cur.discard(repo)
        storage.gh_starred_replace(sorted(cur))
        return {"ok": True, "repo": repo, "starred": bool(starred), "starred_repos": sorted(cur)}
    except gh.GithubRepoError as exc:
        return {"ok": False, "error": str(exc)}


def github_fork_repo(storage, repo: str) -> dict:
    """Fork 指定公开仓库到当前 GitHub 账号。"""
    from . import github_repos as gh

    repo = _valid_repo_slug(repo)
    if not repo:
        return {"ok": False, "error": "仓库名称无效（应为 owner/name）"}
    try:
        token = gh._credential(storage)
        data, _ = gh._request(token, "POST", f"/repos/{repo}/forks", {})
        return {
            "ok": True,
            "full_name": (data or {}).get("full_name") or "",
            "url": (data or {}).get("html_url") or "",
            "id": (data or {}).get("id"),
        }
    except gh.GithubRepoError as exc:
        return {"ok": False, "error": str(exc)}


def github_watch_repo(storage, repo: str, subscribed: bool) -> dict:
    """订阅 / 取消订阅指定仓库的 GitHub Watch 通知。"""
    from . import github_repos as gh

    repo = _valid_repo_slug(repo)
    if not repo:
        return {"ok": False, "error": "仓库名称无效（应为 owner/name）"}
    try:
        token = gh._credential(storage)
        if subscribed:
            gh._request(token, "PUT", f"/repos/{repo}/subscription", {"subscribed": True, "ignored": False})
        else:
            gh._request(token, "DELETE", f"/repos/{repo}/subscription")
        return {"ok": True, "repo": repo, "subscribed": bool(subscribed)}
    except gh.GithubRepoError as exc:
        return {"ok": False, "error": str(exc)}


def check_fav_releases(storage, limit: int = 25) -> dict:
    """批量巡检收藏夹最新 Release 与星标变化。"""
    token = trending._gh_token(storage)
    favs = storage.gh_fav_list()[:max(1, min(50, limit))]
    checked = 0
    updated = 0
    errors = 0
    for f in favs:
        repo = f["repo"]
        try:
            rel = _http_get_json(_RELEASE_API_URL.format(repo=repo), token=token, timeout=8.0)
            tag = str(rel.get("tag_name") or "").strip()
            pub = str(rel.get("published_at") or "")[:10]
            checked += 1
            if tag and tag != (f.get("latest_release") or ""):
                storage.gh_fav_update_meta(repo, latest_release=tag, release_at=pub)
                updated += 1
        except urllib.error.HTTPError as e:
            if e.code == 404:
                checked += 1
            elif e.code == 403:
                return {
                    "ok": False,
                    "error": "GitHub API 配额已满（建议在设置中配置 Token 提额）",
                    "checked": checked,
                    "updated": updated,
                    "items": storage.gh_fav_list(),
                }
            else:
                errors += 1
        except Exception:
            errors += 1
    return {
        "ok": True,
        "checked": checked,
        "updated": updated,
        "errors": errors,
        "items": storage.gh_fav_list(),
    }


# ---------- 简报生成 & 联动日迹笔记/待办 ----------

def build_digest_markdown(title: str, items: list[dict], include_ai: bool = True) -> str:
    today = datetime.date.today().isoformat()
    head_title = (title or f"GitHub 热榜简报 · {today}").strip()
    lines = [f"# {head_title}", "", f"> 共收录 **{len(items)}** 个项目 · 生成于 {today}", ""]
    for i, it in enumerate(items, 1):
        repo = str(it.get("full_name") or it.get("repo") or "").strip()
        url = str(it.get("url") or f"https://github.com/{repo}")
        stars = int(it.get("stars") or 0)
        lang = str(it.get("lang") or "").strip()
        desc = str(it.get("desc_zh") or it.get("desc") or "").strip()
        gained = int(it.get("gained") or 0)
        meta_parts = [f"★ {stars:,}"]
        if gained > 0:
            meta_parts.append(f"+{gained:,}")
        if lang:
            meta_parts.append(lang)
        if it.get("latest_release"):
            meta_parts.append(f"Release {it['latest_release']}")
        lines.append(f"## {i}. [{repo}]({url})  `{' · '.join(meta_parts)}`")
        if desc:
            lines.append(f"\n{desc}")
        if it.get("note"):
            lines.append(f"\n**个人备注**：{it['note']}")
        if include_ai and it.get("ai"):
            ai_short = str(it["ai"]).strip()
            if len(ai_short) > 600:
                ai_short = ai_short[:600].rstrip() + "…"
            lines.append(f"\n<details><summary>AI 解读</summary>\n\n{ai_short}\n\n</details>")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def create_research_note(storage, repo: str, *, desc: str = "", url: str = "",
                         stars: int = 0, lang: str = "", ai: str = "",
                         note: str = "", readme_excerpt: str = "") -> dict:
    repo = str(repo or "").strip()
    url = str(url or f"https://github.com/{repo}")
    parts = [
        f"# {repo}",
        "",
        f"- **仓库地址**：[{url}]({url})",
        f"- **语言 / 星标**：{lang or '未知'} · ★ {int(stars or 0):,}",
        f"- **记录日期**：{datetime.date.today().isoformat()}",
    ]
    if desc:
        parts.extend(["", f"> {desc}"])
    if note:
        parts.extend(["", "## 个人备注", "", note])
    if ai:
        parts.extend(["", "## AI 解读", "", ai])
    if readme_excerpt:
        parts.extend(["", "## README 摘录", "", readme_excerpt[:4000]])
    tags = "github,开源调研" + (f",{lang}" if lang else "")
    created = storage.add_note(
        title=f"调研：{repo}",
        body="\n".join(parts).strip() + "\n",
        tags=tags,
        folder="GitHub",
    )
    return created


def create_trial_todo(storage, repo: str, *, desc: str = "", url: str = "",
                      lang: str = "", source_note_uid: str = "") -> int:
    repo = str(repo or "").strip()
    url = str(url or f"https://github.com/{repo}")
    note_lines = [url]
    if desc:
        note_lines.append(desc)
    tags = "github,试用" + (f",{lang}" if lang else "")
    return storage.add_todo(
        title=f"试用开源项目：{repo}",
        notes="\n\n".join(note_lines),
        priority=1,
        tags=tags,
        source="github_trending",
        source_note_uid=source_note_uid,
    )
