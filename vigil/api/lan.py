"""手机传文件（局域网）API：会话开关 / 二维码 / 共享清单 / 收件列表。

会话对象懒挂在 Api 实例上（self._lan_share）；收件根目录 = 数据目录/mobile-inbox。
二维码直接复用 qr_tools（segno 缺失时降级为只给 URL 文本）。
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid

from ..settings_contract import lan_settings
from .common import ApiError
from .jobs import job_get, job_put, job_update

log = logging.getLogger("vigil.api.lan")


class LanApiMixin:

    def _lan(self):
        share = getattr(self, "_lan_share", None)
        if share is None:
            from ..lan_share import LanShare
            share = LanShare(
                os.path.join(self.images_data_base_dir(), "mobile-inbox"),
                on_text=self._mshare_on_text,
                on_uploaded=self._mshare_on_uploaded,
                get_clips=self._mshare_recent_clips,
            )
            self._lan_share = share
        return share

    def _mshare_on_text(self, text: str, target: str) -> dict:
        if target == "todo":
            self.storage.add_todo(text[:200], notes=text if len(text) > 200 else "", source="mshare")
            return {"message": "已创建为电脑待办"}
        if target == "inbox":
            from .. import inbox
            item = inbox.capture_external(self.storage, source="mshare", title=text[:60], text=text)
            sched = getattr(self, "scheduler", None)
            if sched is not None and hasattr(sched, "fire_event"):
                sched.fire_event("inbox.created", {"id": item.get("id"), "source": "mshare", "title": item.get("title")})
            return {"message": "已存入电脑统一收件箱"}
        # 默认直达电脑系统剪贴板
        from .. import clipboard as clip_mod
        clip_mod.write_text(text)
        return {"message": "已复制到电脑剪贴板"}

    def _mshare_on_uploaded(self, saved: list[dict]) -> None:
        if not saved:
            return
        names = "、".join(str(x.get("name") or "") for x in saved[:3])
        if len(saved) > 3:
            names += f" 等 {len(saved)} 个文件"
        paths_text = "\n".join(str(x.get("path") or "") for x in saved[:10])
        try:
            from .. import inbox
            item = inbox.capture_files(
                self.storage,
                source="mshare",
                title=f"手机传来：{names}"[:100],
                files=saved,
                text=paths_text,
                source_ref=str(saved[0].get("path") or ""),
            )
            sched = getattr(self, "scheduler", None)
            if sched is not None and hasattr(sched, "fire_event"):
                sched.fire_event("inbox.created", {"id": item.get("id"), "source": "mshare", "title": item.get("title")})
        except Exception as exc:
            log.debug("手机传文件写入收件箱失败（忽略）：%s", exc)
        notifier = getattr(self, "notifier", None)
        if notifier is not None:
            try:
                if hasattr(notifier, "send_local"):
                    notifier.send_local({"name": "手机传文件", "id": None}, "remind", f"已收到：{names}")
                elif hasattr(notifier, "send_state"):
                    notifier.send_state({"name": "手机传文件", "id": None}, "remind", f"已收到：{names}", local_only=True)
            except Exception as exc:
                log.debug("手机传文件桌面提醒失败（忽略）：%s", exc)

    def _mshare_recent_clips(self) -> list[dict]:
        rows = self.storage.clipboard_items(limit=12) or []
        out = []
        for r in rows:
            if r.get("kind") != "text":
                continue
            txt = str(r.get("content") or r.get("text_preview") or "").strip()
            if not txt:
                continue
            low = txt.lower()
            if any(k in low for k in ("password", "secret", "token=", "bearer ", "-----begin ")):
                continue
            out.append({"text": txt[:2000], "preview": txt.replace("\n", " ")[:120]})
            if len(out) >= 6:
                break
        return out

    def _lan_qr(self, url: str) -> str:
        """URL → base64 PNG；segno 缺失返回空串（前端降级只显示链接）。"""
        try:
            from ..tools import qr_tools
            return qr_tools.generate(url, scale=6, border=2, fmt="png")["data"]
        except Exception:
            return ""

    def lan_status(self, match, query, body):
        import sys
        from ..lan_share import lan_network_info
        share = self._lan()
        running = share.running
        net = lan_network_info()
        return 200, {
            "running": running,
            "url": share.url() if running else "",
            "qr": share.qr_b64 if running else "",
            "port": share.port,
            "lan_ip": net["ip"],
            "host_ip": share.active_ip(),
            "lan_ips": net["candidates"],
            "tun_detected": net["tun_detected"],
            "tun_names": net["tun_names"],
            "exe_path": sys.executable,
            "expires_at": share.expires_at,
            "remaining_sec": max(0, int(share.expires_at - time.time()))
                if running else 0,
            "shared": share.shared_public(),
            "received": share.received_list(100),
            "inbox": share.inbox_root,
        }

    def lan_start(self, match, query, body):
        body = body or {}
        try:
            minutes = int(body.get("minutes") or 120)
        except (TypeError, ValueError) as e:
            raise ApiError(400, "会话时长无效") from e
        host_ip = str(body.get("ip") or "").strip()
        share = self._lan()
        try:
            r = share.start(minutes=minutes, host_ip=host_ip)
        except ValueError as e:
            raise ApiError(400, str(e)) from e
        qr = self._lan_qr(r["url"])
        share.qr_b64 = qr
        return 200, {"ok": True, "url": r["url"], "port": share.port,
                     "host_ip": share.active_ip(),
                     "expires_at": r["expires_at"], "qr": qr}

    def lan_set_host(self, match, query, body):
        """切换二维码使用的本机局域网 IP（多网卡时无需重建会话即可重绘二维码）。"""
        body = body or {}
        ip = str(body.get("ip") or "").strip()
        share = self._lan()
        try:
            active = share.set_host_ip(ip)
        except ValueError as e:
            raise ApiError(400, str(e)) from e
        url = share.url() if share.running else ""
        qr = self._lan_qr(url) if url else ""
        if share.running:
            share.qr_b64 = qr
        return 200, {"ok": True, "host_ip": active, "url": url, "qr": qr}

    def lan_extend(self, match, query, body):
        """延长当前手机传文件会话有效期（不改端口与 token，手机无需重扫）。"""
        body = body or {}
        try:
            minutes = int(body.get("minutes") or 60)
        except (TypeError, ValueError) as e:
            raise ApiError(400, "续期时长无效") from e
        share = self._lan()
        try:
            expires_at = share.extend(minutes=minutes)
        except RuntimeError as e:
            raise ApiError(400, str(e)) from e
        return 200, {
            "ok": True,
            "expires_at": expires_at,
            "remaining_sec": max(0, int(expires_at - time.time())),
        }

    def lan_stop(self, match, query, body):
        self._lan().stop()
        return 200, {"ok": True}

    def lan_firewall_allow(self, match, query, body):
        """通过 Windows 标准 UAC 提示为当前程序添加入站放行规则（保持公用网络不变）。"""
        if os.name != "nt":
            raise ApiError(400, "仅 Windows 支持自动添加防火墙规则")
        import ctypes
        import sys

        exe = os.path.abspath(sys.executable)
        rule_name = "日迹 Daymark LAN"
        # 先删同名旧规则再添加，保持幂等且同时放行 Public/Private 入站 TCP
        ps_cmd = (
            f'Remove-NetFirewallRule -DisplayName "{rule_name}" -ErrorAction SilentlyContinue; '
            f'New-NetFirewallRule -DisplayName "{rule_name}" -Direction Inbound '
            f'-Action Allow -Protocol TCP -Program "{exe}" -Profile Any'
        )
        args = f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "{ps_cmd}"'
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", "powershell.exe", args, None, 0)
        if int(ret) <= 32:
            return 200, {"ok": False, "cancelled": True, "error": "未获得管理员授权，可手动在防火墙中放行"}
        return 200, {"ok": True, "program": exe, "rule": rule_name}

    def lan_clipboard_push(self, match, query, body):
        """电脑端快发一段文本到系统剪贴板，手机端「电脑剪贴板」标签立刻可见。"""
        text = str((body or {}).get("text") or "").strip()
        if not text:
            raise ApiError(400, "请输入要发给手机的文字或链接")
        if len(text) > 64 * 1024:
            raise ApiError(400, "文本过长（上限 64KB）")
        from .. import clipboard as clip_mod
        clip_mod.write_text(text)
        # 顺手写一条历史记录，避免未开剪贴板监听线程时手机端读不到
        try:
            self.storage.add_clipboard_item("text", content=text[:20000], text_preview=text[:200])
        except Exception as exc:
            log.debug("写入剪贴板历史跳过：%s", exc)
        return 200, {"ok": True}

    def lan_received_delete(self, match, query, body):
        """删除收件箱里的文件：路径必须严格位于 mobile-inbox 根目录内（防任意删除）。"""
        body = body or {}
        target = str(body.get("path") or "").strip().strip('"')
        if not target:
            raise ApiError(400, "缺少文件路径")
        share = self._lan()
        root = os.path.abspath(share.inbox_root)
        full = os.path.abspath(os.path.expanduser(target))
        if full != root and not full.startswith(root + os.sep):
            raise ApiError(403, "只能删除收件目录内的文件")
        if not os.path.isfile(full):
            raise ApiError(404, "文件不存在或已被删除")
        try:
            os.remove(full)
        except OSError as e:
            raise ApiError(500, f"删除失败：{e}") from e
        self._notify_mobile_event("shared")
        return 200, {"ok": True, "received": share.received_list(100)}

    def _notify_mobile_event(self, *domains: str) -> None:
        svc = getattr(self, "_mobile_svc", None)
        if svc is not None and getattr(svc, "running", False) and hasattr(svc, "publish_event"):
            svc.publish_event(*domains)

    def lan_shared_add(self, match, query, body):
        body = body or {}
        paths = body.get("paths")
        if not isinstance(paths, list) or not paths:
            raise ApiError(400, "请先选择要共享的文件")
        shared = self._lan().add_shared([str(p) for p in paths])
        self._notify_mobile_event("shared")
        return 200, {"ok": True, "shared": shared}

    def lan_shared_remove(self, match, query, body):
        body = body or {}
        try:
            index = int(body.get("index"))
        except (TypeError, ValueError) as e:
            raise ApiError(400, "索引无效") from e
        shared = self._lan().remove_shared(index)
        self._notify_mobile_event("shared")
        return 200, {"ok": True, "shared": shared}

    def lan_shared_clear(self, match, query, body):
        shared = self._lan().clear_shared()
        self._notify_mobile_event("shared")
        return 200, {"ok": True, "shared": shared}


class LanTransferApiMixin:
    """局域网设备直传（设备 ↔ 设备）的 API。

    与上面 LanApiMixin（手机传文件）是两条链路：这边对端是另一台电脑，
    走配对码 + HMAC 签名互认，文件流式直传。**服务的开与关是运行态**，
    不落库——用户要求「不用就关」，所以关掉是真关（不留监听端口）。
    """

    def _lan_svc(self):
        """取（并按需创建）传输服务；auto_start 开着时随应用启动自动拉起。"""
        svc = getattr(self, "_lan_transfer", None)
        if svc is None:
            from ..lan_transfer import LanTransfer
            cfg = lan_settings(self.storage)
            inbox = (cfg.get("inbox")
                     or os.path.join(self.images_data_base_dir(), "lan-inbox"))
            name = (cfg.get("device_name")
                    or os.environ.get("COMPUTERNAME") or "日迹设备")
            svc = LanTransfer(self.storage, inbox, name,
                              on_received=self._lan_on_received)
            self._lan_transfer = svc
            if cfg.get("auto_start"):
                try:
                    svc.start()
                except Exception as e:
                    log.warning("局域网传输：随应用启动失败：%s", e)
        return svc

    def _lan_on_received(self, file_name: str, peer_name: str, path: str):
        """收到文件：桌面弹一张提醒（浏览器模式没有桌面弹窗就跳过）。"""
        popup = getattr(self.notifier, "desktop_popup", None)
        if not popup:
            return
        try:
            popup(f"收到局域网文件 · {file_name}", f"来自 {peer_name}", "", "remind")
        except Exception as e:
            log.warning("局域网传输：收件提醒失败：%s", e)

    def _lan_payload(self) -> dict:
        svc = self._lan_svc()
        st = svc.status()
        st["peers"] = svc.peers()
        st["transfers"] = self.storage.list_lan_transfers(50)
        st["settings"] = lan_settings(self.storage)
        return st

    # ---- 服务开关 ----

    def lan_service(self, match, query, body):
        return 200, self._lan_payload()

    def lan_service_set(self, match, query, body):
        """开启/关闭传输服务。关闭 = 释放监听端口（真关闭，不是「不响应」）。"""
        body = body or {}
        svc = self._lan_svc()
        want = bool(body.get("enabled"))
        if want and not svc.running:
            cfg = lan_settings(self.storage)
            if cfg.get("device_name"):
                svc.device_name = cfg["device_name"]
            try:
                svc.start()
            except OSError as e:
                # 端口被占这类事要给中文人话，不是 OSError 栈
                raise ApiError(400, str(e)) from e
        elif not want and svc.running:
            svc.stop()
        return 200, self._lan_payload()

    def lan_code_reset(self, match, query, body):
        """重置配对码：旧码立刻失效，已配对设备需要重新配对一次。"""
        svc = self._lan_svc()
        code = svc.reset_code()
        return 200, {"ok": True, "code": code, "peers": svc.peers()}

    # ---- 配对 ----

    def lan_pair(self, match, query, body):
        body = body or {}
        svc = self._lan_svc()
        if not svc.running:
            raise ApiError(400, "请先开启局域网传输")
        try:
            port = int(body.get("port") or 0)
        except (TypeError, ValueError):
            port = 0
        try:
            r = svc.pair_with(str(body.get("ip") or ""), port,
                              str(body.get("code") or ""))
        except ValueError as e:
            raise ApiError(400, str(e)) from e
        except ConnectionError as e:
            raise ApiError(502, str(e)) from e
        except OSError as e:
            raise ApiError(502, f"连不上对方：{e}") from e
        return 200, {**r, "peers": svc.peers()}

    def lan_peers_remove(self, match, query, body):
        body = body or {}
        svc = self._lan_svc()
        svc.remove_peer(str(body.get("device_id") or ""))
        return 200, {"ok": True, "peers": svc.peers()}

    # ---- 发送 ----

    def lan_send(self, match, query, body):
        body = body or {}
        svc = self._lan_svc()
        if not svc.running:
            raise ApiError(400, "请先开启局域网传输")
        peer_id = str(body.get("peer_id") or "").strip()
        path = str(body.get("path") or "").strip().strip('"')
        if not peer_id:
            raise ApiError(400, "请选择要发送到的设备")
        if not path or not os.path.isfile(path):
            raise ApiError(400, "文件不存在或已被移动")
        tid = self._start_lan_send(peer_id, path)
        return 200, {"ok": True, "tid": tid}

    def _start_lan_send(self, peer_id: str, path: str) -> str:
        """登记一个发送任务并起后台线程推送，返回 tid。

        推送是同步的大文件流式传输，所以**一律放后台线程**——启动器这类
        前台入口要是直接调 send_file，大文件会把界面卡死。
        """
        peer = self.storage.get_lan_peer(peer_id) or {}
        size = os.path.getsize(path)
        tid = uuid.uuid4().hex[:12]
        job_put(tid, {"status": "running", "percent": 0, "sent": 0, "size": size,
                       "file_name": os.path.basename(path), "peer_id": peer_id,
                       "peer_name": str(peer.get("name") or peer_id),
                       "started": time.time(), "error": ""})
        self.storage.add_lan_transfer(
            tid, "out", peer_id, str(peer.get("name") or peer_id),
            os.path.basename(path), size, "sending")
        threading.Thread(target=self._lan_send_worker,
                         args=(tid, peer_id, path),
                         name=f"vigil-lan-send-{tid}", daemon=True).start()
        return tid

    def _lan_send_files(self, peer_id: str, paths: list) -> dict:
        """启动器「局域网发送」：把剪贴板/选中的文件直推到已配对设备。

        服务默认关闭，但用户点了「局域网发送」就是明确意图——顺手把服务开起来
        （不开的话这一步必然失败，用户还得自己再跑一趟）。失败要给中文人话。
        """
        svc = self._lan_svc()
        if not svc.running:
            try:
                svc.start()
            except OSError as e:
                raise ApiError(400, str(e)) from e
        peer_id = str(peer_id or "").strip()
        peer = self.storage.get_lan_peer(peer_id) or {}
        name = str(peer.get("name") or peer_id)
        tids = []
        for raw in paths or []:
            path = str(raw or "").strip().strip('"')
            if not path or not os.path.isfile(path):
                continue
            try:
                tids.append(self._start_lan_send(peer_id, path))
            except OSError as e:
                log.warning("局域网传输：启动器发送准备失败：%s", e)
        if not tids:
            raise ApiError(400, "没有可发送的文件")
        return {"ok": True,
                "message": f"正在发送到 {name}（{len(tids)} 个文件）"}

    def _lan_send_worker(self, tid: str, peer_id: str, path: str):
        svc = getattr(self, "_lan_transfer", None)
        if svc is None:
            return

        def on_progress(sent: int, size: int):
            job_update(tid, sent=sent, size=size,
                       percent=int(sent * 100 / size) if size else 0)

        try:
            r = svc.send_file(peer_id, path, tid, on_progress=on_progress)
            job_update(tid, status="done", percent=100, sent=int(r.get("sent") or 0),
                       path=str(r.get("saved_path") or ""))
            self.storage.update_lan_transfer(tid, state="done",
                                             local_path=str(r.get("saved_path") or ""))
        except InterruptedError:
            job_update(tid, status="cancelled")
            self.storage.update_lan_transfer(tid, state="cancelled")
        except Exception as e:
            log.warning("局域网传输：发送失败：%s", e)
            job_update(tid, status="failed", error=str(e))
            self.storage.update_lan_transfer(tid, state="failed", error=str(e))
            # 发送失败必须让用户看见：启动器里点完只提示「正在发送」，
            # 没有后继通知就等于静默失败（对方没开服务/端口不通都走这里）
            popup = getattr(self.notifier, "desktop_popup", None)
            if popup:
                try:
                    name = os.path.basename(path)
                    popup(f"局域网发送失败 · {name}", str(e), "", "remind")
                except Exception:
                    log.debug("局域网发送失败提醒弹窗失败（跳过）", exc_info=True)

    def lan_transfer_status(self, match, query, body):
        tid = str(match.group(1) or "")
        job = job_get(tid) or {}
        row = self.storage.get_lan_transfer(tid) or {}
        return 200, {"ok": True, "job": job, "row": row}

    def lan_transfer_cancel(self, match, query, body):
        body = body or {}
        tid = str(body.get("tid") or "").strip()
        if not tid:
            raise ApiError(400, "缺少传输编号")
        svc = self._lan_svc()
        # 已经传完的别再标成「已取消」——对方文件都收到了（2026-10-27 用户实撞：
        # 页面卡在进行中，用户点了取消，对面其实早就收好了）
        job = job_get(tid) or {}
        row = self.storage.get_lan_transfer(tid) or {}
        current = str(job.get("status") or row.get("state") or "")
        if current in ("done", "failed", "cancelled"):
            return 200, {"ok": True, "tid": tid, "status": current, "already": True}
        svc.cancel(tid)
        job_update(tid, status="cancelled")
        self.storage.update_lan_transfer(tid, state="cancelled")
        return 200, {"ok": True, "tid": tid, "status": "cancelled", "already": False}

    def lan_transfers(self, match, query, body):
        return 200, {"ok": True,
                     "transfers": self.storage.list_lan_transfers(100)}

    def lan_transfer_delete(self, match, query, body):
        """删掉一条传输记录：**只清记录，不动文件**。

        发送记录的文件是用户自己的源文件（绝不能碰），接收记录想连文件
        一起删走 lan_inbox_delete。失败/取消的旧记录没有文件可指，
        不给删除入口就一直躺在列表里变僵尸行（2026-10-28 用户实撞）。
        """
        body = body or {}
        tid = str(body.get("tid") or "").strip()
        if not tid:
            raise ApiError(400, "缺少传输编号")
        row = self.storage.get_lan_transfer(tid) or {}
        if not row:
            raise ApiError(404, "没有这条记录")
        if str(row.get("state") or "") in ("sending", "receiving"):
            raise ApiError(400, "传输还在进行中，请先取消再删除记录")
        self.storage.delete_lan_transfer(tid)
        return 200, {"ok": True, "transfers": self.storage.list_lan_transfers(50)}

    def lan_inbox_delete(self, match, query, body):
        """删掉一条已收文件：路径必须严格位于局域网收件根内（防任意删除）。

        记录跟着文件一起删——文件没了记录还留着，列表里就是一行点不开的僵尸。
        """
        body = body or {}
        tid = str(body.get("tid") or "").strip()
        if not tid:
            raise ApiError(400, "缺少传输编号")
        row = self.storage.get_lan_transfer(tid) or {}
        if not row:
            raise ApiError(404, "没有这条记录")
        path = str(row.get("local_path") or "").strip()
        if not path:
            raise ApiError(400, "这条记录没有对应的文件")
        svc = self._lan_svc()
        root = os.path.abspath(svc.inbox_root)
        full = os.path.abspath(os.path.expanduser(path))
        if full != root and not full.startswith(root + os.sep):
            raise ApiError(403, "只能删除局域网收件目录内的文件")
        if os.path.isfile(full):
            try:
                os.remove(full)
            except OSError as e:
                raise ApiError(500, f"删除失败：{e}") from e
        self.storage.delete_lan_transfer(tid)
        return 200, {"ok": True, "transfers": self.storage.list_lan_transfers(50)}

