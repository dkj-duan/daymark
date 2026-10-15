"""日报条目 / 项目 / 报告生成与 LLM。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import datetime
import os
import re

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
        pid = self.storage.add_report_project(
            name, path, active=bool(body.get("active", True)),
            author_filter=author_filter)
        return 200, {"project": self.storage.get_report_project(pid)}

    def report_update_project(self, match, query, body):
        pid = int(match.group(1))
        if not self.storage.get_report_project(pid):
            raise ApiError(404, "项目不存在")
        fields = {}
        if "name" in body:
            fields["name"] = str(body["name"] or "").strip() or None
        if "path" in body:
            fields["path"] = str(body["path"] or "").strip().strip('"')
        if "active" in body:
            fields["active"] = bool(body["active"])
        if "author_filter" in body:
            from ..storage import normalize_author_filter
            fields["author_filter"] = normalize_author_filter(body.get("author_filter"))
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

    def report_list(self, match, query, body):
        kind = (query.get("kind") or [None])[0]
        if kind not in (None, "daily", "weekly"):
            raise ApiError(400, "kind 必须是 daily/weekly")
        limit = _clamp_int((query.get("limit") or [50])[0], 1, 200, 50)
        q = (query.get("q") or [""])[0].strip() or None
        rows = [{"kind": r["kind"], "period": r["period"], "created_at": r["created_at"],
                 "excerpt": (r["content_md"] or "")[:220]}
                for r in self.storage.list_reports(kind=kind, limit=limit, q=q)]
        return 200, {"reports": rows}

    def report_view(self, match, query, body):
        from .. import reports as reports_mod
        kind = (query.get("kind") or ["daily"])[0]
        if kind not in ("daily", "weekly"):
            raise ApiError(400, "kind 必须是 daily/weekly")
        period = self._day_of(query, key="period")
        saved = self.storage.get_report(kind, period)
        if saved:
            return 200, {"kind": kind, "period": period, "md": saved["content_md"],
                         "exists": True, "source": "saved"}
        md = reports_mod.build_daily(self.storage, period) if kind == "daily" else \
            reports_mod.build_weekly(self.storage, datetime.date.fromisoformat(period))
        return 200, {"kind": kind, "period": period, "md": md,
                     "exists": False, "source": "template"}

    def report_generate(self, match, query, body):
        from .. import reports as reports_mod
        kind = str(body.get("kind") or "daily")
        if kind not in ("daily", "weekly"):
            raise ApiError(400, "kind 必须是 daily/weekly")
        period = self._day_of(None, body, key="period")
        use_llm = body.get("use_llm", None)
        if use_llm is not None:
            use_llm = bool(use_llm)
        # preview：先出稿不落库，前端 Diff 确认后再 /api/report/save
        preview = bool(body.get("preview"))
        res = reports_mod.generate(self.storage, kind, period,
                                   save=not preview, use_llm=use_llm)
        return 200, {"kind": kind, "period": period, "preview": preview, **res}

    def report_refine(self, match, query, body):
        """对话式精修：基于当前报告正文 + 指令生成新稿（不自动覆盖存档）。"""
        from .. import reports as reports_mod
        kind = str(body.get("kind") or "weekly")
        if kind not in ("daily", "weekly"):
            raise ApiError(400, "kind 必须是 daily/weekly")
        period = self._day_of(None, body, key="period")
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
                md = (reports_mod.build_daily(self.storage, period)
                      if kind == "daily"
                      else reports_mod.build_weekly(
                          self.storage, datetime.date.fromisoformat(period)))
        history = body.get("history")
        if not isinstance(history, list):
            history = []
        from ..settings_contract import llm_config
        cfg = llm_config(self.storage, "report")
        cfg["enabled"] = True
        result, err = reports_mod.llm_refine(
            str(md), instruction, cfg, history,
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
        """手动保存报告正文（精修稿应用到存档）。"""
        kind = str(body.get("kind") or "daily")
        if kind not in ("daily", "weekly"):
            raise ApiError(400, "kind 必须是 daily/weekly")
        period = self._day_of(None, body, key="period")
        md = str(body.get("md") or "").strip()
        if not md:
            raise ApiError(400, "报告内容不能为空")
        self.storage.save_report(kind, period, md)
        return 200, {"ok": True, "kind": kind, "period": period, "exists": True}

    def report_send(self, match, query, body):
        from .. import reports as reports_mod
        kind = str(body.get("kind") or "daily")
        if kind not in ("daily", "weekly"):
            raise ApiError(400, "kind 必须是 daily/weekly")
        period = self._day_of(None, body, key="period")
        rep = self.storage.get_report(kind, period)
        if not rep:  # 未生成过就先生成再发
            reports_mod.generate(self.storage, kind, period)
            rep = self.storage.get_report(kind, period)
        title = "工作日报" if kind == "daily" else "工作周报"
        subject = f"【日迹 {title}】{period}"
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
