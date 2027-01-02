"""GitHub 热榜 API（浏览器与桌面桥共用 JSON 路由）。"""
from __future__ import annotations
import logging
_log = logging.getLogger("vigil.trending")

from .common import ApiError


class TrendingApiMixin:

    def trending_my_repos(self, match, query, body):
        from .. import github_repos

        try:
            page = int((query.get("page") or ["1"])[0])
            size = int((query.get("page_size") or [str(github_repos.PAGE_SIZE)])[0])
        except (ValueError, TypeError):
            raise ApiError(400, "页码必须是正整数。") from None
        if not 1 <= page <= 10000 or not 1 <= size <= 100:
            raise ApiError(400, "仓库页码超出范围。")
        affiliation = str((query.get("affiliation") or ["owner"])[0] or "owner").strip()
        if affiliation not in ("owner", "all"):
            raise ApiError(400, "仓库范围参数无效。")
        try:
            return 200, github_repos.list_repos(self.storage, page, size, affiliation=affiliation)
        except github_repos.GithubRepoError as exc:
            raise ApiError(exc.status, str(exc)) from None

    def trending_my_repos_dashboard(self, match, query, body):
        from .. import github_workspace_ext
        from ..github_repos import GithubRepoError

        scope = str((query.get("scope") or ["owned"])[0] or "owned").strip()
        if scope not in ("owned", "all"):
            scope = "owned"
        try:
            return 200, github_workspace_ext.dashboard(self.storage, scope=scope)
        except GithubRepoError as exc:
            raise ApiError(exc.status, str(exc)) from None

    def trending_my_repos_notifications(self, match, query, body):
        from .. import github_workspace_ext
        from ..github_repos import GithubRepoError

        include_all = str((query.get("all") or [""])[0] or "").lower() in ("1", "true", "yes")
        try:
            return 200, github_workspace_ext.notifications(self.storage, include_all=include_all)
        except GithubRepoError as exc:
            raise ApiError(exc.status, str(exc)) from None

    def trending_my_repos_notifications_read(self, match, query, body):
        from .. import github_workspace_ext
        from ..github_repos import GithubRepoError

        tid = str((body or {}).get("thread_id") or "").strip()
        try:
            return 200, github_workspace_ext.mark_notification_read(self.storage, thread_id=tid)
        except GithubRepoError as exc:
            raise ApiError(exc.status, str(exc)) from None

    def trending_my_repos_rate_limit(self, match, query, body):
        from .. import github_repos

        refresh = str((query.get("refresh") or [""])[0] or "") in ("1", "true", "yes")
        try:
            return 200, github_repos.get_rate_limit(self.storage, refresh=refresh)
        except github_repos.GithubRepoError as exc:
            raise ApiError(exc.status, str(exc)) from None

    def trending_github_star_toggle(self, match, query, body):
        from .. import trending_extra

        b = body or {}
        repo = str(b.get("repo") or "").strip()
        starred = bool(b.get("starred", True))
        res = trending_extra.github_set_star(self.storage, repo, starred)
        if not res.get("ok"):
            raise ApiError(400, res.get("error") or "操作失败")
        return 200, res

    def trending_github_fork(self, match, query, body):
        from .. import trending_extra

        b = body or {}
        repo = str(b.get("repo") or "").strip()
        res = trending_extra.github_fork_repo(self.storage, repo)
        if not res.get("ok"):
            raise ApiError(400, res.get("error") or "Fork 失败")
        return 200, res

    def trending_github_watch(self, match, query, body):
        from .. import trending_extra

        b = body or {}
        repo = str(b.get("repo") or "").strip()
        subscribed = bool(b.get("subscribed", True))
        res = trending_extra.github_watch_repo(self.storage, repo, subscribed)
        if not res.get("ok"):
            raise ApiError(400, res.get("error") or "订阅操作失败")
        return 200, res

    def trending_my_repo_save(self, match, query, body):
        from .. import github_repos

        if not isinstance(body, dict):
            raise ApiError(400, "请提供仓库信息。")
        try:
            if match.group(1):
                return 200, github_repos.update_repo(self.storage, body)
            return 201, github_repos.create_repo(self.storage, body)
        except github_repos.GithubRepoError as exc:
            raise ApiError(exc.status, str(exc)) from None

    def trending_my_repo_read(self, match, query, body):
        from .. import github_workspace
        from ..github_repos import GithubRepoError

        fields = {key: values[0] for key, values in query.items() if values}
        try:
            return 200, github_workspace.read(self.storage, match[1], fields)
        except GithubRepoError as exc:
            raise ApiError(exc.status, str(exc)) from None

    def trending_my_repo_action(self, match, query, body):
        from .. import github_workspace
        from ..github_repos import GithubRepoError

        if not isinstance(body, dict):
            raise ApiError(400, "请提供有效的操作内容。")
        try:
            if match[1] == "ai-stream":
                return 200, github_workspace.start_ai_stream(
                    self.storage, body, self._ai_jobs())
            return 200, github_workspace.act(self.storage, match[1], body)
        except GithubRepoError as exc:
            raise ApiError(exc.status, str(exc)) from None

    def trending_get(self, match, query, body):
        """GET /api/trending?scope=new|rising|top|ai&lang=Python&date=YYYY-MM-DD&refresh=1

        读当天缓存（无则现场抓取并落库）；refresh=1 强制重抓。
        **scopes / langs 随包返回**：口径与语言的真源只有 trending._SCOPE_SPECS /
        LANGS 一处，前端页签按它渲染——加一个榜要改两处迟早漂移。
        永远 200：错误放 body.error 由页面内展示（对齐启动器的失败态）。
        """
        from .. import trending

        def q(k, d=""):
            return str((query.get(k) or [d])[0] or d).strip()
        scope = q("scope", trending.DEFAULT_SCOPE)
        if scope not in trending.SCOPES:
            raise ApiError(400, f"scope 必须是 {' / '.join(trending.SCOPES)}")
        lang = q("lang")
        if lang and lang not in trending.LANGS:
            raise ApiError(400, "语言不在支持列表里")
        date = q("date") or None
        if date and len(date) != 10:
            raise ApiError(400, "date 需为 YYYY-MM-DD")
        refresh = q("refresh") in ("1", "true", "yes")
        out = trending.get_day(self.storage, scope, date,
                               refresh=refresh, lang=lang)
        from .. import trending_extra
        trending_extra.attach_sparklines(self.storage, out.get("items") or [])
        out["scopes"] = trending.scope_specs()
        out["langs"] = trending.lang_specs()
        out["read_repos"] = sorted(self.storage.gh_read_set())
        out["starred_repos"] = sorted(self.storage.gh_starred_set())
        out["prefs"] = trending_extra.get_prefs(self.storage)
        return 200, out

    def trending_item_summarize(self, match, query, body):
        """POST /api/trending/item-summarize {scope, lang?, date?, repo, regen?}：
        对榜单里的单个项目生成 AI 解读，写回缓存后返回整包。
        regen=true 强制重新解读并覆盖旧结果（默认已解读的直接回读）。"""
        from .. import trending
        body = body or {}
        scope = str(body.get("scope") or trending.DEFAULT_SCOPE)
        if scope not in trending.SCOPES:
            raise ApiError(400, f"scope 必须是 {' / '.join(trending.SCOPES)}")
        lang = str(body.get("lang") or "").strip()
        if lang and lang not in trending.LANGS:
            raise ApiError(400, "语言不在支持列表里")
        repo = str(body.get("repo") or "").strip()
        if not repo or "/" not in repo:
            raise ApiError(400, "缺少 repo（owner/name）")
        date = str(body.get("date") or "").strip() or None
        out = trending.summarize_item(self.storage, scope, repo, date,
                                      regen=bool(body.get("regen")), lang=lang)
        return 200, out

    def trending_ai_search(self, match, query, body):
        """POST /api/trending/ai-search {q, limit?, mode?, rerank?, exclude_archived?,
        exclude_awesome?, exclude_starred?, overrides?}：自然语言找 GitHub 项目。

        支持多路召回、GraphQL 富信息检索（需 Token）、自动放宽与 AI 语义精排；
        没配 Key 自动降级为原文直搜——功能永远可用。错误放 body 内由页面展示，
        与榜单接口「永远 200」的口径一致。"""
        from .. import trending_search
        b = body or {}
        limit = b.get("limit")
        try:
            limit = int(limit) if limit is not None else 20
        except (TypeError, ValueError):
            limit = 20
        overrides = b.get("overrides") if isinstance(b.get("overrides"), dict) else None
        try:
            max_stale_months = max(0, min(60, int(b.get("max_stale_months") or 0)))
        except (TypeError, ValueError):
            max_stale_months = 0
        return 200, trending_search.ai_search(
            self.storage,
            str(b.get("q") or ""),
            limit=limit,
            mode=str(b.get("mode") or "balanced"),
            rerank=bool(b.get("rerank", True)),
            exclude_archived=bool(b.get("exclude_archived", True)),
            exclude_awesome=bool(b.get("exclude_awesome", True)),
            exclude_starred=bool(b.get("exclude_starred", False)),
            max_stale_months=max_stale_months,
            overrides=overrides,
        )

    def trending_search_summarize(self, match, query, body):
        """POST /api/trending/search-summarize {repo, regen?}：
        AI 找项目 / 收藏条目的 AI 解读（结果缓存到 search:<repo>，
        已收藏则同步回收藏行）。"""
        from .. import trending_search
        b = body or {}
        repo = str(b.get("repo") or "").strip()
        if not repo or "/" not in repo:
            raise ApiError(400, "缺少 repo（owner/name）")
        return 200, trending_search.summarize_search_item(
            self.storage, repo, regen=bool(b.get("regen")))

    def trending_fav_add(self, match, query, body):
        """POST /api/trending/fav {repo, name?, desc?, url?, stars?, lang?, topics?, ai?}：
        收藏（upsert）。"""
        from .. import trending
        meta = body or {}
        repo = str(meta.get("repo") or "").strip()
        if not repo or "/" not in repo:
            raise ApiError(400, "缺少 repo（owner/name）")
        self.storage.gh_fav_add({**meta, "repo": repo})
        return 200, {"ok": True, "repo": repo,
                     "favs": sorted(self.storage.gh_fav_repos())}

    def trending_fav_remove(self, match, query, body):
        """POST /api/trending/fav/remove {repo}：取消收藏。"""
        repo = str((body or {}).get("repo") or "").strip()
        if not repo:
            raise ApiError(400, "缺少 repo")
        self.storage.gh_fav_remove(repo)
        return 200, {"ok": True, "repo": repo,
                     "favs": sorted(self.storage.gh_fav_repos())}

    def trending_fav_list(self, match, query, body):
        """GET /api/trending/favs：收藏列表 + repo 集合（卡片状态标记用）。"""
        favs = self.storage.gh_fav_list()
        return 200, {"ok": True, "items": favs,
                     "favs": sorted(f["repo"] for f in favs)}

    def trending_github_device_code(self, match, query, body):
        """POST /api/trending/github/device-code：发起 GitHub 设备授权，回授权码。"""
        from .. import trending
        try:
            out = trending.device_auth_start()
        except Exception as e:   # noqa: BLE001 - GitHub 侧故障统一成 502 中文提示
            raise ApiError(502, f"GitHub 授权服务不可用：{e}") from e
        return 200, out

    def trending_github_device_token(self, match, query, body):
        """POST /api/trending/github/device-token {device_code}：
        轮询授权结果；成功时后端直接校验并把 token 落进设置。"""
        from .. import trending
        code = str((body or {}).get("device_code") or "").strip()
        if not code:
            raise ApiError(400, "缺少 device_code")
        return 200, trending.device_auth_poll(self.storage, code)

    # ---------- 详情抽屉 / 流式 AI 解读 / 追问 ----------

    def trending_detail(self, match, query, body):
        """GET /api/trending/detail?repo=owner/name&refresh=1"""
        from .. import trending_extra
        repo = str((query.get("repo") or [""])[0] or "").strip()
        if not repo or "/" not in repo:
            raise ApiError(400, "缺少有效 repo（owner/name）")
        refresh = str((query.get("refresh") or [""])[0] or "").lower() in ("1", "true", "yes")
        return 200, trending_extra.repo_detail(self.storage, repo, refresh=refresh)

    def trending_ai_stream(self, match, query, body):
        """POST /api/trending/ai-stream {repo, scope?, lang?, date?, question?, regen?}
        复用 /api/ai/chat/result 与 /api/ai/chat/stop 实现流式解读与追问。"""
        import json as _json
        import threading
        import time
        import uuid
        from .. import reports as reports_mod
        from .. import trending, trending_extra, trending_search
        from ..settings_contract import ai_scene_settings, llm_config, scene_llm_params

        b = body or {}
        repo = str(b.get("repo") or "").strip()
        if not repo or "/" not in repo:
            raise ApiError(400, "缺少有效 repo（owner/name）")
        scope = str(b.get("scope") or "").strip()
        lang = str(b.get("lang") or "").strip()
        date = str(b.get("date") or "").strip() or trending._today_str()
        question = str(b.get("question") or "").strip()

        cfg = llm_config(self.storage, "github")
        if not (cfg.get("api_key") and cfg.get("base_url")):
            raise ApiError(400, "未配置 AI：请先在热榜页右上角 AI 设置中选择模型并填写 API Key")
        scene = ai_scene_settings(self.storage, "github")
        temperature, max_tokens = scene_llm_params(
            self.storage, "github", temp_fallback=0.35, tokens_fallback=2048)

        # 获取仓库元数据和 README（优先走短时详情缓存，避免重复请求 API）
        detail = trending_extra.repo_detail(self.storage, repo, refresh=False)
        meta = detail.get("meta") or {}
        readme = str(detail.get("readme") or "")
        extra = str(scene.get("system_extra") or "").strip()
        system = trending._ITEM_SYSTEM + (f"\n\n【追加要求】\n{extra}" if extra else "")

        payload = {
            "repo": repo,
            "desc": meta.get("desc") or "",
            "stars": meta.get("stars") or 0,
            "forks": meta.get("forks") or 0,
            "lang": meta.get("lang") or "",
            "license": meta.get("license") or "",
            "created": meta.get("created_at") or "",
            "topics": meta.get("topics") or [],
        }
        user = f"项目数据（JSON）：\n{_json.dumps(payload, ensure_ascii=False)}"
        if readme:
            user += f"\n\nREADME（解读主要依据）：\n{readme[:trending.README_MAX_CHARS]}"
        if question:
            prev_ai = str(b.get("prev_ai") or detail.get("ai") or "").strip()
            system = (
                "你是资深开源项目分析师，结合项目元数据与 README 回答用户的具体追问。"
                "使用简洁简体中文 Markdown，命令/配置须忠实于 README，绝不编造。"
                + (f"\n\n【追加要求】\n{extra}" if extra else "")
            )
            if prev_ai:
                user += f"\n\n【此前解读摘要】\n{prev_ai[:3000]}"
            user += f"\n\n【用户追问】\n{question}"

        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

        job_id = uuid.uuid4().hex
        job = {
            "text": "",
            "reasoning": "",
            "done": False,
            "error": None,
            "stop": False,
            "created": time.time(),
            "meta": {"repo": repo, "model": cfg.get("model") or "", "is_followup": bool(question)},
            "lock": threading.Lock(),
        }
        self._ai_jobs()[job_id] = job

        def _work():
            def on_delta(text, reasoning):
                with job["lock"]:
                    if job["stop"]:
                        return
                    job["text"] = text
                    job["reasoning"] = reasoning

            try:
                final_text, _, err = reports_mod.llm_call_stream(
                    messages, cfg,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    on_delta=on_delta,
                )
            except Exception as exc:
                err = f"解读异常终止：{exc}"
                final_text = ""

            with job["lock"]:
                stopped = bool(job["stop"])
                if err and not job["text"] and not stopped:
                    job["error"] = err
                out_text = job["text"] or final_text or ""
                job["done"] = True

            # 首次完整解读写回对应缓存（追问不覆盖主解读）
            if not question and not stopped and out_text.strip():
                try:
                    # 1) 同步到榜单缓存（若命中）
                    if scope and scope in trending.SCOPES:
                        k = trending.cache_key(date, scope, lang)
                        row = self.storage.gh_trending_get(k)
                        if row and isinstance(row.get("items"), list):
                            changed = False
                            for it in row["items"]:
                                if str(it.get("full_name")) == repo:
                                    it["ai"] = out_text
                                    changed = True
                                    break
                            if changed:
                                self.storage.gh_trending_set(k, row)
                    # 2) 同步到搜索缓存与收藏行
                    self.storage.gh_trending_set(f"search:{repo}", {"ai": out_text})
                    if self.storage.gh_fav_get(repo) is not None:
                        self.storage.gh_fav_update_meta(repo, ai=out_text)
                except Exception as _exc:
                    _log.debug("忽略非致命异常（%s）", _exc)

        job["thread"] = threading.Thread(target=_work, name=f"gh-ai-{job_id[:6]}", daemon=True)
        job["thread"].start()
        return 200, {"ok": True, "job_id": job_id, "model": cfg.get("model") or ""}

    # ---------- 翻译 / 对比 / 已读 / 偏好 ----------

    def trending_translate(self, match, query, body):
        """POST /api/trending/translate {items: [{repo, desc}]}"""
        from .. import trending_extra
        items = (body or {}).get("items") or []
        return 200, trending_extra.translate_descriptions(self.storage, items)

    def trending_compare(self, match, query, body):
        """POST /api/trending/compare {repos: ['owner/a', 'owner/b']}"""
        from .. import trending_extra
        repos = (body or {}).get("repos") or []
        return 200, trending_extra.compare_repos(self.storage, repos)

    def trending_read(self, match, query, body):
        """POST /api/trending/read {repos: [...], read?: true}"""
        b = body or {}
        repos = b.get("repos") or ([] if not b.get("repo") else [b.get("repo")])
        read = bool(b.get("read", True))
        self.storage.gh_read_mark(repos, read=read)
        return 200, {"ok": True, "read_repos": sorted(self.storage.gh_read_set())}

    def trending_prefs_get(self, match, query, body):
        from .. import trending_extra
        return 200, {"ok": True, "prefs": trending_extra.get_prefs(self.storage)}

    def trending_prefs_save(self, match, query, body):
        from .. import trending_extra
        prefs = trending_extra.save_prefs(self.storage, body or {})
        return 200, {"ok": True, "prefs": prefs}

    # ---------- 收藏进阶 / Release 巡检 / GitHub 账号 Star ----------

    def trending_fav_meta(self, match, query, body):
        """POST /api/trending/fav/meta {repo, tags?, note?, status?}"""
        b = body or {}
        repo = str(b.get("repo") or "").strip()
        if not repo:
            raise ApiError(400, "缺少 repo")
        updated = self.storage.gh_fav_update_meta(
            repo,
            tags=b.get("tags") if "tags" in b else None,
            note=b.get("note") if "note" in b else None,
            status=b.get("status") if "status" in b else None,
        )
        if updated is None:
            raise ApiError(404, "该仓库尚未收藏")
        return 200, {"ok": True, "item": updated, "items": self.storage.gh_fav_list()}

    def trending_fav_check_releases(self, match, query, body):
        """POST /api/trending/fav/check-releases"""
        from .. import trending_extra
        return 200, trending_extra.check_fav_releases(self.storage)

    def trending_github_stars_get(self, match, query, body):
        return 200, {"ok": True, "starred_repos": sorted(self.storage.gh_starred_set())}

    def trending_github_stars_sync(self, match, query, body):
        from .. import trending_extra
        import_to_favs = bool((body or {}).get("import_to_favs", False))
        return 200, trending_extra.sync_github_stars(self.storage, import_to_favs=import_to_favs)

    # ---------- 简报导出 & 联动笔记/待办 ----------

    def trending_export_digest(self, match, query, body):
        """POST /api/trending/export-digest {title?, items, include_ai?, save_note?}"""
        from .. import trending_extra
        b = body or {}
        items = b.get("items") or []
        if not isinstance(items, list) or not items:
            raise ApiError(400, "没有可导出的项目")
        title = str(b.get("title") or "").strip()
        md = trending_extra.build_digest_markdown(
            title, items, include_ai=bool(b.get("include_ai", True)))
        note_uid = ""
        if b.get("save_note"):
            created = self.storage.add_note(
                title=title or f"GitHub 热榜简报",
                body=md,
                tags="github,热榜简报",
                folder="GitHub",
            )
            note_uid = created.get("uid") or ""
        return 200, {"ok": True, "markdown": md, "note_uid": note_uid}

    def trending_to_note(self, match, query, body):
        """POST /api/trending/to-note {repo, desc?, url?, stars?, lang?, ai?, note?, readme?}"""
        from .. import trending_extra
        b = body or {}
        repo = str(b.get("repo") or "").strip()
        if not repo or "/" not in repo:
            raise ApiError(400, "缺少 repo（owner/name）")
        created = trending_extra.create_research_note(
            self.storage,
            repo,
            desc=str(b.get("desc") or ""),
            url=str(b.get("url") or ""),
            stars=int(b.get("stars") or 0),
            lang=str(b.get("lang") or ""),
            ai=str(b.get("ai") or ""),
            note=str(b.get("note") or ""),
            readme_excerpt=str(b.get("readme") or ""),
        )
        return 200, {"ok": True, "note": created}

    def trending_to_todo(self, match, query, body):
        """POST /api/trending/to-todo {repo, desc?, url?, lang?}"""
        from .. import trending_extra
        b = body or {}
        repo = str(b.get("repo") or "").strip()
        if not repo or "/" not in repo:
            raise ApiError(400, "缺少 repo（owner/name）")
        todo_id = trending_extra.create_trial_todo(
            self.storage,
            repo,
            desc=str(b.get("desc") or ""),
            url=str(b.get("url") or ""),
            lang=str(b.get("lang") or ""),
        )
        return 200, {"ok": True, "todo_id": todo_id}
