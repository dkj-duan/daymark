"""统一 AI 场景端点（场景注册表 + 流式 job）。

按 2026-10-07 定稿设计：AI_SCENES 声明每个场景的人设、上下文注入与作用域，
上下文由服务端 context_fn 拉取而非前端拼 payload。
POST /api/ai/chat 建 job，GET /api/ai/chat/result 轮询增量（模式同 /api/ssh/ai）。
SSH 终端 AI（/api/ssh/ai*）仍是独立旧端点，后续迁移进本注册表。
"""
from __future__ import annotations

import logging
import threading
import time
import uuid

from .common import ApiError

log = logging.getLogger("vigil.ai")

# 笔记上下文限长：主流模型上下文已到 1M token，32000 字（≈2-3 万 token）
# 只是防极端长文的费用/延迟保险丝，不再是能力上限
_CONTEXT_MAX = 32000
_HEAD = 10000
_TAIL = 20000
_SELECTION_MAX = 16000
_PROMPT_MAX = 2000


def _notes_context(storage, uid):
    """笔记场景上下文：标题 + 正文（超长取头 2000 + 尾 4000）。
    正文为空返回空串——标题不单独构成可操作内容。"""
    note = storage.get_note(uid) if uid else None
    if not note or note.get("deleted"):
        return ""
    body = str(note.get("body") or "").strip()
    if not body:
        return ""
    if len(body) > _CONTEXT_MAX:
        body = body[:_HEAD] + "\n…（中间省略）…\n" + body[-_TAIL:]
    title = str(note.get("title") or "").strip()
    return f"标题：{title}\n\n正文：\n{body}" if title else body


# 动作矩阵：uses_selection=选区优先、无选区回落全文；allow_empty=空笔记可用
_NOTE_ACTIONS = {
    "continue": {
        "instruction": "请从笔记结尾处自然续写：衔接已有内容的语气、风格与 Markdown 格式，"
                       "续写 150-400 字即可停下，不要重复原文，不要任何解释、前言或结语。",
        "uses_selection": False,
        "allow_empty": False,
        "temperature": 0.6,
    },
    "summarize": {
        "instruction": "请用一段简体中文总结下面的内容，控制在 150 字内，"
                       "直接输出总结本身，不要前言。",
        "uses_selection": True,
        "allow_empty": False,
        "temperature": 0.3,
    },
    "abstract": {
        "instruction": "请把下面的内容提炼成要点列表：Markdown 无序列表（- ），"
                       "每条一行、按原文顺序、保留关键数字与结论，不要额外解释。",
        "uses_selection": True,
        "allow_empty": False,
        "temperature": 0.3,
    },
    "explain": {
        "instruction": "请解释下面内容中的核心概念或要点，面向刚接触该主题的读者，"
                       "用简体中文、Markdown 格式，控制在 300 字内。",
        "uses_selection": True,
        "allow_empty": False,
        "temperature": 0.4,
    },
    "translate": {
        "instruction": "请翻译下面的文本：原文是中文就译成英文，否则译成简体中文。"
                       "只输出译文，保留原有的 Markdown 结构与行文分段。",
        "uses_selection": True,
        "allow_empty": False,
        "temperature": 0.2,
    },
    "polish": {
        "instruction": "请改进下面的文本：修正错别字与语病，让表达更通顺、专业，"
                       "保持原意、语气与 Markdown 格式，信息量不减，只输出改进后的文本。",
        "uses_selection": True,
        "allow_empty": False,
        "temperature": 0.4,
    },
    "shorten": {
        "instruction": "请把下面的文本改得更简短：删掉冗余表述和口水话，"
                       "保留全部关键信息，只输出改写后的文本。",
        "uses_selection": True,
        "allow_empty": False,
        "temperature": 0.3,
    },
    "expand": {
        "instruction": "请把下面的文本改写得更详细：补充合理的解释与细节，"
                       "不要编造事实，保持原文的语言风格，只输出改写后的文本。",
        "uses_selection": True,
        "allow_empty": False,
        "temperature": 0.5,
    },
    # restyle：文风改写，风格词由前端经 prompt 传入（如「更正式、书面化」）
    "restyle": {
        "instruction": "",
        "uses_selection": True,
        "allow_empty": False,
        "temperature": 0.4,
    },
}

