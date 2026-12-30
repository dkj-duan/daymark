"""SSH 扩展 API：~/.ssh/config 导入、终端 cwd/排障日志记录、多机派发执行、跨机 SFTP 直传与对比。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
import os
import time

from .common import ApiError
from .. import ssh_config, ssh_ops, ssh_tools

log = logging.getLogger("vigil.ssh")

MAX_DISPATCH_SESSIONS = 20
MAX_DISPATCH_WORKERS = 8


class SshExtApiMixin:

    # ---------- ~/.ssh/config 扫描与批量导入 ----------

    def ssh_config_scan(self, match, query, body):
        existing = self.storage.list_ssh_hosts()
        path = ssh_config.default_ssh_config_path()
        entries = ssh_config.parse_ssh_config(path, existing_hosts=existing)
        return 200, {
            "ok": True,
            "path": path,
            "exists": os.path.isfile(path),
            "entries": entries,
        }

    def ssh_config_import(self, match, query, body):
        body = body or {}
        items = body.get("entries") or []
        if not isinstance(items, list) or not items:
            raise ApiError(400, "请选择要导入的主机")
        existing = self.storage.list_ssh_hosts()
        by_alias = {str(h.get("name") or "").strip().lower(): int(h["id"]) for h in existing}
        added: list[dict] = []
        skipped = 0
        pending_jumps: list[tuple[int, str]] = []
        for raw in items[:100]:
            if not isinstance(raw, dict):
                continue
            name = str(raw.get("name") or raw.get("alias") or "").strip()[:100]
            host = str(raw.get("host") or "").strip()[:255]
            if not name or not host:
                skipped += 1
                continue
            try:
                port = max(1, min(65535, int(raw.get("port") or 22)))
            except (TypeError, ValueError):
                port = 22
            username = str(raw.get("username") or "root").strip()[:120] or "root"
            key_path = os.path.expanduser(str(raw.get("key_path") or "").strip())
            auth_type = "key" if (str(raw.get("auth_type") or "") == "key" and key_path) else "password"
            env_tag = ssh_config.normalize_env_tag(raw.get("env_tag"))
            group_name = str(raw.get("group_name") or "").strip()[:60]
            # 跳过完全重复的连接
            dup = any(
                str(h.get("host") or "").lower() == host.lower()
                and int(h.get("port") or 22) == port
                and str(h.get("username") or "") == username
                for h in self.storage.list_ssh_hosts()
            )
            if dup:
                skipped += 1
                continue
            new_id = self.storage.add_ssh_host(
                name=name, host=host, port=port, username=username,
                auth_type=auth_type, password="", key_path=key_path,
                key_passphrase="", group_name=group_name, env_tag=env_tag,
                jump_host_id=0,
            )
            by_alias[name.lower()] = int(new_id)
            proxy_jump = str(raw.get("proxy_jump") or "").strip()
            if proxy_jump:
                # 多跳时只取第一跳别名，或留给用户在编辑表单里细化
                first_hop = proxy_jump.split(",")[0].strip().lower()
                if first_hop:
                    pending_jumps.append((int(new_id), first_hop))
            added.append({"id": int(new_id), "name": name, "host": host})
        # 导入完成后统一回填跳板机关系
        for hid, hop_alias in pending_jumps:
            jid = by_alias.get(hop_alias)
            if jid and jid != hid:
                self.storage.update_ssh_host(hid, {"jump_host_id": jid})
        return 200, {
            "ok": True,
            "added": len(added),
            "skipped": skipped,
            "hosts": self.storage.list_ssh_hosts(),
        }

    # ---------- 终端 cwd 与排障日志导出 / 自动记录 ----------

    def ssh_transcript(self, match, query, body):
        sid = (query.get("id") or [""])[0]
        if not sid:
            raise ApiError(400, "缺少会话 id")
        data = self._ssh_call(self._ssh_manager().get_transcript, sid)
        return 200, {"ok": True, **data}

    def ssh_transcript_record(self, match, query, body):
        body = body or {}
        sid = str(body.get("id") or "").strip()
        action = str(body.get("action") or "start").strip().lower()
        if not sid:
            raise ApiError(400, "缺少会话 id")
        manager = self._ssh_manager()
        if action == "stop":
            info = self._ssh_call(manager.stop_transcript, sid)
            return 200, {"ok": True, **info}
        log_dir = os.path.join(self.images_data_base_dir(), "ssh-logs")
        info = self._ssh_call(manager.start_transcript, sid, log_dir)
        return 200, {"ok": True, **info}

    def ssh_transcript_save(self, match, query, body):
        body = body or {}
        sid = str(body.get("id") or "").strip()
        target = str(body.get("target") or "note").strip().lower()
        if not sid:
            raise ApiError(400, "缺少会话 id")
        data = self._ssh_call(self._ssh_manager().get_transcript, sid, 80_000)
        text = data.get("text") or ""
        if not text:
            raise ApiError(400, "当前终端还没有可导出的输出")
        label = data.get("label") or "SSH 会话"
        stamp = time.strftime("%Y-%m-%d %H:%M")
        md = f"### {label} 排障日志（{stamp}）\n\n```text\n{text}\n```\n"
        if target == "inbox":
            item = self.storage.add_inbox_item(
                source="ssh",
                title=f"SSH 排障日志 · {label}",
                body=md[:40_000],
                source_ref=f"ssh:{sid[:12]}",
                assets=[],
            )
            return 200, {"ok": True, "target": "inbox", "item": item}
        note = self.storage.add_note(
            title=f"SSH 排障日志 · {label} ({stamp})",
            body=md[:60_000],
            folder=str(body.get("folder") or "运维记录"),
            tags="ssh,排障",
        )
        return 200, {"ok": True, "target": "note", "note": note}

    # ---------- 多机快捷命令派发汇总 ----------

    def ssh_dispatch_command(self, match, query, body):
        body = body or {}
        session_ids = [str(s).strip() for s in (body.get("session_ids") or []) if str(s).strip()]
        command = str(body.get("command") or "").strip()
        confirm_danger = bool(body.get("confirm_danger"))
        if not session_ids:
            raise ApiError(400, "请先选择至少一个已连接的会话")
        if not command:
            raise ApiError(400, "请输入要下发的命令")
        danger = ssh_tools.scan_dangerous_command(command)
        if danger.get("warned") and not confirm_danger:
            reasons = "；".join(danger.get("reasons") or []) or "存在潜在风险"
            raise ApiError(400, f"检测到高危命令（{reasons}），请先确认风险后再派发")
        timeout = max(3, min(30, int(body.get("timeout") or 12)))
        manager = self._ssh_manager()
        session_ids = list(dict.fromkeys(session_ids))[:MAX_DISPATCH_SESSIONS]

        def _run_one(sid: str) -> dict:
            t0 = time.perf_counter()
            try:
                sess = manager.get(sid)
                res = ssh_ops._exec_session(sess, command, timeout=timeout, max_chars=16_000, redact=True)
                return {
                    "session_id": sid,
                    "label": sess.label,
                    "env_tag": getattr(sess, "env_tag", ""),
                    "ok": res["exit_code"] == 0 and not res["timed_out"],
                    "exit_code": res["exit_code"],
                    "timed_out": res["timed_out"],
                    "output": res["output"],
                    "elapsed_ms": int((time.perf_counter() - t0) * 1000),
                    "error": "",
                }
            except Exception as exc:
                return {
                    "session_id": sid,
                    "label": sid[:8],
                    "env_tag": "",
                    "ok": False,
                    "exit_code": None,
                    "timed_out": False,
                    "output": "",
                    "elapsed_ms": int((time.perf_counter() - t0) * 1000),
                    "error": str(exc),
                }

        results = []
        with ThreadPoolExecutor(max_workers=min(MAX_DISPATCH_WORKERS, len(session_ids))) as pool:
            futs = [pool.submit(_run_one, sid) for sid in session_ids]
            for fut in as_completed(futs):
                results.append(fut.result())
        order = {sid: idx for idx, sid in enumerate(session_ids)}
        results.sort(key=lambda r: order.get(r["session_id"], 999))
        return 200, {
            "ok": True,
            "command": command,
            "results": results,
        }

    # ---------- 跨机 SFTP 直传与对比 ----------

    def ssh_sftp_transfer_between(self, match, query, body):
        body = body or {}
        src_sid = str(body.get("src_session_id") or "").strip()
        src_path = str(body.get("src_path") or "").strip()
        dst_sid = str(body.get("dst_session_id") or "").strip()
        dst_dir = str(body.get("dst_dir") or "/").strip() or "/"
        if not src_sid or not dst_sid:
            raise ApiError(400, "请选择源会话和目标会话")
        if not src_path:
            raise ApiError(400, "请选择要传输的源文件")
        if body.get("async"):
            from .. import ssh_sftp_jobs
            return 200, self._ssh_call(
                ssh_sftp_jobs.start_cross_transfer,
                self._ssh_manager(), src_sid, src_path, dst_sid, dst_dir,
            )
        res = self._ssh_call(
            self._ssh_manager().sftp_transfer_between,
            src_sid, src_path, dst_sid, dst_dir,
        )
        return 200, res

    def ssh_sftp_cross_status(self, match, query, body):
        from .. import ssh_sftp_jobs
        jid = (query.get("job_id") or [""])[0]
        return 200, self._ssh_call(ssh_sftp_jobs.get_cross_transfer, jid)

    def ssh_sftp_cross_cancel(self, match, query, body):
        from .. import ssh_sftp_jobs
        jid = str((body or {}).get("job_id") or "").strip()
        return 200, self._ssh_call(ssh_sftp_jobs.cancel_cross_transfer, jid)

    def ssh_log_tail_start(self, match, query, body):
        from .. import ssh_sftp_jobs
        b = body or {}
        return 200, self._ssh_call(
            ssh_sftp_jobs.start_log_tail,
            self._ssh_manager(),
            str(b.get("session_id") or "").strip(),
            str(b.get("path") or "").strip(),
            int(b.get("lines") or 120),
        )

    def ssh_log_tail_read(self, match, query, body):
        from .. import ssh_sftp_jobs
        tid = (query.get("tail_id") or [""])[0]
        since = int((query.get("since") or ["0"])[0] or 0)
        kw = (query.get("keyword") or [""])[0]
        return 200, self._ssh_call(ssh_sftp_jobs.read_log_tail, tid, since, kw)

    def ssh_log_tail_stop(self, match, query, body):
        from .. import ssh_sftp_jobs
        tid = str((body or {}).get("tail_id") or "").strip()
        return 200, self._ssh_call(ssh_sftp_jobs.stop_log_tail, tid)

    def ssh_sftp_search(self, match, query, body):
        from .. import ssh_sftp_jobs
        b = body or {}
        return 200, self._ssh_call(
            ssh_sftp_jobs.search_remote_files,
            self._ssh_manager(),
            str(b.get("session_id") or "").strip(),
            str(b.get("base_dir") or "/").strip(),
            str(b.get("query") or "").strip(),
            str(b.get("mode") or "name").strip(),
            int(b.get("max_results") or 60),
        )

    def ssh_sftp_compare_pair(self, match, query, body):
        """从两个活跃会话各读取一个文本文件，写入对比草稿并返回供 #/compare 使用的内容。"""
        body = body or {}
        left_sid = str(body.get("left_session_id") or "").strip()
        left_path = str(body.get("left_path") or "").strip()
        right_sid = str(body.get("right_session_id") or "").strip()
        right_path = str(body.get("right_path") or left_path).strip()
        if not left_sid or not right_sid or not left_path or not right_path:
            raise ApiError(400, "请指定要对比的两台会话及文件路径")
        manager = self._ssh_manager()
        left_sess = self._ssh_call(manager.get, left_sid)
        right_sess = self._ssh_call(manager.get, right_sid)
        left_data = self._ssh_call(manager.sftp_read_file, left_sid, left_path)
        right_data = self._ssh_call(manager.sftp_read_file, right_sid, right_path)
        return 200, {
            "ok": True,
            "left": {
                "label": f"{left_sess.label}:{left_path}",
                "content": left_data.get("content") or "",
            },
            "right": {
                "label": f"{right_sess.label}:{right_path}",
                "content": right_data.get("content") or "",
            },
        }

    # ---------- 外部 SSH 客户端 / 堡垒机交棒与协议设置 ----------

    def ssh_external_enqueue(self, match, query, body):
        """本机单实例 IPC 交棒入口：必须携带合法 `X-Daymark-IPC` 随机令牌。"""
        from .. import ssh_handoff
        body = body or {}
        if not ssh_handoff.verify_ipc_token(body.get("_ipc_header") or ""):
            raise ApiError(403, "IPC 鉴权失败")
        host = str(body.get("host") or "").strip()
        if not host:
            raise ApiError(400, "缺少目标主机地址")
        req_id = ssh_handoff.enqueue(body, notify=True)
        return 200, {"ok": True, "id": req_id}

    def ssh_external_pending(self, match, query, body):
        """返回待连接的外部 SSH 元数据（绝不返回密码/私钥口令）。"""
        from .. import ssh_handoff
        return 200, {"ok": True, "items": ssh_handoff.list_pending_public()}

    def ssh_external_connect(self, match, query, body):
        """从后端内存队列一次性消费凭据并建立临时/堡垒机会话（明文不经前端）。"""
        from .. import ssh_handoff
        from ..settings_contract import domain_defaults
        body = body or {}
        req_id = str(body.get("id") or "").strip()
        if not req_id:
            raise ApiError(400, "缺少待连接任务 id")
        item = ssh_handoff.pop_pending(req_id)
        if not item:
            raise ApiError(404, "外部连接请求已过期或已被处理")
        ssh_cfg = {**domain_defaults("ssh"), **(self.storage.get_setting("ssh", {}) or {})}
        mux_only = bool(ssh_cfg.get("external_mux_default", True))
        skip_tofu = bool(ssh_cfg.get("external_skip_tofu", True))
        legacy_algos = bool(ssh_cfg.get("external_legacy_algos", False))
        manager = self._ssh_manager()
        r = self._ssh_call(
            manager.connect,
            host=item["host"],
            port=item["port"],
            username=item["username"],
            auth_type=item["auth_type"],
            password=item.get("password") or "",
            key_path=item.get("key_path") or "",
            key_passphrase=item.get("key_passphrase") or "",
            label=item.get("title") or item["host"],
            ephemeral=True,
            mux_only=mux_only,
            skip_tofu_fail=skip_tofu,
            legacy_algos=legacy_algos,
            source_format=item.get("source_format") or "external",
        )
        host_key = f"ext:{item['username']}@{item['host']}:{item['port']}"
        self._ssh_call(manager.get, r["id"]).host_key = host_key
        return 200, {
            "ok": True,
            "host_key": host_key,
            "env_tag": "",
            "jump_host_id": 0,
            **r,
        }

    def ssh_external_parse(self, match, query, body):
        """设置页解析预览：解析 PuTTY/Xshell/OpenSSH/MobaXterm/ssh:// 并脱敏返回。"""
        from .. import ssh_uri
        text = str((body or {}).get("text") or "").strip()
        if not text:
            return 200, {"ok": True, "parsed": None}
        parsed = ssh_uri.parse_ssh_command_line(text)
        return 200, {"ok": True, "parsed": ssh_uri.redact_parsed(parsed)}

    def ssh_external_client_info(self, match, query, body):
        """返回启动路径、常见堡垒机模板与 ssh:// 协议注册状态。"""
        from .. import ssh_handoff, ssh_uri
        return 200, {
            "ok": True,
            "launch": ssh_handoff.launch_command_info(),
            "protocol": ssh_handoff.ssh_protocol_status(),
            "templates": list(ssh_uri.CLIENT_TEMPLATES),
        }

    def ssh_external_protocol(self, match, query, body):
        """一键注册或卸载当前用户 Windows ssh:// 协议关联。"""
        from .. import ssh_handoff
        enable = bool((body or {}).get("enable"))
        try:
            st = ssh_handoff.set_ssh_protocol_registered(enable)
        except Exception as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, {"ok": True, "protocol": st}
