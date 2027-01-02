"""设置域：各业务域保存校验与热键状态探针 Mixin。"""
from __future__ import annotations

import logging
import os
import re
import uuid

from .common import (
    ApiError,
    _clamp,
    _clamp_int,
)
from ..settings_contract import (
    _ai_temperature,
    _reasoning_effort,
    _target_lang_val,
    _translate_engine_val,
    _translate_providers_val,
    _translate_thinking_val,
    _thinking_val,
    ai_view,
    domain_defaults,
    files_view,
    lan_view,
    life_view,
    llm_registry,
    memory_view,
    model_catalog,
)

log = logging.getLogger("vigil.api.settings")


class SettingsDomainsMixin:
    """llm / report / ai / clipboard / todo / devlog / memory / github / files / life / lan 保存。"""

    def _valid_conn_id(self, value) -> str:
        """场景/报告选用的连接 id：空 = 默认连接；找不到回落空串并记录警告。"""
        cid = str(value or "").strip()[:40]
        if not cid:
            return ""
        conns = llm_registry(self.storage).get("connections") or []
        if not any(str((c or {}).get("id") or "") == cid for c in conns):
            log.warning("场景引用的模型连接 %s 已不存在，回落默认连接", cid)
            return ""
        return cid

    def _save_llm_settings(self, l_in):
        """llm 域：多厂商多 key 的连接注册表 + 全局调用参数。"""
        if not isinstance(l_in, dict):
            return
        from .. import reports as reports_mod
        old = self.storage.get_setting("llm", {}) or {}
        old = old if isinstance(old, dict) else {}
        new = dict(old)
        if "temperature" in l_in and l_in["temperature"] is not None:
            new["temperature"] = _clamp(l_in["temperature"], 0.0, 1.5, 0.3)
        if "max_tokens" in l_in and l_in["max_tokens"] is not None:
            new["max_tokens"] = _clamp_int(l_in["max_tokens"], 256, 10 ** 9, 4096)
        if "timeout_sec" in l_in and l_in["timeout_sec"] is not None:
            new["timeout_sec"] = _clamp_int(l_in["timeout_sec"], 5, 10 ** 9, 60)
        for key in ("max_context", "compress_at"):
            if key in l_in and l_in[key] is not None:
                new[key] = _clamp_int(l_in[key], 0, 10 ** 9, 0)
        if "connections" in l_in and isinstance(l_in["connections"], list):
            prev = {str(c.get("id") or ""): c
                    for c in (old.get("connections") or []) if isinstance(c, dict)}
            conns, seen = [], set()
            for item in l_in["connections"][:20]:
                if not isinstance(item, dict):
                    continue
                provider = str(item.get("provider") or "custom").strip() or "custom"
                if provider not in reports_mod.LLM_PROVIDERS:
                    raise ApiError(400, "不支持的模型厂商")
                cid = str(item.get("id") or "").strip()[:40] or "c" + uuid.uuid4().hex[:8]
                if cid in seen:
                    continue
                seen.add(cid)
                old_conn = prev.get(cid) or {}
                name = str(item.get("name") or "").strip()[:60]
                if not name:
                    name = (reports_mod.LLM_PROVIDERS.get(provider) or {}).get("label") or provider
                api_key = str(old_conn.get("api_key") or "")
                if "api_key" in item:
                    if item["api_key"] is None:
                        api_key = ""
                    elif str(item["api_key"]).strip():
                        api_key = str(item["api_key"]).strip()
                conns.append({
                    "id": cid,
                    "name": name,
                    "provider": provider,
                    "base_url": str(item.get("base_url") or "").strip()[:300],
                    "model": str(item.get("model") or "").strip()[:100],
                    "models": model_catalog(item.get("models", old_conn.get("models"))),
                    "fetched_models": [str(x).strip()[:120] for x in (
                        item.get("fetched_models", old_conn.get("fetched_models")) or []
                    ) if str(x).strip()][:300] if isinstance(
                        item.get("fetched_models", old_conn.get("fetched_models")), list
                    ) else [],
                    "fetched_at": int(item.get("fetched_at", old_conn.get("fetched_at")) or 0),
                    "thinking": _thinking_val(item.get("thinking")),
                    "enabled": bool(item.get("enabled", True)),
                    "api_key": api_key,
                })
            new["connections"] = conns
        if "default_id" in l_in:
            did = str(l_in.get("default_id") or "").strip()[:40]
            ids = {str((c or {}).get("id") or "")
                   for c in (new.get("connections") or [])}
            new["default_id"] = did if did in ids else ""
        self.storage.set_setting("llm", new)
        removed = ({str((c or {}).get("id") or "")
                    for c in (old.get("connections") or []) if isinstance(c, dict)}
                   - {c["id"] for c in (new.get("connections") or [])})
        removed.discard("")
        if removed:
            self._prune_removed_conn_refs(removed)

    def _prune_removed_conn_refs(self, removed: set) -> None:
        """连接被删后，清掉 AI 场景 / 报告分期 / 开发日志里指向它的引用。

        这三个域各自独立保存；设置页删连接时只改了本地 state，而 doSave 的
        payload 并不带它们，库里就一直留着悬空 connection_id——设置页回读后
        还是「场景指着已删除的连接」，运行时则悄悄回落默认连接。连接注册表
        是它们的唯一真源，所以删连接时在这里一次性收口。"""
        def _fix(obj: dict) -> bool:
            main_hit = obj.get("connection_id") in removed
            review_hit = obj.get("review_connection_id") in removed
            if main_hit:
                obj["connection_id"] = ""
                obj["model"] = ""
                obj["reasoning_effort"] = ""
            if review_hit:
                obj["review_connection_id"] = ""
                for key in ("review_model", "review_reasoning_effort"):
                    if key in obj:
                        obj[key] = ""
            return main_hit or review_hit

        ai = self.storage.get_setting("ai", {})
        if isinstance(ai, dict):
            hit = False
            for value in ai.values():
                if isinstance(value, dict) and _fix(value):
                    hit = True
            if hit:
                self.storage.set_setting("ai", ai)
        report = self.storage.get_setting("report", {})
        if isinstance(report, dict):
            hit = False
            by_kind = report.get("llm_by_kind")
            if isinstance(by_kind, dict):
                for value in by_kind.values():
                    if isinstance(value, dict) and _fix(value):
                        hit = True
            legacy = report.get("llm")
            if isinstance(legacy, dict) and _fix(legacy):
                hit = True
            if hit:
                self.storage.set_setting("report", report)
        devlog = self.storage.get_setting("devlog", {})
        if isinstance(devlog, dict) and isinstance(devlog.get("llm"), dict) and _fix(devlog["llm"]):
            self.storage.set_setting("devlog", devlog)

    def _save_report_settings(self, r_in):
        from .. import reports as reports_mod
        if not isinstance(r_in, dict):
            return
        old = reports_mod.report_settings(self.storage)
        new = dict(old)
        for k in ("hotkey_enabled", "email_enabled", "weekly_enabled",
                  "monthly_enabled", "quarterly_enabled", "annual_enabled"):
            if k in r_in:
                new[k] = bool(r_in[k])
        if "hotkey" in r_in:
            from ..hotkey import valid_combo
            combo = str(r_in["hotkey"] or "").strip().lower()
            if not combo:
                combo = "ctrl+alt+d"
            if not valid_combo(combo):
                raise ApiError(400, "热键格式无效（组合键 / F1-F24 单键 / 双击修饰键如 double-ctrl）")
            new["hotkey"] = combo
        for k in ("daily_time", "weekly_time", "monthly_time",
                  "quarterly_time", "annual_time"):
            if k in r_in:
                v = str(r_in[k] or "").strip()
                if not re.fullmatch(r"\d{1,2}:\d{2}", v):
                    raise ApiError(400, f"{k} 格式应为 HH:MM")
                new[k] = v
        if "weekly_day" in r_in:
            new["weekly_day"] = _clamp_int(r_in["weekly_day"], 0, 6, 5)
        for k in ("weekly_template", "monthly_template",
                  "quarterly_template", "annual_template"):
            if k in r_in:
                new[k] = "" if r_in[k] is None else str(r_in[k])[:8000]
        if "llm" in r_in and isinstance(r_in["llm"], dict):
            llm = dict(old.get("llm") or {})
            llm_in = r_in["llm"]
            for k in ("enabled", "base_url", "model"):
                if k in llm_in:
                    llm[k] = llm_in[k]
            for k in ("persona_role", "persona_audience", "persona_style",
                      "system_extra", "examples"):
                if k in llm_in:
                    if llm_in[k] is None:
                        llm.pop(k, None)
                    else:
                        llm[k] = str(llm_in[k]).strip()[:8000]
            if "temperature" in llm_in and llm_in["temperature"] is not None:
                llm["temperature"] = _clamp(llm_in["temperature"], 0.0, 1.5, 0.3)
            if "max_tokens" in llm_in and llm_in["max_tokens"] is not None:
                llm["max_tokens"] = _clamp_int(llm_in["max_tokens"], 256, 10 ** 9, 4096)
            if "timeout_sec" in llm_in and llm_in["timeout_sec"] is not None:
                llm["timeout_sec"] = _clamp_int(llm_in["timeout_sec"], 5, 10 ** 9, 60)
            if "segmented" in llm_in:
                llm["segmented"] = bool(llm_in["segmented"])
            if "provider" in llm_in:
                new_provider = str(llm_in["provider"] or "custom").strip()
                if new_provider not in reports_mod.LLM_PROVIDERS:
                    raise ApiError(400, "不支持的模型厂商")
                llm["provider"] = new_provider
            if "api_key" in llm_in:
                if llm_in["api_key"] is None:
                    llm.pop("api_key", None)
                elif str(llm_in["api_key"]):
                    llm["api_key"] = str(llm_in["api_key"])
            if "connection_id" in llm_in:
                llm["connection_id"] = self._valid_conn_id(llm_in.get("connection_id"))
            new["llm"] = llm
        if "llm_by_kind" in r_in and isinstance(r_in["llm_by_kind"], dict):
            from ..report_llm import REPORT_LLM_KINDS, normalize_llm_overlay
            old_by = new.get("llm_by_kind")
            old_by = dict(old_by) if isinstance(old_by, dict) else {}
            for kind in REPORT_LLM_KINDS:
                if kind not in r_in["llm_by_kind"]:
                    continue
                patch = normalize_llm_overlay(r_in["llm_by_kind"][kind])
                if "connection_id" in patch:
                    patch["connection_id"] = self._valid_conn_id(patch.get("connection_id"))
                current = old_by.get(kind)
                old_by[kind] = {**(current if isinstance(current, dict) else {}),
                                **patch}
            new["llm_by_kind"] = old_by
        self.storage.set_setting("report", new)

    def _save_ai_settings(self, a_in):
        """各 AI 场景的设置：连接 / 模型 / 思考 / 人设追加 / 温度 / 输出上限。"""
        if not isinstance(a_in, dict):
            return
        old = ai_view(self.storage.get_setting("ai", {}), mask_secrets=False)
        new = {"ssh": dict(old["ssh"]), "notes": dict(old["notes"]),
               "github": dict(old["github"]), "files": dict(old["files"]),
               "git": dict(old["git"]), "inbox": dict(old["inbox"]),
               "translate": dict(old["translate"]), "auto": dict(old["auto"])}
        for scene in ("ssh", "notes", "github", "files", "git", "inbox", "translate", "auto"):
            s_in = a_in.get(scene)
            if not isinstance(s_in, dict):
                continue
            cur = new[scene]
            if "connection_id" in s_in:
                cur["connection_id"] = self._valid_conn_id(s_in.get("connection_id"))
            if "model" in s_in:
                cur["model"] = str(s_in.get("model") or "").strip()[:100]
            if "reasoning_effort" in s_in:
                cur["reasoning_effort"] = _reasoning_effort(s_in.get("reasoning_effort"))
            if "thinking" in s_in:
                cur["thinking"] = _thinking_val(s_in.get("thinking"))
            if "system_extra" in s_in:
                cur["system_extra"] = str(s_in.get("system_extra") or "").strip()[:4000]
            if "temperature" in s_in and s_in["temperature"] is not None:
                cur["temperature"] = _ai_temperature(s_in["temperature"])
            if "max_tokens" in s_in and s_in["max_tokens"] is not None:
                cur["max_tokens"] = _clamp_int(s_in["max_tokens"], 256, 10 ** 9, 4000)
            if scene == "ssh":
                if "screen_kb" in s_in and s_in["screen_kb"] is not None:
                    cur["screen_kb"] = _clamp_int(s_in["screen_kb"], 4, 256, 32)
                if "agent_turns" in s_in and s_in["agent_turns"] is not None:
                    cur["agent_turns"] = _clamp_int(s_in["agent_turns"], 0, 50, 0)
            if scene == "notes":
                if "copilot_rounds" in s_in and s_in["copilot_rounds"] is not None:
                    cur["copilot_rounds"] = _clamp_int(s_in["copilot_rounds"], 0, 50, 0)
                if "copilot_tool_calls" in s_in and s_in["copilot_tool_calls"] is not None:
                    cur["copilot_tool_calls"] = _clamp_int(s_in["copilot_tool_calls"], 0, 120, 0)
            if scene == "translate":
                if "target_lang" in s_in:
                    cur["target_lang"] = _target_lang_val(s_in.get("target_lang"))
                if "thinking" in s_in:
                    cur["thinking"] = _translate_thinking_val(s_in.get("thinking"))
                if "ocr_format" in s_in:
                    cur["ocr_format"] = bool(s_in["ocr_format"])
                if "engine" in s_in:
                    cur["engine"] = _translate_engine_val(s_in.get("engine"))
                if isinstance(s_in.get("providers"), dict):
                    from ..settings_contract import _TRANSLATE_SECRET_FIELDS
                    merged = _translate_providers_val(cur.get("providers"))
                    for pname, pval in s_in["providers"].items():
                        if pname in merged and isinstance(pval, dict):
                            sec_keys = _TRANSLATE_SECRET_FIELDS.get(pname, ())
                            for k in list(merged[pname].keys()):
                                if k not in pval:
                                    continue
                                raw_v = pval.get(k)
                                if k in sec_keys:
                                    # 敏感字段：None 显式清除，空串保留原密文，非空则更新
                                    if raw_v is None:
                                        merged[pname][k] = ""
                                    elif str(raw_v).strip():
                                        merged[pname][k] = str(raw_v).strip()
                                else:
                                    merged[pname][k] = str(raw_v or "").strip()
                    cur["providers"] = merged
            if scene == "auto":
                if "timeout_sec" in s_in and s_in["timeout_sec"] is not None:
                    cur["timeout_sec"] = _clamp_int(s_in["timeout_sec"], 0, 600, 0)
                for key, hi in (("tool_calls", 120), ("tool_turns", 50),
                                ("flow_turns", 30), ("max_repairs", 10),
                                ("max_nodes", 200), ("max_edges", 400)):
                    if key in s_in and s_in[key] is not None:
                        cur[key] = _clamp_int(s_in[key], 0, hi, 0)
        self.storage.set_setting("ai", new)

    def _save_clipboard_settings(self, c_in):
        if not isinstance(c_in, dict):
            return
        old = self.storage.get_setting("clipboard", {}) or {}
        new = dict(old)
        for k in ("enabled", "hotkey_enabled"):
            if k in c_in:
                new[k] = bool(c_in[k])
        if "hotkey" in c_in:
            from ..hotkey import valid_combo
            combo = str(c_in["hotkey"] or "").strip().lower() or "ctrl+alt+v"
            if not valid_combo(combo):
                raise ApiError(400, "热键格式无效（组合键 / F1-F24 单键 / 双击修饰键如 double-ctrl）")
            new["hotkey"] = combo
        if "keep_days" in c_in:
            new["keep_days"] = _clamp_int(c_in["keep_days"], 1, 90, 7)
        self.storage.set_setting("clipboard", new)

    def _save_todo_settings(self, t_in):
        if not isinstance(t_in, dict):
            return
        old = self.storage.get_setting("todo", {}) or {}
        new = dict(old)
        if "hotkey_enabled" in t_in:
            new["hotkey_enabled"] = bool(t_in["hotkey_enabled"])
        if "hotkey" in t_in:
            from ..hotkey import valid_combo
            combo = str(t_in["hotkey"] or "").strip().lower() or "ctrl+alt+t"
            if not valid_combo(combo):
                raise ApiError(400, "热键格式无效（组合键 / F1-F24 单键 / 双击修饰键如 double-ctrl）")
            new["hotkey"] = combo
        self.storage.set_setting("todo", new)

    def hotkeys_status(self, match, query, body):
        """热键实际注册状态（浏览器模式没有全局热键，返回空列表）。"""
        seen, out = set(), []
        listeners = list(self.hotkey_listeners or []) + [
            x for x in (self.hotkey_listener, self.clipboard_hotkey_listener,
                        self.todo_hotkey_listener) if x]
        for l in listeners:
            if not l or id(l) in seen:
                continue
            seen.add(id(l))
            state = getattr(l, "state", None)
            if not callable(state):
                continue
            try:
                out.append(state())
            except Exception as e:
                log.debug("热键监听器健康探针抛错（跳过该项）：%s", e)
        return 200, {"hotkeys": out}

    def _save_devlog_settings(self, d_in):
        from .. import devlog as devlog_mod
        patch = devlog_mod.normalize_settings(d_in)
        if not patch:
            return
        current = devlog_mod.settings(self.storage)
        if isinstance(d_in.get("llm"), dict):
            llm_patch = patch.get("llm") or {}
            if "connection_id" in llm_patch:
                llm_patch["connection_id"] = self._valid_conn_id(llm_patch.get("connection_id"))
            patch["llm"] = {**(current.get("llm") or {}), **llm_patch}
        self.storage.set_setting("devlog", {**current, **patch})

    def _save_memory_settings(self, m_in):
        if not isinstance(m_in, dict):
            return
        old = memory_view(self.storage.get_setting("memory", {}))
        new = dict(old)
        if "capture_scope" in m_in:
            if m_in["capture_scope"] not in ("desktop", "window"):
                raise ApiError(400, "无效的屏幕采集范围")
            new["capture_scope"] = m_in["capture_scope"]
        for k in ("screen_enabled", "activity_enabled", "paused", "idle_skip",
                  "ocr_enabled", "ocr_game_skip"):
            if k in m_in:
                new[k] = bool(m_in[k])
        for k in ("interval_sec", "idle_timeout_sec", "jpeg_quality", "max_width",
                  "dedupe_threshold", "image_keep_days", "text_keep_days",
                  "activity_interval_sec", "activity_keep_days"):
            if k in m_in:
                try:
                    new[k] = int(m_in[k])
                except (TypeError, ValueError):
                    pass
        if "excluded_apps" in m_in and isinstance(m_in["excluded_apps"], list):
            new["excluded_apps"] = [str(x).strip()[:60] for x in m_in["excluded_apps"][:50]
                                    if str(x).strip()]
        self.storage.set_setting("memory", memory_view(new))

    def _save_github_settings(self, g_in):
        if not isinstance(g_in, dict):
            return
        old = self.storage.get_setting("github", {}) or {}
        new = dict(old) if isinstance(old, dict) else {}
        changed = False
        if "token" in g_in:
            v = g_in.get("token")
            if v is None:
                new["token"] = ""
            elif str(v).strip():
                new["token"] = str(v).strip()[:200]
            changed = True
        if "auto_fetch" in g_in:
            new["auto_fetch"] = bool(g_in.get("auto_fetch"))
            changed = True
        if "fetch_time" in g_in:
            m = re.match(r"^(\d{1,2}):(\d{2})(?::\d{2})?$",
                         str(g_in.get("fetch_time") or "").strip())
            if not m:
                raise ApiError(400, "落榜时间格式应为 HH:MM")
            new["fetch_time"] = (f"{min(23, int(m.group(1))):02d}"
                                 f":{min(59, int(m.group(2))):02d}")
            changed = True
        if changed:
            self.storage.set_setting("github", new)

    def _save_files_settings(self, f_in):
        if not isinstance(f_in, dict):
            return
        new = files_view({**files_view(self.storage.get_setting("files", {})), **f_in})
        if "hotkey" in f_in:
            combo = str(new.get("hotkey") or "").strip().lower()
            if combo:
                from ..hotkey import valid_combo
                if not valid_combo(combo):
                    raise ApiError(400, f"无效热键：{combo}")
                taken = set()
                for dom, key in (
                    ("app", "hotkey"), ("app", "palette_hotkey"),
                    ("app", "snip_hotkey"), ("report", "hotkey"),
                    ("clipboard", "hotkey"), ("todo", "hotkey"),
                    ("record", "record_hotkey"), ("ssh", "quick_hotkey"),
                    ("ip", "hotkey"),
                ):
                    cfg = {**domain_defaults(dom), **(self.storage.get_setting(dom, {}) or {})}
                    taken.add(str(cfg.get(key) or "").strip().lower())
                taken.discard("")
                if combo in taken:
                    raise ApiError(400, "文件搜索热键与已有功能热键冲突")
        self.storage.set_setting("files", new)

    def _save_life_settings(self, l_in):
        if not isinstance(l_in, dict):
            return
        new = life_view({**life_view(self.storage.get_setting("life", {})), **l_in})
        self.storage.set_setting("life", new)

    def _save_lan_settings(self, l_in):
        if not isinstance(l_in, dict):
            return
        stored = lan_view(self.storage.get_setting("lan", {}))
        new = {**stored}
        if "auto_start" in l_in:
            new["auto_start"] = bool(l_in.get("auto_start"))
        if "device_name" in l_in:
            new["device_name"] = str(l_in.get("device_name") or "").strip()[:60]
        if "inbox" in l_in:
            new["inbox"] = str(l_in.get("inbox") or "").strip()[:512]
        if "port" in l_in:
            new["port"] = lan_view({"port": l_in.get("port")})["port"]
        new["device_id"] = stored.get("device_id") or ""
        new["pair_code"] = stored.get("pair_code") or ""
        self.storage.set_setting("lan", new)
        svc = getattr(self, "_lan_transfer", None)
        if svc is not None:
            if new["device_name"]:
                svc.device_name = new["device_name"]
            if new["inbox"]:
                svc.inbox_root = os.path.abspath(new["inbox"])
            if svc.running and int(new.get("port") or 0) != int(svc.port):
                try:
                    svc.stop()
                    svc.start()
                except Exception as e:
                    log.warning("局域网传输：换端口后重启服务失败：%s", e)