AI_SCENES = {
    "notes": {
        "label": "笔记助手",
        "system": "你是内嵌在个人笔记应用里的写作助手，帮用户续写、总结和翻译笔记。"
                  "规则：输出只包含可直接插入笔记的 Markdown 正文本身，"
                  "不要包裹在代码块里，不要任何解释、前言或结语；"
                  "用简体中文（翻译指令除外）；语气与用词贴近用户已有内容。",
        "context_fn": _notes_context,
        "scope_fn": lambda uid: f"notes:{uid or 'all'}",
        "actions": {**_NOTE_ACTIONS,
                    "custom": {
                        "instruction": "",   # 运行时取用户 prompt
                        "uses_selection": True,
                        "allow_empty": True,
                        "temperature": 0.5,
                    }},
    },
}


def _job_thread_alive(job: dict) -> bool:
    """job 的生成线程还在不在。在跑就绝不能淘汰——踢掉注册表＝前端丢产出。"""
    try:
        t = (job or {}).get("thread")
        return bool(t and t.is_alive())
    except Exception:   # noqa: BLE001 - 判定失败按「不活着」处理，靠超时兜底
        return False


class AiApiMixin:

    # ---------- 统一 AI 场景 ----------

    def _ai_jobs(self) -> dict:
        """AI 生成任务注册表：保留最近 20 个，按插入顺序淘汰最旧的已完成任务。

        不能按 job_id 排序淘汰——uuid 字典序与新旧完全无关，曾把「重写/自检
        重写」链里刚创建、正在轮询的任务误删，前端拿到 404 任务不存在。
        未完成但超过 2 小时的僵尸任务（线程已死或无人收割）也兜底淘汰。
        """
        jobs = getattr(self, "_ai_job_store", None)
        if jobs is None:
            jobs = {}
            self._ai_job_store = jobs
        elif len(jobs) > 20:
            # dict 保持插入顺序：从最旧开始踢；只踢已完成的（进行中的正被轮询）
            excess = len(jobs) - 20
            for k in list(jobs):
                if excess <= 0:
                    break
                if jobs[k].get("done"):
                    jobs.pop(k, None)
                    excess -= 1
        stale = time.time() - 2 * 3600
        for k in list(jobs):
            j = jobs[k]
            if j.get("done"):
                continue
            # 线程活着＝不是僵尸（长任务可能跑几小时）：只判龄会误杀
            if _job_thread_alive(j):
                continue
            # 无线程句柄的旧 job 用「创建时间 / 轮询心跳 / 最近活动」里最新的那个判龄
            last = float(j.get("created") or 0)
            last = max(last, float(j.get("touch") or 0))
            act = j.get("activity")
            if isinstance(act, dict):
                last = max(last, float(act.get("at") or 0))
            if last and last < stale:
                log.warning("淘汰僵尸 AI 任务 %s（超 2 小时无心跳、线程已死）", k[:8])
                jobs.pop(k, None)
        return jobs

    def ai_status(self, match, query, body):
        """前端门禁：任一模型连接已配 key 即视为可用。"""
        from ..settings_contract import has_any_key
        return 200, {"ok": True, "has_key": has_any_key(self.storage)}

    def ai_chat(self, match, query, body):
        """统一 AI 场景入口：服务端注入上下文，流式产出经 /api/ai/chat/result 拉取。"""
        from .. import reports as reports_mod
        body = body or {}
        scene = AI_SCENES.get(str(body.get("scene") or "").strip())
        if scene is None:
            raise ApiError(400, "未知的 AI 场景")
        scope = str(body.get("scope") or body.get("uid") or "").strip()
        action = str(body.get("action") or "custom").strip()
        act = scene["actions"].get(action)
        if act is None:
            raise ApiError(400, "未知的 AI 动作")
        selection = str(body.get("selection") or "").strip()[:_SELECTION_MAX]
        prompt = str(body.get("prompt") or "").strip()[:_PROMPT_MAX]
        if action == "custom":
            if not prompt:
                raise ApiError(400, "请输入要 AI 做什么")
            instruction = f"请按用户指令处理：{prompt}"
        elif action == "restyle":
            style = prompt or "更正式、书面化"
            instruction = (f"请改写下面文本的文风，让它{style}。"
                           "保持原意与信息量、Markdown 格式，只输出改写后的文本。")
        else:
            instruction = act["instruction"]

        use_selection = selection and act["uses_selection"]
        if use_selection:
            user = f"{instruction}\n\n【用户选中的文本】\n{selection}"
        else:
            ctx = scene["context_fn"](self.storage, scope)
            if not ctx and not act["allow_empty"]:
                raise ApiError(400, "笔记还是空的，先写点内容再让 AI 接手")
            user = f"{instruction}\n\n【笔记内容】\n{ctx}" if ctx else instruction

        messages_system = scene["system"]
        # 场景设置（设置 → 笔记 AI）：人设追加 / 温度 / 输出上限
        from ..settings_contract import ai_scene_settings, llm_config
        scene_cfg = ai_scene_settings(self.storage, "notes")
        extra = str(scene_cfg.get("system_extra") or "").strip()
        if extra:
            messages_system += "\n" + extra

        cfg = llm_config(self.storage, "notes")
        cfg["enabled"] = True
        if not cfg.get("api_key"):
            raise ApiError(400, "未配置 AI：请到「设置 → AI 设置」添加模型连接并填写 API Key")

        messages = [{"role": "system", "content": messages_system},
                    {"role": "user", "content": user}]
        temperature = scene_cfg.get("temperature")
        job_id = uuid.uuid4().hex
        job = {"text": "", "reasoning": "", "done": False, "error": None,
               "stop": False, "created": time.time(),
               "lock": threading.Lock()}
        self._ai_jobs()[job_id] = job

        def _work():
            def on_delta(text, reasoning):
                with job["lock"]:
                    job["text"] = text
                    job["reasoning"] = reasoning
            try:
                _, _, err = reports_mod.llm_call_stream(
                    messages, cfg,
                    temperature=(temperature if temperature is not None and temperature >= 0
                                 else act["temperature"]),
                    max_tokens=scene_cfg.get("max_tokens"),
                    on_delta=on_delta)
            except Exception as e:   # noqa: BLE001 - 任务线程兜底，别让 job 永不 done
                log.exception("AI job %s 线程异常", job_id[:8])
                err = f"任务异常终止：{e}"
            with job["lock"]:
                if err and not job["text"]:
                    job["error"] = err
                job["done"] = True

        # 线程句柄存进 job：僵尸清理靠它判「还在跑」（只判龄会误杀长任务）
        job["thread"] = threading.Thread(target=_work, name=f"ai-{job_id[:6]}",
                                         daemon=True)
        job["thread"].start()
        return 200, {"ok": True, "job_id": job_id,
                     "scope": scene["scope_fn"](scope)}

    def ai_chat_result(self, match, query, body):
        """拉取 AI 产出：正文/思考全文 + 完成标记（前端每 ~250ms 拉一次）。"""
        q = (query.get("job_id") or [""])[0]
        job = self._ai_jobs().get(q)
        if not job:
            raise ApiError(404, "任务不存在或已过期")
        with job["lock"]:
            job["touch"] = time.time()      # 轮询心跳：僵尸判定别只看创建时间
            if not job.get("polled"):
                job["polled"] = True
                log.info("前端开始轮询 job=%s（首次拉取）", q[:8])
            out = {"text": job["text"], "reasoning": job["reasoning"],
                   "done": job["done"], "error": job["error"],
                   "stop": bool(job.get("stop")),
                   # 思考按轮结构化（多轮思考不是一个大坨）+ 当前活动（防界面假死）
                   "thinking": job.get("thinking") or [],
                   "activity": job.get("activity"),
                   # 工具调用轨迹（agent 路径写入），Codex 式展示用
                   "events": job.get("events") or [],
                   # 归属（哪本书/哪章/什么动作）与工具写库次数：
                   # 切页回来重新挂上时用来定位与决定怎么落地结果
                   "meta": job.get("meta") or {},
                   "body_writes": int(job.get("body_writes") or 0)}
        if out["meta"].get("scene") == "history_qa":
            from ..history_qa import answer_citations
            pool = out["meta"].get("citations") or []
            out["meta"] = {**out["meta"], "source_checked": True, "citations": answer_citations(out["text"], pool)}
        return 200, {"ok": True, **out}

    def ai_chat_stop(self, match, query, body):
        """请求停止 AI 任务：置 stop 标志，生成线程在步骤/轮次边界检查并收尾。

        不中断进行中的单次 LLM 调用（socket 级取消复杂度高），只保证不再
        开新的动作/工具轮次——前端停止后应再拉一次 result 拿最终状态。
        """
        body = body or {}
        job_id = str(body.get("job_id") or "").strip() or \
            str((query.get("job_id") or [""])[0])
        job = self._ai_jobs().get(job_id)
        if not job:
            raise ApiError(404, "任务不存在或已过期")
        with job["lock"]:
            job["stop"] = True
        log.info("AI job %s 收到停止请求", job_id[:8])
        return 200, {"ok": True, "done": job.get("done")}

    def ai_context_sources(self, match, query, body):
        """GET /api/ai/context：返回服务端权威的 @ 上下文源列表。"""
        from .. import ai_context
        return 200, {"sources": ai_context.list_sources()}

    def ai_context(self, match, query, body):
        """统一 AI @ 上下文引用接口：返回预算裁剪且已脱敏的只读本机摘要。"""
        from .. import ai_context
        body = body or {}
        keys = body.get("keys")
        if not isinstance(keys, list):
            keys = []
        budget = body.get("budget_chars", 6000)
        q = str(body.get("query") or "").strip()
        return 200, ai_context.build_context(
            self.storage, keys, budget_chars=budget, query=q)

    # ---------- 全站 AI 用量看板 & 跨场景 Prompt 片段库 ----------

    def ai_usage_get(self, match, query, body):
        from .common import _clamp_int
        days = _clamp_int((query.get("days") or [30])[0], 1, 365, 30)
        return 200, self.storage.ai_usage_summary(days=days)

    def ai_usage_clear(self, match, query, body):
        removed = self.storage.clear_ai_usage()
        return 200, {"ok": True, "removed": removed}

    def ai_prompts_list(self, match, query, body):
        from .. import ai_prompts
        return 200, {
            "items": ai_prompts.list_snippets(self.storage),
            "presets": list(ai_prompts.PROMPT_PRESETS),
        }

    def ai_prompts_save(self, match, query, body):
        from .. import ai_prompts
        b = body or {}
        if b.get("import_presets"):
            return 200, ai_prompts.import_presets(self.storage)
        try:
            res = ai_prompts.save_snippet(
                self.storage,
                sid=b.get("id") or "",
                title=b.get("title") or "",
                content=b.get("content") or "",
                category=b.get("category") or "通用",
            )
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, res

    def ai_prompts_delete(self, match, query, body):
        from .. import ai_prompts
        return 200, ai_prompts.delete_snippet(self.storage, match.group(1))

    # ---------- 全站「向你的历史提问」AI 知识问答（本地检索增强） ----------

    def ai_history_qa_retrieve(self, match, query, body):
        """仅执行本地多源检索，即时返回命中片段（无 AI Key 时同样可用）。"""
        from .. import history_qa
        b = body or {}
        question = str(b.get("question") or "").strip()[:_PROMPT_MAX]
        if not question:
            raise ApiError(400, "请输入你想提问的内容")
        scopes = b.get("scopes") if isinstance(b.get("scopes"), list) else None
        days = int(b.get("days") or 0)
        project_id = int(b.get("project_id") or 0)
        limit = int(b.get("limit") or 10)
        res = history_qa.retrieve_history(
            self.storage, question, scopes=scopes, days=days,
            project_id=project_id, limit=limit,
        )
        return 200, {
            "ok": True,
            "query": res["query"],
            "terms": res["terms"],
            "citations": res["citations"],
            "total_scanned": res["total_scanned"],
            "total_matched": res["total_matched"],
            "project_name": res.get("project_name") or "",
        }

    def ai_history_qa_ask(self, match, query, body):
        """本地多路召回 + 启动流式全局 Copilot 任务（支持只读工具查证与写操作确认提案）。"""
        from .. import global_copilot, history_qa, reports as reports_mod
        from ..settings_contract import ai_scene_settings, llm_config

        b = body or {}
        attachments = b.get("attachments") if isinstance(b.get("attachments"), list) else []
        question = str(b.get("question") or "").strip()[:_PROMPT_MAX]
        if not question and attachments:
            question = "请查看并分析我附带的图片或文件。"
        if not question:
            raise ApiError(400, "请输入你想提问的内容")
        scopes = b.get("scopes") if isinstance(b.get("scopes"), list) else None
        days = int(b.get("days") or 0)
        project_id = int(b.get("project_id") or 0)
        limit = int(b.get("limit") or 8)
        use_history = b.get("use_history", True) is not False
        enable_tools = b.get("enable_tools", True) is not False
        attach_page = bool(b.get("attach_page"))
        active_page = b.get("active_page") if isinstance(b.get("active_page"), dict) else None
        page_context = str(b.get("page_context") or "").strip()[:120]
        history = b.get("history") if isinstance(b.get("history"), list) else []

        if use_history:
            retrieval = history_qa.retrieve_history(
                self.storage, question, scopes=scopes, days=days,
                project_id=project_id, limit=limit,
            )
        else:
            retrieval = {
                "query": question, "terms": [], "citations": [],
                "context": "", "total_scanned": 0, "total_matched": 0,
                "project_name": "",
            }

        page_doc = history_qa.build_page_context(self.storage, active_page) if attach_page else None
        memories = history_qa.list_global_memory(self.storage)

        cfg = llm_config(self.storage, "notes")
        cfg["enabled"] = True
        if not cfg.get("api_key"):
            return 200, {
                "ok": True,
                "no_ai_key": True,
                "citations": retrieval["citations"],
                "terms": retrieval["terms"],
                "total_scanned": retrieval["total_scanned"],
                "total_matched": retrieval["total_matched"],
                "message": "尚未配置 AI 模型 Key" + (
                    "，已为你先展示本地检索命中的历史记录；配置后即可直接流式对话。"
                    if use_history else "，请到「设置 → AI 设置」添加模型连接后即可对话。"
                ),
            }

        scene_cfg = ai_scene_settings(self.storage, "notes")
        messages = history_qa.build_qa_messages(
            question, retrieval, history=history,
            use_history=use_history, page_context=page_context,
            page_doc=page_doc, attachments=attachments, memories=memories,
        )
        temperature = scene_cfg.get("temperature")
        eff_temp = temperature if temperature is not None and temperature >= 0 else 0.25

        job_id = uuid.uuid4().hex
        job = {
            "text": "",
            "reasoning": "",
            "done": False,
            "error": None,
            "stop": False,
            "created": time.time(),
            "lock": threading.Lock(),
            "events": [],
            "activity": None,
            "history_filter": {"enabled": use_history, "scopes": scopes, "days": days, "project_id": project_id},
            "meta": {
                "scene": "history_qa",
                "citations": retrieval["citations"],
                "proposals": [],
                "terms": retrieval["terms"],
                "total_scanned": retrieval["total_scanned"],
                "total_matched": retrieval["total_matched"],
                "model": cfg.get("model") or "",
            },
        }
        self._ai_jobs()[job_id] = job

        def _work():
            if enable_tools:
                global_copilot.run_copilot_job(
                    self.storage, reports_mod, job, messages, cfg,
                    temperature=eff_temp,
                    max_tokens=scene_cfg.get("max_tokens"),
                )
                return

            def on_delta(text, reasoning):
                with job["lock"]:
                    job["text"] = text
                    job["reasoning"] = reasoning

            try:
                _, _, err = reports_mod.llm_call_stream(
                    messages, cfg,
                    temperature=eff_temp,
                    max_tokens=scene_cfg.get("max_tokens"),
                    on_delta=on_delta,
                    usage_scene="history_qa",
                )
            except TypeError:
                try:
                    _, _, err = reports_mod.llm_call_stream(
                        messages, cfg,
                        temperature=eff_temp,
                        max_tokens=scene_cfg.get("max_tokens"),
                        on_delta=on_delta,
                    )
                except Exception as exc:   # noqa: BLE001
                    log.exception("History QA job %s 异常", job_id[:8])
                    err = f"问答任务异常终止：{exc}"
            except Exception as exc:   # noqa: BLE001
                log.exception("History QA job %s 异常", job_id[:8])
                err = f"问答任务异常终止：{exc}"
            with job["lock"]:
                if err and not job["text"]:
                    job["error"] = err
                job["done"] = True

        job["thread"] = threading.Thread(target=_work, name=f"qa-{job_id[:6]}", daemon=True)
        job["thread"].start()
        return 200, {
            "ok": True,
            "job_id": job_id,
            "citations": [],
            "terms": retrieval["terms"],
            "total_scanned": retrieval["total_scanned"],
            "total_matched": retrieval["total_matched"],
            "page_doc_label": page_doc["label"] if page_doc else "",
            "model": cfg.get("model") or "",
        }

    def ai_copilot_execute(self, match, query, body):
        """执行用户在全局 AI 对话确认卡片中勾选批准的本地写操作。"""
        from .. import global_copilot
        b = body or {}
        actions = b.get("actions")
        if not isinstance(actions, list) or not actions:
            raise ApiError(400, "请先勾选至少一项待确认操作")
        try:
            res = global_copilot.execute_approved_actions(
                self.storage, actions, scheduler=getattr(self, "scheduler", None),
            )
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, res

    def ai_history_qa_extract_file(self, match, query, body):
        """解析拖入/粘贴到 AI 对话的本地文件或图片（图片自动压缩 + 本机 OCR；文档抽纯文本并脱敏）。"""
        import base64
        from .. import history_qa
        b = body or {}
        name = str(b.get("name") or "").strip()[:200]
        raw_b64 = str(b.get("data_base64") or "").strip()
        if not name or not raw_b64:
            raise ApiError(400, "缺少文件名或内容")
        if len(raw_b64) > 14 * 1024 * 1024:
            raise ApiError(400, "单个附件不能超过 10 MB")
        try:
            raw = base64.b64decode(raw_b64)
        except Exception as exc:
            raise ApiError(400, f"文件内容解码失败：{exc}") from exc
        if len(raw) > 10 * 1024 * 1024:
            raise ApiError(400, "单个附件不能超过 10 MB")
        try:
            res = history_qa.extract_attachment_bytes(name, raw, max_chars=8000)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, {"ok": True, **res}

    def ai_global_memory_list(self, match, query, body):
        from .. import history_qa
        return 200, {"items": history_qa.list_global_memory(self.storage)}

    def ai_global_memory_add(self, match, query, body):
        from .. import history_qa
        b = body or {}
        try:
            res = history_qa.add_global_memory(self.storage, b.get("text") or "")
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, {"ok": True, **res}

    def ai_global_memory_delete(self, match, query, body):
        from .. import history_qa
        return 200, history_qa.delete_global_memory(self.storage, match.group(1))

    # ---------- 全局 AI 对话 SQLite 持久化 ----------

    def ai_global_chat_list(self, match, query, body):
        items = self.storage.list_global_chat_sessions()
        return 200, {"ok": True, "sessions": items}

    def ai_global_chat_save(self, match, query, body):
        b = body or {}
        sess = b.get("session") if isinstance(b.get("session"), dict) else b
        try:
            saved = self.storage.upsert_global_chat_session(sess)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, {"ok": True, "session": saved}

    def ai_global_chat_import(self, match, query, body):
        b = body or {}
        sessions = b.get("sessions") if isinstance(b.get("sessions"), list) else []
        imported = self.storage.import_global_chat_sessions(sessions)
        return 200, {"ok": True, "imported": imported, "sessions": self.storage.list_global_chat_sessions()}

    def ai_global_chat_delete(self, match, query, body):
        removed = self.storage.delete_global_chat_session(match.group(1))
        return 200, {"ok": True, "removed": removed}

    # ---------- 截图 / 钉图一键问 AI 暂存通道 ----------

    def _pending_ai_image_store(self) -> dict:
        store = getattr(self, "_pending_ai_img", None)
        if store is None:
            store = {"lock": threading.Lock(), "item": None}
            self._pending_ai_img = store
        return store

    def queue_ai_image_bytes(self, png_bytes: bytes, *, name: str = "截图.png", prompt: str = "") -> dict:
        """桌面截图/钉图「问 AI」调用：压缩 + 本机 OCR，写入暂存槽并返回附件对象。"""
        from .. import history_qa
        att = history_qa.extract_attachment_bytes(name or "截图.png", png_bytes)
        payload = {
            "id": uuid.uuid4().hex[:10],
            "attachment": att,
            "prompt": str(prompt or "").strip()[:1000],
            "at": time.time(),
        }
        store = self._pending_ai_image_store()
        with store["lock"]:
            store["item"] = payload
        return payload

    def ai_ask_image(self, match, query, body):
        """POST /api/ai/ask-image：将 Base64 截图解析并挂入 AI 问答暂存通道。"""
        import base64
        b = body or {}
        name = str(b.get("name") or "截图.png").strip()[:200] or "截图.png"
        raw_b64 = str(b.get("data_base64") or b.get("image") or "").strip()
        if "," in raw_b64 and raw_b64.lower().startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1]
        if not raw_b64:
            raise ApiError(400, "缺少截图内容")
        if len(raw_b64) > 14 * 1024 * 1024:
            raise ApiError(400, "图片超过 10 MB 限制")
        try:
            raw = base64.b64decode(raw_b64)
        except Exception as exc:
            raise ApiError(400, f"图片解码失败：{exc}") from exc
        try:
            payload = self.queue_ai_image_bytes(raw, name=name, prompt=str(b.get("prompt") or ""))
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, {"ok": True, **payload}

    def ai_pending_image(self, match, query, body):
        """GET /api/ai/pending-image：前端聚焦时消费一次待问 AI 的截图（超 5 分钟自动失效）。"""
        store = self._pending_ai_image_store()
        consume = str((query.get("consume") or ["1"])[0]) != "0"
        with store["lock"]:
            item = store["item"]
            if item and time.time() - float(item.get("at") or 0) > 300:
                store["item"] = None
                item = None
            if item and consume:
                store["item"] = None
        return 200, {"ok": True, "item": item}
