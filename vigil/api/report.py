"""日报条目 / 项目 / 报告生成与 LLM。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import datetime
import os
import re

from .. import report_period
from .common import (
    ApiError,
    _clamp_int,
)


class ReportApiMixin:

    @staticmethod
    def _day_of(query, body=None, key="day") -> str:
        v = (query.get(key) or [""])[0] if query else (body or {}).get(key)
        v = str(v or "").strip()
        if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise ApiError(400, f"{key} 格式应为 YYYY-MM-DD")
        return v or datetime.date.today().strftime("%Y-%m-%d")

    @staticmethod
    def _report_kind(value=None, default="weekly") -> str:
        kind = str(value or default).strip().lower()
        if kind != "daily" and kind not in report_period.REPORT_KINDS:
            raise ApiError(400, "kind 必须是 daily/weekly/monthly/quarterly/annual")
        return kind

    @staticmethod
    def _period_of(kind: str, value=None) -> str:
        text = str(value or "").strip()
        if kind == "daily":
            if text and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
                raise ApiError(400, "period 格式应为 YYYY-MM-DD")
            return text or datetime.date.today().strftime("%Y-%m-%d")
        try:
            return report_period.normalize_period(
                kind, text or report_period.current_period(kind))
        except ValueError as e:
            raise ApiError(400, str(e))

    @staticmethod
    def _project_ids(query, body=None) -> list:
        raw = None
        if isinstance(body, dict) and "project_ids" in body:
            raw = body.get("project_ids")
        elif query:
            raw = query.get("project_ids")
        if raw is None:
            return []
        if not isinstance(raw, (list, tuple)):
            raw = [raw]
        out = []
        for item in raw:
            for part in str(item or "").split(","):
                part = part.strip()
                if not part:
                    continue
                try:
                    out.append(int(part))
                except ValueError:
                    raise ApiError(400, "project_ids 必须是整数")
        return sorted(set(out))

    @staticmethod
    def _scope_value(value) -> str:
        scope = str(value or "work").strip().lower()
        if scope not in ("work", "all", "custom"):
            raise ApiError(400, "scope 必须是 work/all/custom")
        return scope

    @staticmethod
    def _category_value(value) -> str:
        from ..storage import normalize_project_category
        cat = str(value or "work").strip().lower()
        if cat not in ("work", "personal"):
            raise ApiError(400, "项目类型必须是 work/personal")
        return normalize_project_category(cat)

    def report_entries(self, match, query, body):
        import datetime as _dt
        q = (query.get("q") or [""])[0]
        day = (query.get("day") or [""])[0] or None
        start_day = (query.get("start_day") or [""])[0] or None
        end_day = (query.get("end_day") or [""])[0] or None
        source = (query.get("source") or [""])[0] or None
        project_id = (query.get("project_id") or [""])[0] or None
        author = (query.get("author") or [""])[0] or None
        for name, v in (("day", day), ("start_day", start_day), ("end_day", end_day)):
            if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                raise ApiError(400, f"{name} 格式应为 YYYY-MM-DD")
        page = _clamp_int((query.get("page") or [1])[0], 1, 10000, 1)
        page_size = _clamp_int((query.get("page_size") or [20])[0], 1, 200, 20)
        filt = dict(day=day, start_day=start_day, end_day=end_day, source=source,
                    project_id=int(project_id) if project_id else None,
                    q=q or None, author=author)
        total = self.storage.count_report_entries(**filt)
        rows = self.storage.report_entries(
            order=(query.get("order") or ["desc"])[0],
            limit=page_size, offset=(page - 1) * page_size, **filt)
        return 200, {"entries": rows, "total": total, "page": page, "page_size": page_size,
                     "today": _dt.date.today().strftime("%Y-%m-%d")}

    def report_authors(self, match, query, body):
        """Git 上传人（作者）列表，供筛选下拉。

        可选 path：合并该本地仓库的提交作者（添加项目时首次同步前也能选到人）。
        """
        authors = self.storage.list_git_authors()
        path = (query.get("path") or [""])[0].strip().strip('"')
        if path:
            from ..reports import list_repo_authors
            repo_authors = list_repo_authors(path)
            by_name = {a["author"]: dict(a) for a in authors}
            for ra in repo_authors:
                if ra["author"] in by_name:
                    by_name[ra["author"]]["from_repo"] = True
                else:
                    by_name[ra["author"]] = ra
            authors = sorted(
                by_name.values(),
                key=lambda x: (-int(x.get("n") or 0), x["author"]))
        return 200, {"authors": authors}

    def report_add_entry(self, match, query, body):
        content = str(body.get("content") or "").strip()
        if not content:
            raise ApiError(400, "内容不能为空")
        day = self._day_of(None, body)
        pid = body.get("project_id")
        if pid is not None:
            try:
                pid = int(pid)
            except (TypeError, ValueError):
                raise ApiError(400, "project_id 无效")
            if not self.storage.get_report_project(pid):
                raise ApiError(404, "项目不存在")
        eid = self.storage.add_report_entry(
            day=day, content=content[:2000], source="manual",
            project_id=pid,
            title=str(body.get("title") or "").strip()[:100],
            tags=",".join(t.strip() for t in (body.get("tags") or []) if str(t).strip())[:200])
        return 200, {"entry": self.storage.get_report_entry(eid)}

    def report_update_entry(self, match, query, body):
        eid = int(match.group(1))
        if not self.storage.get_report_entry(eid):
            raise ApiError(404, "条目不存在")
        fields = {}
        if "content" in body:
            content = str(body["content"] or "").strip()
            if not content:
                raise ApiError(400, "内容不能为空")
            fields["content"] = content[:2000]
        if "title" in body:
            fields["title"] = str(body["title"] or "").strip()[:100]
        if "tags" in body:
            fields["tags"] = ",".join(t.strip() for t in (body["tags"] or []) if str(t).strip())[:200]
        if "day" in body:
            day = str(body["day"] or "").strip()
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                raise ApiError(400, "day 格式应为 YYYY-MM-DD")
            fields["day"] = day
        self.storage.update_report_entry(eid, **fields)
        return 200, {"entry": self.storage.get_report_entry(eid)}

    def report_del_entry(self, match, query, body):
        self.storage.delete_report_entry(int(match.group(1)))
        return 200, {"ok": True}

    def report_projects(self, match, query, body):
        projects = self.storage.list_report_projects()
        today = datetime.date.today().strftime("%Y-%m-%d")
        counts = {}
        for e in self.storage.report_entries(day=today):
            if e["source"] == "git" and e["project_id"]:
                counts[e["project_id"]] = counts.get(e["project_id"], 0) + 1
        return 200, {"projects": projects, "today_commits": counts}

    def report_add_project(self, match, query, body):
        path = str(body.get("path") or "").strip().strip('"')
        if not path:
            raise ApiError(400, "仓库路径不能为空")
        if not os.path.isdir(path):
            raise ApiError(400, f"目录不存在：{path}")
        if not os.path.exists(os.path.join(path, ".git")):
            raise ApiError(400, "该目录不是 git 仓库（未找到 .git）")
        name = str(body.get("name") or "").strip() or os.path.basename(path) or path
        from ..storage import normalize_author_filter
        author_filter = normalize_author_filter(body.get("author_filter"))
        category = self._category_value(body.get("category"))
        pid = self.storage.add_report_project(
            name, path, active=bool(body.get("active", True)),
            author_filter=author_filter, category=category)
        return 200, {"project": self.storage.get_report_project(pid)}

    def report_update_project(self, match, query, body):
        pid = int(match.group(1))
        project = self.storage.get_report_project(pid)
        if not project:
            raise ApiError(404, "项目不存在")
        fields = {}
        if "name" in body:
            fields["name"] = str(body["name"] or "").strip() or None
        if "path" in body:
            path = str(body["path"] or "").strip().strip('"')
            if not path:
                raise ApiError(400, "仓库路径不能为空")
            # 只改分类/名称时不重新校验旧路径（网络盘/移动硬盘可能暂时离线）
            if path != (project.get("path") or ""):
                if not os.path.isdir(path):
                    raise ApiError(400, f"目录不存在：{path}")
                if not os.path.exists(os.path.join(path, ".git")):
                    raise ApiError(400, "该目录不是 git 仓库（未找到 .git）")
            fields["path"] = path
        if "active" in body:
            fields["active"] = bool(body["active"])
        if "author_filter" in body:
            from ..storage import normalize_author_filter
            fields["author_filter"] = normalize_author_filter(body.get("author_filter"))
        if "category" in body:
            fields["category"] = self._category_value(body.get("category"))
        if fields.get("name") is None and "name" in fields:
            fields.pop("name")
        self.storage.update_report_project(pid, **fields)
        return 200, {"project": self.storage.get_report_project(pid)}

    def report_del_project(self, match, query, body):
        pid = int(match.group(1))
        delete_entries = bool(body.get("delete_entries")) or             (query.get("delete_entries") or ["0"])[0] in ("1", "true")
        self.storage.delete_report_project(pid, delete_entries=delete_entries)
        return 200, {"ok": True, "deleted_entries": delete_entries}

    def report_sync_project(self, match, query, body):
        from .. import reports as reports_mod
        pid = int(match.group(1))
        project = self.storage.get_report_project(pid)
        if not project:
            raise ApiError(404, "项目不存在")
        added, err = reports_mod.sync_project(self.storage, project)
        return 200, {"added": added, "error": err,
                     "project": self.storage.get_report_project(pid)}

    @staticmethod
    def _meta_of(raw) -> dict:
        try:
            import json
            data = json.loads(raw or "{}")
        except (TypeError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _period_meta(kind: str, period: str) -> dict:
        try:
            start, end = report_period.period_bounds(kind, period)
            label = (report_period.period_title(kind, period) if kind != "daily"
                     else period)
        except ValueError:
            start = end = period
            label = period
        return {"label": label, "start_day": start, "end_day": end}

    def report_list(self, match, query, body):
        kind = (query.get("kind") or [None])[0]
        if kind:
            kind = self._report_kind(kind)
        limit = _clamp_int((query.get("limit") or [100])[0], 1, 1000, 100)
        offset = _clamp_int((query.get("offset") or [0])[0], 0, 10 ** 6, 0)
        q = (query.get("q") or [""])[0].strip() or None
        rows = []
        for r in self.storage.list_reports(kind=kind, limit=limit, q=q, offset=offset):
            item = {"kind": r["kind"], "period": r["period"],
                    "created_at": r["created_at"],
                    "excerpt": (r["content_md"] or "")[:220],
                    "kind_label": report_period.kind_label(r["kind"]),
                    "meta": self._meta_of(r.get("meta"))}
            item.update(self._period_meta(r["kind"], r["period"]))
            rows.append(item)
        return 200, {"reports": rows,
                     "counts": self.storage.report_kind_counts()}

    def report_view(self, match, query, body):
        from .. import reports as reports_mod
        kind = self._report_kind((query.get("kind") or ["daily"])[0], default="daily")
        period = self._period_of(kind, (query.get("period") or [""])[0])
        scope = self._scope_value((query.get("scope") or ["work"])[0])
        project_ids = self._project_ids(query)
        saved = self.storage.get_report(kind, period)
        if saved:
            meta = self._meta_of(saved.get("meta"))
            return 200, {"kind": kind, "period": period, "md": saved["content_md"],
                         "exists": True, "source": "saved", "meta": meta,
                         **self._period_meta(kind, period)}
        res = reports_mod.generate(
            self.storage, kind, period, save=False, use_llm=False,
            scope=scope, project_ids=project_ids, generated_by="preview")
        return 200, {"kind": kind, "period": period, "md": res["md"],
                     "exists": False, "source": res["source"],
                     "meta": res.get("meta") or {},
                     **self._period_meta(kind, period)}

    def report_generate(self, match, query, body):
        from .. import reports as reports_mod
        kind = self._report_kind(body.get("kind"), default="daily")
        period = self._period_of(kind, body.get("period"))
        scope = self._scope_value(body.get("scope"))
        project_ids = self._project_ids(None, body)
        use_llm = body.get("use_llm", None)
        if use_llm is not None:
            use_llm = bool(use_llm)
        # preview：先出稿不落库，前端 Diff 确认后再 /api/report/save
        preview = bool(body.get("preview"))
        try:
            res = reports_mod.generate(
                self.storage, kind, period, save=not preview, use_llm=use_llm,
                scope=scope, project_ids=project_ids,
                generated_by=str(body.get("generated_by") or "manual")[:20])
        except ValueError as e:
            raise ApiError(400, str(e))
        return 200, {"kind": kind, "period": period, "preview": preview, **res}

    def report_refine(self, match, query, body):
        """对话式精修：基于当前报告正文 + 指令生成新稿（不自动覆盖存档）。"""
        from .. import reports as reports_mod
        kind = self._report_kind(body.get("kind"), default="weekly")
        period = self._period_of(kind, body.get("period"))
        instruction = str(body.get("instruction") or "").strip()
        preset = str(body.get("preset") or "").strip()
        if not instruction and preset in reports_mod.REFINE_PRESETS:
            instruction = reports_mod.REFINE_PRESETS[preset]
        if not instruction:
            raise ApiError(400, "请填写精修要求")
        md = body.get("md")
        if not (md or "").strip():
            saved = self.storage.get_report(kind, period)
            if saved:
                md = saved["content_md"]
            else:
                scope = self._scope_value(body.get("scope"))
                project_ids = self._project_ids(None, body)
                md = reports_mod.generate(
                    self.storage, kind, period, save=False, use_llm=False,
                    scope=scope, project_ids=project_ids,
                    generated_by="preview")["md"]
        history = body.get("history")
        if not isinstance(history, list):
            history = []
        from ..report_llm import report_kind_llm_config
        from ..settings_contract import llm_config
        cfg = llm_config(
            self.storage, "report",
            scene_cfg=report_kind_llm_config(self.storage, kind))
        cfg["enabled"] = True
        result, err = reports_mod.llm_refine(
            str(md), instruction, cfg, history, few_shot_kind=kind,
            storage=self.storage, chat_key=f"report:{kind}:{period}")
        if err and not result:
            return 200, {"ok": False, "error": err, "md": None}
        # 精修允许改章节（如「拆结构」），只拦空稿/严重跑短
        if result and len(result.strip()) < max(40, int(len(str(md).strip()) * 0.2)):
            return 200, {"ok": False, "error": "精修结果过短，可能跑偏，已丢弃",
                         "md": None}
        return 200, {"ok": True, "md": result, "source": "llm",
                     "kind": kind, "period": period}

    def report_save(self, match, query, body):
        """手动保存报告正文（精修稿应用到存档）。meta 不传=保留旧范围。"""
        kind = self._report_kind(body.get("kind"), default="daily")
        period = self._period_of(kind, body.get("period"))
        md = str(body.get("md") or "").strip()
        if not md:
            raise ApiError(400, "报告内容不能为空")
        raw_meta = body.get("meta")
        meta = None
        if isinstance(raw_meta, dict):
            import json
            meta = json.dumps(raw_meta, ensure_ascii=False)
        elif isinstance(raw_meta, str):
            meta = raw_meta[:20000]
        self.storage.save_report(kind, period, md, meta=meta)
        return 200, {"ok": True, "kind": kind, "period": period, "exists": True}

    def report_send(self, match, query, body):
        from .. import reports as reports_mod
        kind = self._report_kind(body.get("kind"), default="daily")
        period = self._period_of(kind, body.get("period"))
        rep = self.storage.get_report(kind, period)
        if not rep:  # 未生成过就先生成再发
            reports_mod.generate(self.storage, kind, period)
            rep = self.storage.get_report(kind, period)
        if not rep:
            raise ApiError(400, "报告生成失败，无法发送")
        title = f"工作{report_period.kind_label(kind)}"
        period_text = (period if kind == "daily"
                       else report_period.period_title(kind, period))
        subject = f"【日迹 {title}】{period_text}"
        result = self.notifier.send_custom(
            subject, rep["content_md"],
            reports_mod.report_email_html(kind, rep["content_md"]))
        return 200, {"result": result}

    def llm_providers(self, match, query, body):
        from .. import reports as reports_mod
        presets = [{"id": k, **v} for k, v in reports_mod.LLM_PROVIDERS.items()]
        return 200, {"providers": presets}

    def llm_models(self, match, query, body):
        """拉取某条连接（或临时配置）在接口上的可用模型列表。"""
        from .. import reports as reports_mod
        from ..settings_contract import connection_cfg, llm_config
        body = body or {}
        cid = str(body.get("connection_id") or "").strip()
        saved = connection_cfg(self.storage, cid) if cid else \
            llm_config(self.storage, "report")
        cfg = {
            "base_url": str(body.get("base_url") or "").strip()
            or saved.get("base_url", ""),
            "api_key": str(body.get("api_key") or "").strip()
            or saved.get("api_key", ""),
        }
        names, err = reports_mod.llm_models(cfg)
        return 200, {"ok": not err, "models": names, "error": err}

    def llm_test(self, match, query, body):
        """测试模型连通性：body 可带 connection_id（测某条已存连接），
        或 base_url/model/api_key（测未保存的配置；留空回落已存连接）。"""
        from .. import reports as reports_mod
        from ..settings_contract import connection_cfg, llm_config
        body = body or {}
        cid = str(body.get("connection_id") or "").strip()
        saved = connection_cfg(self.storage, cid) if cid else \
            llm_config(self.storage, "report")
        cfg = {
            "enabled": True,
            "base_url": str(body.get("base_url") or "").strip() or saved.get("base_url", ""),
            "model": str(body.get("model") or "").strip() or saved.get("model", ""),
            "api_key": str(body.get("api_key") or "").strip() or saved.get("api_key", ""),
        }
        if not cfg["base_url"] or not cfg["model"]:
            raise ApiError(400, "请先填写接口地址与模型")
        if not cfg["api_key"]:
            raise ApiError(400, "请先填写 API Key")
        reply, err = reports_mod.llm_test(cfg)
        if err:
            return 200, {"ok": False, "error": err}
        return 200, {"ok": True, "reply": (reply or "").strip()[:200]}
