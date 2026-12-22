"""网络抓包工具 REST API（基于 mitmproxy）：
代理启停 / 系统代理 / 证书管理 / 流量增量拉取 / 详情 / 重放与编排 / 规则 / 断点 / HAR / 会话归档 / AI 诊断。
"""
from __future__ import annotations

import json
import logging
import os

from .common import ApiError
from ..settings_contract import proxy_view

log = logging.getLogger("vigil.api.proxy")


class ProxyApiMixin:

    def _proxy_svc(self):
        svc = getattr(self, "_proxy_service", None)
        if svc is None:
            from ..tools.proxy_engine import ProxyService
            data_dir = os.path.dirname(os.path.abspath(self.storage.path))
            svc = ProxyService(data_dir=data_dir, storage=self.storage, self_port=self.self_port)
            self._proxy_service = svc
        return svc

    def _proxy_ai_meta(self) -> dict:
        """返回当前 AI 连接/模型元数据（不含明文 API Key），供抓包页 AI 诊断面板联动。"""
        from ..settings_contract import llm_registry, pick_connection
        try:
            reg = llm_registry(self.storage)
        except Exception:
            log.warning("读取 LLM 注册表失败", exc_info=True)
            return {"configured": False, "connections": [], "default_id": "",
                    "connection_name": "", "model": "", "thinking": "auto"}
        conns_out = []
        configured = False
        for c in reg.get("connections") or []:
            if not isinstance(c, dict) or not c.get("id"):
                continue
            has_key = bool(str(c.get("api_key") or "").strip())
            if has_key:
                configured = True
            conns_out.append({
                "id": str(c.get("id")),
                "name": str(c.get("name") or c.get("provider") or c.get("model") or "默认连接"),
                "provider": str(c.get("provider") or "custom"),
                "model": str(c.get("model") or ""),
                "thinking": str(c.get("thinking") or "auto"),
                "has_key": has_key,
            })
        active = pick_connection(reg, "")
        return {
            "configured": configured,
            "default_id": str(active.get("id") or reg.get("default_id") or ""),
            "connection_name": str(active.get("name") or active.get("provider") or active.get("model") or ""),
            "model": str(active.get("model") or ""),
            "thinking": str(active.get("thinking") or "auto"),
            "temperature": reg.get("temperature"),
            "max_tokens": reg.get("max_tokens"),
            "timeout_sec": reg.get("timeout_sec"),
            "connections": conns_out,
        }

    # ---------- 状态与启停 ----------

    def proxy_status(self, match, query, body):
        svc = self._proxy_svc()
        st = svc.status()
        st["saved_config"] = proxy_view(self.storage.get_setting("proxy", {}))
        st["ai"] = self._proxy_ai_meta()
        return 200, {"ok": True, **st}

    def proxy_start(self, match, query, body):
        svc = self._proxy_svc()
        body = body or {}
        saved = proxy_view(self.storage.get_setting("proxy", {}))
        merged = {**saved}
        for k in ("listen_host", "port", "https_decrypt", "decrypt_mode", "auto_sysproxy",
                  "capture_lan", "upstream_mode", "upstream_url", "ssl_insecure", "max_flows",
                  "ignore_hosts", "allow_hosts"):
            if k in body and body[k] is not None:
                merged[k] = body[k]
        # 兼容旧前端仅传 https_decrypt 但未传 decrypt_mode 的调用
        if "decrypt_mode" not in body and "https_decrypt" in body:
            merged["decrypt_mode"] = "all" if body["https_decrypt"] else "off"
        cleaned = proxy_view(merged)
        self.storage.set_setting("proxy", cleaned)
        try:
            st = svc.start(cleaned)
        except (ValueError, RuntimeError) as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, {"ok": True, **st}

    def proxy_stop(self, match, query, body):
        svc = self._proxy_svc()
        st = svc.stop()
        return 200, {"ok": True, **st}

    def proxy_sysproxy(self, match, query, body):
        svc = self._proxy_svc()
        enabled = bool((body or {}).get("enabled"))
        try:
            st = svc.set_sysproxy(enabled)
        except RuntimeError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, {"ok": True, **st}

    def proxy_config(self, match, query, body):
        svc = self._proxy_svc()
        body = body or {}
        # 持久化设置项
        cur_saved = proxy_view(self.storage.get_setting("proxy", {}))
        persist_keys = ("listen_host", "port", "https_decrypt", "decrypt_mode", "auto_sysproxy",
                        "capture_lan", "upstream_mode", "upstream_url", "ssl_insecure", "max_flows",
                        "ignore_hosts", "allow_hosts")
        if any(k in body for k in persist_keys):
            merged = {**cur_saved}
            for k in persist_keys:
                if k in body and body[k] is not None:
                    merged[k] = body[k]
            if "decrypt_mode" not in body and "https_decrypt" in body:
                merged["decrypt_mode"] = "all" if body["https_decrypt"] else "off"
            cleaned = proxy_view(merged)
            self.storage.set_setting("proxy", cleaned)
        else:
            cleaned = cur_saved
        # 热更新运行时选项（解密模式、白名单/透传域名、弱网、断点开关、max_flows 等）
        runtime_patch = dict(body)
        if any(k in body for k in ("decrypt_mode", "https_decrypt", "ignore_hosts", "allow_hosts")):
            runtime_patch["decrypt_mode"] = cleaned["decrypt_mode"]
            runtime_patch["https_decrypt"] = cleaned["https_decrypt"]
            runtime_patch["ignore_hosts"] = cleaned["ignore_hosts"]
            runtime_patch["allow_hosts"] = cleaned["allow_hosts"]
        runtime_cfg = svc.update_runtime_options(runtime_patch)
        return 200, {"ok": True, "config": runtime_cfg, "saved_config": cleaned,
                     "bp_enabled": svc._bp_enabled}

    # ---------- 引擎一键安装 ----------

    def proxy_install(self, match, query, body):
        svc = self._proxy_svc()
        try:
            st = svc.start_install_mitmproxy()
        except RuntimeError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, {"ok": True, **st}

    def proxy_install_status(self, match, query, body):
        svc = self._proxy_svc()
        return 200, {"ok": True, **svc.install_status()}

    # ---------- CA 证书管理 ----------

    def proxy_cert_info(self, match, query, body):
        from ..tools import proxy_sys
        svc = self._proxy_svc()
        info = proxy_sys.ensure_ca_cert(svc.data_dir)
        lan_ips = proxy_sys.lan_ipv4_list()
        port = int(svc._config.get("port") or 8888)
        cert_url = "http://daymark.cert/"
        qr_data = ""
        try:
            from ..tools import qr_tools
            if qr_tools.segno_available():
                res = qr_tools.generate(cert_url, scale=6, border=2, ecc="m", fmt="png")
                qr_data = f"data:image/png;base64,{res['data']}"
        except Exception:
            qr_data = ""
        return 200, {
            "ok": True,
            "cert": info,
            "lan_ips": lan_ips,
            "port": port,
            "cert_url": cert_url,
            "mitm_url": "http://mitm.it",
            "qr_data": qr_data,
        }

    def proxy_cert_install(self, match, query, body):
        from ..tools import proxy_sys
        svc = self._proxy_svc()
        res = proxy_sys.install_cert_windows(svc.data_dir)
        if not res.get("ok"):
            raise ApiError(400, res.get("error") or "安装证书失败")
        return 200, res

    def proxy_cert_uninstall(self, match, query, body):
        from ..tools import proxy_sys
        svc = self._proxy_svc()
        res = proxy_sys.uninstall_cert_windows(svc.data_dir)
        if not res.get("ok"):
            raise ApiError(400, res.get("error") or "卸载证书失败")
        return 200, res

    # ---------- Flow 列表 / 详情 / 清理 / 重放 / 代码生成 ----------

    def proxy_flows_list(self, match, query, body):
        svc = self._proxy_svc()
        raw_rev = (query.get("since_rev") or ["0"])[0]
        try:
            since_rev = max(0, int(raw_rev))
        except ValueError:
            since_rev = 0
        return 200, {"ok": True, **svc.list_flows(since_rev=since_rev)}

    def proxy_flow_detail(self, match, query, body):
        svc = self._proxy_svc()
        fid = match.group(1)
        flow = svc.get_flow(fid)
        if flow is None:
            raise ApiError(404, "该请求记录不存在或已被清理")
        return 200, {"ok": True, "flow": flow}

    def proxy_flow_delete(self, match, query, body):
        svc = self._proxy_svc()
        fid = match.group(1)
        svc.delete_flow(fid)
        return 200, {"ok": True}

    def proxy_flows_clear(self, match, query, body):
        svc = self._proxy_svc()
        return 200, {"ok": True, **svc.clear_flows()}

    def proxy_flow_replay(self, match, query, body):
        svc = self._proxy_svc()
        fid = match.group(1)
        flow = svc.get_flow(fid)
        if flow is None:
            raise ApiError(404, "原请求记录不存在")
        req = flow.get("request") or {}
        via_proxy = bool((body or {}).get("via_proxy", True))
        try:
            res = svc.send_request(
                method=flow.get("method") or "GET",
                url=flow.get("url") or "",
                headers=req.get("headers") or [],
                body=req.get("body_text") or "",
                via_proxy=via_proxy,
                tag="replay",
            )
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, {"ok": True, "result": res}

    def proxy_flow_code(self, match, query, body):
        from ..tools import proxy_har
        svc = self._proxy_svc()
        fid = match.group(1)
        flow = svc.get_flow(fid)
        if flow is None:
            raise ApiError(404, "请求记录不存在")
        target = str((body or {}).get("target") or "curl").strip().lower()
        code = proxy_har.generate_code(flow, target=target)
        return 200, {"ok": True, "target": target, "code": code}

    def proxy_compose(self, match, query, body):
        svc = self._proxy_svc()
        body = body or {}
        try:
            res = svc.send_request(
                method=body.get("method") or "GET",
                url=body.get("url") or "",
                headers=body.get("headers") or [],
                body=str(body.get("body") or ""),
                timeout=float(body.get("timeout") or 30),
                via_proxy=bool(body.get("via_proxy", True)),
                tag="compose",
            )
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, {"ok": True, "result": res}

    # ---------- 规则引擎管理 ----------

    def proxy_rules_list(self, match, query, body):
        svc = self._proxy_svc()
        return 200, {"ok": True, "rules": self.storage.list_proxy_rules(), "bp_enabled": svc._bp_enabled}

    def proxy_rules_create(self, match, query, body):
        from ..tools import proxy_rules
        svc = self._proxy_svc()
        norm = proxy_rules.normalize_rule(body or {})
        if not norm["pattern"]:
            raise ApiError(400, "请填写 URL 匹配模式")
        saved = self.storage.add_proxy_rule(norm)
        svc.reload_rules()
        return 200, {"ok": True, "rule": saved, "rules": self.storage.list_proxy_rules()}

    def proxy_rules_update(self, match, query, body):
        from ..tools import proxy_rules
        svc = self._proxy_svc()
        rid = int(match.group(1))
        norm = proxy_rules.normalize_rule(body or {})
        if not norm["pattern"]:
            raise ApiError(400, "请填写 URL 匹配模式")
        saved = self.storage.update_proxy_rule(rid, norm)
        if saved is None:
            raise ApiError(404, "规则不存在")
        svc.reload_rules()
        return 200, {"ok": True, "rule": saved, "rules": self.storage.list_proxy_rules()}

    def proxy_rules_toggle(self, match, query, body):
        svc = self._proxy_svc()
        rid = int(match.group(1))
        enabled = bool((body or {}).get("enabled"))
        saved = self.storage.toggle_proxy_rule(rid, enabled)
        if saved is None:
            raise ApiError(404, "规则不存在")
        svc.reload_rules()
        return 200, {"ok": True, "rule": saved, "rules": self.storage.list_proxy_rules()}

    def proxy_rules_delete(self, match, query, body):
        svc = self._proxy_svc()
        rid = int(match.group(1))
        if not self.storage.delete_proxy_rule(rid):
            raise ApiError(404, "规则不存在")
        svc.reload_rules()
        return 200, {"ok": True, "rules": self.storage.list_proxy_rules()}

    # ---------- 断点放行 ----------

    def proxy_breakpoints_list(self, match, query, body):
        svc = self._proxy_svc()
        return 200, {"ok": True, "items": svc.list_breakpoints(), "bp_enabled": svc._bp_enabled}

    def proxy_breakpoint_resolve(self, match, query, body):
        svc = self._proxy_svc()
        bp_id = match.group(1)
        body = body or {}
        action = str(body.get("action") or "resume").lower()
        if action not in ("resume", "passthrough", "abort"):
            raise ApiError(400, "无效的断点动作")
        ok = svc.resolve_breakpoint(bp_id, action=action, patch=body.get("patch") or {})
        if not ok:
            raise ApiError(404, "断点已过期或已处理")
        return 200, {"ok": True, "items": svc.list_breakpoints()}

    # ---------- HAR 导出与导入 ----------

    def proxy_har_export(self, match, query, body):
        from ..tools import proxy_har
        svc = self._proxy_svc()
        ids = (body or {}).get("ids")
        if ids is not None and not isinstance(ids, list):
            ids = None
        flows = svc.export_flows_list(ids)
        har = proxy_har.flows_to_har(flows)
        return 200, {"ok": True, "count": len(flows), "har": har}

    def proxy_har_import(self, match, query, body):
        from ..tools import proxy_har
        svc = self._proxy_svc()
        body = body or {}
        har_raw = body.get("har")
        if isinstance(har_raw, str):
            try:
                har_obj = json.loads(har_raw)
            except ValueError as exc:
                raise ApiError(400, f"HAR JSON 解析失败：{exc}") from exc
        elif isinstance(har_raw, dict):
            har_obj = har_raw
        else:
            raise ApiError(400, "请提供有效的 HAR 文件内容")
        try:
            flows = proxy_har.har_to_flows(har_obj)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        res = svc.import_flows(flows, replace=bool(body.get("replace", False)))
        return 200, {"ok": True, **res}

    # ---------- 会话归档 ----------

    def proxy_sessions_list(self, match, query, body):
        return 200, {"ok": True, "sessions": self.storage.list_proxy_sessions()}

    def proxy_sessions_save(self, match, query, body):
        from ..tools import proxy_har
        svc = self._proxy_svc()
        body = body or {}
        name = str(body.get("name") or "").strip()
        if not name:
            raise ApiError(400, "请填写会话名称")
        ids = body.get("ids")
        flows = svc.export_flows_list(ids if isinstance(ids, list) and ids else None)
        if not flows:
            raise ApiError(400, "当前没有可保存的抓包记录")
        har_text = json.dumps(proxy_har.flows_to_har(flows), ensure_ascii=False)
        saved = self.storage.save_proxy_session(name, str(body.get("note") or ""), len(flows), har_text)
        return 200, {"ok": True, "session": saved, "sessions": self.storage.list_proxy_sessions()}

    def proxy_sessions_load(self, match, query, body):
        from ..tools import proxy_har
        svc = self._proxy_svc()
        sid = int(match.group(1))
        row = self.storage.get_proxy_session(sid)
        if row is None:
            raise ApiError(404, "会话归档不存在")
        try:
            har_obj = json.loads(row["har_json"] or "{}")
            flows = proxy_har.har_to_flows(har_obj)
        except Exception as exc:
            raise ApiError(500, f"会话数据损坏：{exc}") from exc
        replace = bool((body or {}).get("replace", True))
        res = svc.import_flows(flows, replace=replace)
        return 200, {"ok": True, "session_name": row["name"], **res}

    def proxy_sessions_delete(self, match, query, body):
        sid = int(match.group(1))
        if not self.storage.delete_proxy_session(sid):
            raise ApiError(404, "会话归档不存在")
        return 200, {"ok": True, "sessions": self.storage.list_proxy_sessions()}

    # ---------- AI 请求诊断（流式 + 跟随当前模型/代理配置） ----------

    _AI_MODE_PROMPTS = {
        "diagnose": "请用简洁结构化 Markdown 给出：\n1. **接口作用与核心数据结构**\n2. **异常 / 慢响应 / 缓存 / 安全隐患**（若有，指出根因与排查建议）\n3. **可直接参考的调用要点**",
        "error": "重点聚焦报错与异常根因，用简洁 Markdown 给出：\n1. **直接结论**（最可能的原因）\n2. **证据分析**（结合状态码、错误信息、请求/响应头及当前代理模式）\n3. **逐步修复/排查方案**（按优先级排序）",
        "security": "请从 Web 与接口安全角度审查此流量，用简洁 Markdown 给出：\n1. **敏感信息暴露风险**（注意部分认证头已脱敏）\n2. **CORS / Cookie 属性 / CSP / 缓存控制 / 鉴权缺陷**\n3. **具体加固建议**",
        "doc": "请据此流量生成一份清晰可直接复制使用的 **Markdown 接口文档**，包含：接口地址与方法、请求参数/Headers 说明、请求体字段表、响应结构示例与字段说明。",
        "perf": "请从性能与耗时角度分析此请求，用简洁 Markdown 给出：\n1. **耗时瓶颈判断**（结合各阶段耗时、体积与压缩编码）\n2. **缓存与传输优化空间**（Cache-Control / ETag / HTTP 版本 / gzip/br）\n3. **可落地的优化建议**",
    }

    def _resolve_proxy_llm_cfg(self, body: dict) -> tuple[dict, dict]:
        """按「设置 → AI 设置」当前默认连接与全局参数构建 LLM 配置，支持临时覆盖连接/思考开关。"""
        from ..settings_contract import _thinking_flag, _thinking_val, llm_registry, pick_connection
        reg = llm_registry(self.storage)
        conn_id = str(body.get("connection_id") or "").strip()
        conn = pick_connection(reg, conn_id)
        model = str(body.get("model") or "").strip() or str(conn.get("model") or "").strip()
        think_raw = str(body.get("thinking") or "").strip().lower()
        if think_raw in ("on", "off"):
            think_val = think_raw
        else:
            think_val = _thinking_val(conn.get("thinking"))
        cfg = {
            "enabled": True,
            "provider": str(conn.get("provider") or "custom"),
            "base_url": str(conn.get("base_url") or ""),
            "api_key": str(conn.get("api_key") or ""),
            "model": model,
            "thinking": _thinking_flag(think_val),
            "temperature": reg.get("temperature", 0.3),
            "max_tokens": reg.get("max_tokens", 4096),
            "timeout_sec": reg.get("timeout_sec", 60),
        }
        meta = {
            "connection_id": str(conn.get("id") or ""),
            "connection_name": str(conn.get("name") or conn.get("provider") or model or "默认连接"),
            "model": model,
            "thinking": think_val,
        }
        return cfg, meta

    def proxy_ai_diagnose(self, match, query, body):
        import threading
        import time
        import uuid
        from .. import reports as reports_mod

        svc = self._proxy_svc()
        body = body or {}
        fid = str(body.get("flow_id") or "").strip()
        question = str(body.get("question") or "").strip()
        mode = str(body.get("mode") or "diagnose").strip().lower()
        if mode not in self._AI_MODE_PROMPTS:
            mode = "diagnose"
        use_stream = bool(body.get("stream", False))

        flow = svc.get_flow(fid)
        if flow is None:
            raise ApiError(404, "请求记录不存在")

        cfg, llm_meta = self._resolve_proxy_llm_cfg(body)
        if not cfg.get("api_key"):
            raise ApiError(400, "尚未配置 AI 模型密钥，请先在「设置 → AI 设置」中添加连接并填写 API Key")

        req = flow.get("request") or {}
        res = flow.get("response") or {}
        timings = flow.get("timings") or {}
        px_cfg = svc._config or {}

        def _mask_headers(hs):
            out = []
            for k, v in (hs or [])[:45]:
                kl = str(k).lower()
                if kl in ("authorization", "cookie", "set-cookie", "x-api-key", "proxy-authorization"):
                    out.append(f"{k}: <已脱敏 {len(str(v))} 字符>")
                else:
                    out.append(f"{k}: {str(v)[:240]}")
            return "\n".join(out) or "(无)"

        tags = flow.get("tags") or []
        decrypt_mode = px_cfg.get("decrypt_mode") or ("all" if px_cfg.get("https_decrypt", True) else "off")
        upstream_desc = svc._effective_upstream or f"{px_cfg.get('upstream_mode') or 'direct'}（直连）"

        prompt = (
            f"请作为资深网络与后端调试工程师，分析下面这条抓包 HTTP/HTTPS 流量：\n\n"
            f"- 请求：`{flow.get('method')} {flow.get('url')}` ({flow.get('http_version')})\n"
            f"- 响应状态：`{flow.get('status_code') or '-'} {flow.get('reason') or ''}` · 状态 `{flow.get('state')}` · 耗时 `{flow.get('duration_ms')}ms`\n"
            f"- 耗时分解：TCP `{timings.get('connect', 0)}ms` / TLS `{timings.get('tls', 0)}ms` / 发送 `{timings.get('send', 0)}ms` / TTFB `{timings.get('wait', 0)}ms` / 下载 `{timings.get('receive', 0)}ms`\n"
            f"- 来源进程：`{(flow.get('process') or {}).get('name') or '未知'}`\n"
            f"- 代理环境：解密策略 `{decrypt_mode}` · 上游 `{upstream_desc}` · 标签 `{', '.join(tags) if tags else '无'}`\n"
            f"- 错误信息：`{flow.get('error') or '无'}`\n\n"
            f"### 请求头\n```\n{_mask_headers(req.get('headers'))}\n```\n\n"
            f"### 请求体（前 2500 字）\n```\n{(req.get('body_text') or '')[:2500] or '(空)'}\n```\n\n"
            f"### 响应头\n```\n{_mask_headers(res.get('headers'))}\n```\n\n"
            f"### 响应体（前 3500 字）\n```\n{(res.get('body_text') or '')[:3500] or '(空)'}\n```\n\n"
        )
        if question:
            prompt += f"### 用户补充问题\n{question}\n\n请优先回答用户问题，必要时补充关键排查点（使用简洁中文 Markdown）。"
        else:
            prompt += self._AI_MODE_PROMPTS[mode]

        messages = [
            {"role": "system", "content": "你是日迹 Daymark 内置的网络抓包调试助手，回答务实、精炼、结构清晰，默认使用简体中文 Markdown。"},
            {"role": "user", "content": prompt},
        ]

        # 非流式兼容入口
        if not use_stream:
            answer, err = reports_mod.llm_call(messages, cfg, max_tokens=cfg.get("max_tokens"))
            if err or not answer:
                raise ApiError(502, f"AI 分析失败：{err or '无返回内容'}")
            return 200, {"ok": True, "analysis": answer, **llm_meta}

        # 流式异步任务：复用 /api/ai/chat/result 轮询与 /api/ai/chat/stop 停止接口
        job_id = uuid.uuid4().hex
        job = {
            "text": "",
            "reasoning": "",
            "done": False,
            "error": None,
            "stop": False,
            "created": time.time(),
            "meta": {"flow_id": fid, "mode": mode, **llm_meta},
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
                _, _, err = reports_mod.llm_call_stream(
                    messages,
                    cfg,
                    max_tokens=cfg.get("max_tokens"),
                    on_delta=on_delta,
                )
            except Exception as exc:
                log.exception("抓包 AI 诊断线程异常 job=%s", job_id[:8])
                err = f"分析异常终止：{exc}"
            with job["lock"]:
                if err and not job["text"] and not job["stop"]:
                    job["error"] = err
                job["done"] = True

        job["thread"] = threading.Thread(target=_work, name=f"px-ai-{job_id[:6]}", daemon=True)
        job["thread"].start()
        return 200, {"ok": True, "job_id": job_id, **llm_meta}
