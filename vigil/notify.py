"""通知渠道：Windows Toast（PowerShell）、Webhook（钉钉/飞书/企业微信/Discord/Slack/通用）、SMTP 邮件。

设置存放在 storage 的 "notify" 键下：
{
  "toast": true,
  "webhooks": [{"type": "dingtalk", "url": "https://...", "enabled": true}],
  "email": {"enabled": false, "host": "...", "port": 465, "ssl": true,
            "user": "...", "password": "...", "from": "...", "to": "a@x.com,b@x.com"}

邮件为完整排版版：multipart/alternative（纯文本 + HTML），含品牌头、状态横幅、
故障详情、最近检查记录与面板入口；全部内联样式，兼容常见邮件客户端。
所有发送动作失败都不会抛异常（通知不该拖垮监控本身），只记录结果。
"""
import logging
import html
import json
import os
import smtplib
import subprocess
import ssl as ssl_mod
import threading
import time
import traceback
import urllib.request
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

log = logging.getLogger("vigil.notify")

_DND_LOCK = threading.Lock()
_DND_UNTIL = 0.0  # epoch seconds; 0 = 关闭


def set_dnd(minutes: int) -> dict:
    """开启/关闭专注免打扰（仅静默本机弹窗与 Toast，不影响测试与 Webhook/邮件）。"""
    global _DND_UNTIL
    mins = max(0, min(720, int(minutes or 0)))
    with _DND_LOCK:
        _DND_UNTIL = (time.time() + mins * 60) if mins > 0 else 0.0
    return dnd_status()


def _is_recording() -> bool:
    """录屏进行中（含暂停）自动静默桌面提醒，避免录进画面。"""
    try:
        from .record_tools import recorder
        st = (recorder.status() or {}).get("state")
        return st in ("recording", "paused")
    except Exception:
        return False


def dnd_status() -> dict:
    now = time.time()
    with _DND_LOCK:
        until = _DND_UNTIL
        if until and until <= now:
            until = 0.0
    rec = _is_recording()
    rem = max(0, int(until - now)) if until > now else 0
    return {
        "active": rem > 0,
        "until": int(until * 1000) if rem > 0 else 0,
        "remaining_sec": rem,
        "recording_silent": rec,
        "silenced": rem > 0 or rec,
    }

WEBHOOK_TYPES = [
    ("generic", "通用 JSON"),
    ("dingtalk", "钉钉"),
    ("feishu", "飞书"),
    ("wecom", "企业微信"),
    ("discord", "Discord"),
    ("slack", "Slack"),
]

# Windows 10/11 下借用 PowerShell 自己的 AppId 发 Toast，无需注册应用
_TOAST_APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
_TOAST_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('__XML__')
$toast = New-Object Windows.UI.Notifications.ToastNotification $xml
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('__APPID__').Show($toast)
"""


# XML 1.0 不接受 \x00-\x08 / \x0b\x0c / \x0e-\x1f：混进标题或正文会让整条
# Toast 的 LoadXml 抛错，通知静默消失，所以先把这些字符丢掉（\t\n\r 是合法的）
_XML_BAD = {c: None for c in range(32) if c not in (9, 10, 13)}


def _xml_escape(s: str) -> str:
    s = str(s).translate(_XML_BAD)
    return (s.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;").replace("'", "&apos;"))


def fmt_duration(ms) -> str:
    if ms is None:
        return "未知时长"
    s = max(1, int(ms / 1000))
    if s < 60:
        return f"{s} 秒"
    m, sec = divmod(s, 60)
    if m < 60:
        return f"{m} 分 {sec} 秒" if sec else f"{m} 分钟"
    h, mm = divmod(m, 60)
    if h < 24:
        return f"{h} 小时 {mm} 分" if mm else f"{h} 小时"
    d, hh = divmod(h, 24)
    return f"{d} 天 {hh} 小时" if hh else f"{d} 天"


def _hms(ms) -> str:
    return time.strftime("%H:%M:%S", time.localtime(ms / 1000))


def _fulltime(ms) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ms / 1000))


class Notifier:
    def __init__(self, storage, dashboard_url: str = "", desktop_popup=None):
        self.storage = storage
        self.dashboard_url = dashboard_url.rstrip("/")
        # 桌面右上角弹窗回调，由 desktop.py 注入：(title, body, link, event) -> bool。
        # CLI/浏览器模式没有 GUI 层，保持 None，dispatch 自动回退 PowerShell Toast。
        self.desktop_popup = desktop_popup
        self._alert_lock = threading.Lock()
        self._alert_listeners: list = []

    def add_alert_listener(self, cb) -> None:
        """注册实时告警监听（供手机伴侣 SSE 即时推送），严格保持单向依赖。"""
        if not callable(cb):
            return
        with self._alert_lock:
            if cb not in self._alert_listeners:
                self._alert_listeners.append(cb)

    def remove_alert_listener(self, cb) -> None:
        with self._alert_lock:
            if cb in self._alert_listeners:
                self._alert_listeners.remove(cb)

    def emit_alert(self, kind: str, title: str, detail: str = "", *, level: str = "info", key: str = "") -> None:
        """向实时订阅者（如手机伴侣 SSE）派发通知，不触发邮件/Webhook/桌面弹窗。"""
        with self._alert_lock:
            listeners = list(self._alert_listeners)
        if not listeners:
            return
        payload = {
            "key": str(key or f"{kind}:{int(time.time() * 1000)}"),
            "level": str(level or "info"),
            "kind": str(kind or "notice"),
            "title": str(title or "")[:120],
            "detail": str(detail or "")[:240],
            "ts": int(time.time() * 1000),
        }
        for cb in listeners:
            try:
                cb(payload)
            except Exception:
                log.debug("实时告警监听回调跳过", exc_info=True)

    # ---------- 对外入口 ----------

    def settings(self) -> dict:
        value = self.storage.get_setting("notify", {})
        if not isinstance(value, dict):
            value = {}
        # 桌面提醒弹窗默认开启（右上角自绘卡片）；toast 是弹窗不可用时的兜底渠道，
        # 默认同为开启，行为对老用户不变
        if "desktop_popup" not in value:
            value = {**value, "desktop_popup": True}
        if "toast" not in value:
            value = {**value, "toast": True}
        return value

    def send_state(self, mon: dict, event: str, message: str, duration_ms=None,
                   *, local_only: bool = False):
        """监控/待办/提醒类通知分发。event: "down" | "up" | "todo" | "remind"。
        local_only=True 时仅弹出本机桌面卡片/Toast，不触发邮件与外部 Webhook。
        返回各渠道结果列表；异常时返回空列表（通知不该拖垮调用方）。"""
        try:
            return self.dispatch(mon, event, message, duration_ms, local_only=local_only)
        except Exception:
            traceback.print_exc()
            return []

    def send_local(self, mon: dict, event: str, message: str, duration_ms=None):
        """仅本机桌面提醒（用于手机传文件、局域网互传等高频本地提示，不发邮件/Webhook）。"""
        return self.send_state(mon, event, message, duration_ms, local_only=True)

    def dispatch(self, mon: dict, event: str, message: str, duration_ms=None,
                 settings: dict = None, *, local_only: bool = False) -> list:
        """向已启用渠道发送，返回 [(渠道名, 结果), ...]。

        settings 只给设置页的「测试通知」用：把页面上还没保存的草稿传进来，
        避免用户刚填完 SMTP 点测试却走着旧配置（不传则读已存设置）。
        local_only=True 时仅走本机桌面弹窗/Toast，跳过 Webhook 与邮件。
        """
        s = settings if isinstance(settings, dict) else self.settings()
        title, body = self._compose(mon, event, message, duration_ms)
        ctx = self._build_context(mon, event, message, duration_ms, title, body)
        results = []
        # 本机通知：专注免打扰或录屏进行中时静默桌面弹窗与 Toast（测试通知除外）
        dnd = dnd_status() if event != "test" else {"silenced": False}
        if dnd.get("silenced"):
            reason = "recording" if dnd.get("recording_silent") else "dnd"
            log.info("通知本机弹窗已静默（%s）：%s", reason, title)
            results.append(("popup", f"silenced:{reason}"))
        else:
            # 优先右上角桌面弹窗；弹窗关闭/不可用/失败时回退系统 Toast
            popup_ok = False
            if s.get("desktop_popup", True) and callable(self.desktop_popup):
                try:
                    popup_ok = self.desktop_popup(
                        title, body, ctx.get("url", ""), event=event) is not False
                except Exception:
                    traceback.print_exc()
            if popup_ok:
                results.append(("popup", "ok"))
            elif s.get("toast"):
                results.append(("toast", self._toast(title, body)))
        if not local_only:
            for wh in s.get("webhooks") or []:
                if wh.get("enabled", True) and wh.get("url"):
                    results.append((f"webhook({wh.get('type', 'generic')})",
                                    self._webhook(wh, mon, event, title, body, duration_ms)))
            mail = s.get("email") or {}
            if mail.get("enabled") and mail.get("to"):
                results.append(("email", self._email(mail, ctx)))
        for name, res in results:
            if res != "ok" and not str(res).startswith("silenced:"):
                print(f"[daymark] 通知渠道 {name} 发送失败：{res}")
        if not local_only and event in ("down", "up", "todo", "countdown", "expiry", "auto"):
            lvl = "error" if event == "down" else ("warning" if event == "expiry" else "info")
            mid = mon.get("id") if isinstance(mon, dict) else None
            key = f"{event}:{mid or title}:{int(time.time() // 10)}"
            self.emit_alert(event, title, body, level=lvl, key=key)
        return results

    # ---------- 文案与上下文 ----------

    def _compose(self, mon: dict, event: str, message: str, duration_ms):
        name = mon.get("name") or mon.get("target") or "监控目标"
        if event == "test":
            return "日迹 测试通知", "这是一条测试通知。收到它说明该渠道配置正确。"
        if event == "todo":
            title = name if str(name).startswith("待办") else f"待办提醒：{name}"
            return title, (message or "到提醒时间了").strip()
        if event == "remind":
            return str(name), (message or "该记一笔了").strip()
        if event == "countdown":
            return f"倒数日：{name}", (message or "到日期了").strip()
        if event == "auto":
            return f"自动化任务「{name}」", (message or "跑完了").strip()
        if event == "down":
            return f"{name} 已宕机", (message or "检查失败").strip()
        if event == "expiry":
            return f"{name} 即将到期", (message or "证书或域名快到期了").strip()
        dur = fmt_duration(duration_ms)
        return f"{name} 已恢复", f"故障持续 {dur}；最近检查：{(message or '-').strip()}"

    def _build_context(self, mon: dict, event: str, message: str, duration_ms, title, body) -> dict:
        """聚合邮件模板所需的全部上下文。"""
        name = mon.get("name") or mon.get("target") or "监控目标"
        cfg = mon.get("config") or {}
        if event == "down":
            subject = f"【日迹 故障告警】{name} 已宕机"
        elif event == "up":
            subject = f"【日迹 已恢复】{name}（故障持续 {fmt_duration(duration_ms)}）"
        elif event == "expiry":
            subject = f"【日迹 到期提醒】{name}：{body}"
        elif event == "todo":
            subject = f"【日迹 待办提醒】{name}"
        elif event == "auto":
            subject = f"【日迹 自动化】{name}：{body}"
        elif event == "countdown":
            subject = f"【日迹 倒数日】{name}：{body}"
        elif event == "remind":
            subject = f"【日迹 提醒】{name}：{body}"
        elif event == "test":
            subject = "【日迹】测试通知 —— 邮件渠道工作正常"
        else:
            subject = f"【日迹 通知】{title}"
        now_ms = int(time.time() * 1000)
        recent, uptime24 = [], None
        mid = mon.get("id")
        if mid:
            try:
                recent = self.storage.recent_beats(mid, 10)
                uptime24 = self.storage.uptime_map(now_ms - 86_400_000).get(mid)
            except Exception as e:
                log.debug("取监控近期数据失败（邮件里省略该段）：%s", e)
        url = ""
        if self.dashboard_url:
            custom_url = str(mon.get("url") or "").strip() if isinstance(mon, dict) else ""
            if custom_url.startswith("#/"):
                url = f"{self.dashboard_url}/{custom_url}"
            elif event == "todo":
                url = f"{self.dashboard_url}/#/todo"
            elif event == "auto":
                url = f"{self.dashboard_url}/#/auto"
            elif event == "countdown":
                url = f"{self.dashboard_url}/#/countdown"
            elif mid and event != "test":
                url = f"{self.dashboard_url}/#/m/{mid}"
            else:
                url = self.dashboard_url
        return {
            "event": event, "mon": mon, "message": message,
            "title": title, "body": body, "subject": subject,
            "time_str": _fulltime(now_ms),
            "start_str": _fulltime(now_ms - (duration_ms or 0)) if event == "up" else _fulltime(now_ms),
            "duration_ms": duration_ms,
            "recent": recent, "uptime24": uptime24, "url": url,
            "interval": cfg.get("interval"), "retries": cfg.get("retries"),
        }

    # ---------- Windows Toast ----------

    def _toast(self, title: str, body: str) -> str:
        if os.name != "nt":
            return "仅 Windows 支持"
        xml = ('<toast><visual><binding template="ToastGeneric">'
               f'<text>{_xml_escape(title)}</text><text>{_xml_escape(body[:180])}</text>'
               '</binding></visual></toast>')
        script = (_TOAST_SCRIPT
                  .replace("__XML__", xml.replace("'", "''"))
                  .replace("__APPID__", _TOAST_APP_ID))
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, timeout=15, creationflags=0x08000000)
            if proc.returncode == 0:
                return "ok"
            err = (proc.stdout or proc.stderr or b"").decode("utf-8", "replace").strip()
            return f"失败：{err[:120]}" if err else f"失败（退出码 {proc.returncode}）"
        except FileNotFoundError:
            return "未找到 powershell"
        except Exception as e:
            return f"失败：{e}"

    # ---------- Webhook ----------

    def _webhook(self, wh: dict, mon: dict, event: str, title: str, body: str, duration_ms) -> str:
        text = f"{title}\n{body}"
        wtype = wh.get("type", "generic")
        if wtype == "dingtalk":
            payload = {"msgtype": "text", "text": {"content": text}}
        elif wtype == "feishu":
            payload = {"msg_type": "text", "content": {"text": text}}
        elif wtype == "wecom":
            payload = {"msgtype": "text", "text": {"content": text}}
        elif wtype == "discord":
            payload = {"content": text}
        elif wtype == "slack":
            payload = {"text": text}
        else:  # generic：发结构化 JSON，方便自建服务消费
            payload = {
                "title": title, "message": body, "event": event,
                "monitor": {"id": mon.get("id"), "name": mon.get("name"),
                            "type": mon.get("type"), "target": mon.get("target")},
                "duration_ms": duration_ms, "time": int(time.time() * 1000),
            }
        req = urllib.request.Request(
            wh["url"], data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                resp.read(4096)
            return "ok"
        except Exception as e:
            return f"失败：{e}"

    # ---------- 邮件 ----------

    def _email(self, mail: dict, ctx: dict) -> str:
        return self._smtp_send(mail, ctx["subject"],
                               self._email_plain(ctx), self._email_html(ctx))

    def send_custom(self, subject: str, text: str, html_body: str = "") -> str:
        """发送自定义邮件（日报/周报），复用 SMTP 配置。返回 'ok' 或失败原因。"""
        mail = self.settings().get("email") or {}
        if not (mail.get("enabled") and mail.get("to")):
            return "未启用邮件渠道"
        if not html_body:
            html_body = ('<pre style="font-family:system-ui,\'Microsoft YaHei\',sans-serif;'
                         'white-space:pre-wrap;">' + html.escape(text) + "</pre>")
        return self._smtp_send(mail, subject, text, html_body)

    def _smtp_send(self, mail: dict, subject: str, text: str, html: str) -> str:
        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = Header(subject, "utf-8")
            msg["From"] = mail.get("from") or mail.get("user") or "daymark"
            msg["To"] = mail["to"]
            msg.attach(MIMEText(text, "plain", "utf-8"))
            msg.attach(MIMEText(html, "html", "utf-8"))
            host = mail.get("host")
            if not host:
                return "失败：未配置 SMTP 服务器"
            port = int(mail.get("port") or 465)
            if mail.get("ssl", port == 465):
                server = smtplib.SMTP_SSL(host, port, timeout=15, context=ssl_mod.create_default_context())
            else:
                server = smtplib.SMTP(host, port, timeout=15)
                try:
                    server.starttls()
                except smtplib.SMTPException:
                    pass
            with server:
                if mail.get("user"):
                    server.login(mail["user"], mail.get("password") or "")
                server.sendmail(msg["From"], [x.strip() for x in mail["to"].split(",") if x.strip()],
                                msg.as_string())
            return "ok"
        except Exception as e:
            return f"失败：{e}"

    def _email_plain(self, ctx: dict) -> str:
        lines = [ctx["title"], "", ctx["body"], ""]
        if ctx["event"] in ("todo", "remind", "countdown"):
            lines += [f"提醒时间：{ctx['start_str']}", ""]
            if ctx["url"]:
                lines += [f"打开日迹：{ctx['url']}", ""]
            label = {"todo": "待办提醒", "remind": "桌面提醒", "countdown": "倒数日"}.get(ctx["event"], "提醒")
            lines.append(f"日迹 · {label} · {ctx['time_str']}")
            return "\n".join(lines)
        if ctx["event"] != "test":
            mon = ctx["mon"]
            lines += [
                f"监控目标：{mon.get('target', '-')}",
                f"发生时间：{ctx['start_str']}",
            ]
            if ctx["event"] == "up":
                lines.append(f"故障持续：{fmt_duration(ctx['duration_ms'])}")
            if ctx["uptime24"] is not None:
                lines.append(f"24h 在线率：{ctx['uptime24']:.2f}%")
            lines += ["", "最近检查记录："]
            for b in ctx["recent"]:
                result = {0: "失败", 1: "正常", 2: "缓慢"}.get(b["status"], "?")
                lat = "—" if b["status"] == 0 else f"{b['latency']:.0f}ms"
                lines.append(f"  {_hms(b['time'])}  {result}  {lat}  {(b['msg'] or '')[:40]}")
        if ctx["url"]:
            lines += ["", f"监控面板：{ctx['url']}"]
        lines += ["", f"日迹 · 服务监控 · {ctx['time_str']}"]
        return "\n".join(lines)

    def _email_html(self, ctx: dict) -> str:
        e = html.escape
        theme = {
            "down": {"color": "#c62828", "bg": "#fdf3f3", "border": "#f0d4d4",
                     "banner": "故障 · 服务不可用"},
            "up": {"color": "#1b7f4b", "bg": "#f1faf4", "border": "#cfe8d9",
                     "banner": "已恢复"},
            "todo": {"color": "#4a3fd0", "bg": "#f4f3fd", "border": "#dbd8f4",
                     "banner": "待办提醒"},
            "remind": {"color": "#0f766e", "bg": "#f0fdfa", "border": "#ccfbf1",
                       "banner": "提醒"},
            "countdown": {"color": "#b4691e", "bg": "#fdf7ef", "border": "#f0e2cc",
                          "banner": "倒数日提醒"},
            "test": {"color": "#1a56c4", "bg": "#f1f5fd", "border": "#d3e0f5",
                     "banner": "测试通知"},
        }.get(ctx["event"], {
            "color": "#1a56c4", "bg": "#f1f5fd", "border": "#d3e0f5",
            "banner": "通知",
        })
        mon = ctx["mon"]
        font = "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','Microsoft YaHei',sans-serif;"

        def detail_row(label, value, last=False):
            if value is None:
                return ""
            border = "" if last else "border-bottom:1px solid #f0f2f5;"
            return (f'<tr>'
                    f'<td style="padding:9px 16px;color:#86909c;font-size:13px;width:110px;'
                    f'{border}vertical-align:top;">{label}</td>'
                    f'<td style="padding:9px 16px;color:#1d2129;font-size:13px;'
                    f'{border}word-break:break-all;">{value}</td>'
                    f'</tr>')

        def section_title(text):
            return (f'<div style="font-size:13px;font-weight:600;color:#1d2129;'
                    f'margin:20px 0 8px;">{text}</div>')

        # 各类提醒统一的「概要区」：标题行 + 类型标签 + 正文，扁平底色不渐变
        badge = (f'<span style="display:inline-block;font-size:11px;font-weight:600;'
                 f'color:{theme["color"]};background:{theme["bg"]};'
                 f'border:1px solid {theme["border"]};border-radius:4px;'
                 f'padding:2px 8px;vertical-align:middle;margin-left:8px;'
                 f'letter-spacing:.02em;">{theme["banner"]}</span>')
        head_row = (f'<tr><td style="padding:20px 24px 0;">'
                    f'<div style="font-size:17px;font-weight:700;color:#1d2129;'
                    f'line-height:1.4;">{e(ctx["title"])}{badge}</div>'
                    f'<div style="font-size:13px;color:#4e5969;line-height:1.7;'
                    f'margin-top:8px;word-break:break-all;">{e(ctx["body"])}</div>'
                    f'</td></tr>')

        details = ""
        if ctx["event"] in ("todo", "countdown"):
            rows = detail_row("提醒时间", ctx["start_str"], last=True)
            details = (section_title("提醒详情")
                       + '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                         'style="border:1px solid #e8ecf4;border-radius:8px;background:#fff;'
                         'border-collapse:separate;">'
                         + rows + '</table>')
        elif ctx["event"] != "test":
            interval = ctx.get("interval")
            retries = ctx.get("retries")
            rows = (
                detail_row("监控目标", e(str(mon.get("target", "-"))))
                + detail_row("监控类型", e(str(mon.get("type", "-")).upper()))
                + detail_row("发生时间", ctx["start_str"])
                + (detail_row("故障持续", fmt_duration(ctx["duration_ms"])) if ctx["event"] == "up" else "")
                + (detail_row("24h 在线率", f"{ctx['uptime24']:.2f}%") if ctx["uptime24"] is not None else "")
                + detail_row("检查间隔", f"{interval} 秒" if interval else None)
                + detail_row("故障判定", f"连续失败 {retries} 次" if retries else None)
            )
            details = (section_title("详细信息")
                       + '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                         'style="border:1px solid #e8ecf4;border-radius:8px;background:#fff;'
                         'border-collapse:separate;">'
                         + rows + '</table>')

            beat_rows = ""
            for i, b in enumerate(ctx["recent"]):
                last = 'border-bottom:none;' if i == len(ctx["recent"]) - 1 else 'border-bottom:1px solid #f0f2f5;'
                if b["status"] == 0:
                    dot, result, lat = "#e5484d", "失败", "—"
                elif b["status"] == 2:
                    dot, result, lat = "#f59e0b", "缓慢", f"{b['latency']:.0f} ms"
                else:
                    dot, result, lat = "#16a34a", "正常", f"{b['latency']:.0f} ms"
                note = e((b["msg"] or "")[:46])
                beat_rows += (
                    '<tr>'
                    f'<td style="padding:7px 14px;font-size:12px;color:#86909c;{last}white-space:nowrap;">{_hms(b["time"])}</td>'
                    f'<td style="padding:7px 14px;font-size:12px;{last}white-space:nowrap;">'
                    f'<span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:{dot};margin-right:6px;vertical-align:middle;"></span>'
                    f'<span style="color:{dot};vertical-align:middle;">{result}</span></td>'
                    f'<td style="padding:7px 14px;font-size:12px;color:#1d2129;{last}white-space:nowrap;">{lat}</td>'
                    f'<td style="padding:7px 14px;font-size:12px;color:#86909c;{last};">{note}</td>'
                    '</tr>')
            if beat_rows:
                details += (
                    section_title("最近检查记录")
                    + '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                      'style="border:1px solid #e8ecf4;border-radius:8px;background:#fff;'
                      'border-collapse:separate;">'
                      '<tr style="background:#f7f8fa;">'
                      '<td style="padding:7px 14px;font-size:12px;color:#86909c;font-weight:600;">时间</td>'
                      '<td style="padding:7px 14px;font-size:12px;color:#86909c;font-weight:600;">结果</td>'
                      '<td style="padding:7px 14px;font-size:12px;color:#86909c;font-weight:600;">延迟</td>'
                      '<td style="padding:7px 14px;font-size:12px;color:#86909c;font-weight:600;">备注</td>'
                      '</tr>' + beat_rows + '</table>')

        button = ""
        if ctx["url"]:
            href = ctx["url"]
            label = {"todo": "打开待办", "countdown": "打开倒数日"}.get(
                ctx["event"], "打开监控面板")
            button = (f'<tr><td align="left" style="padding:20px 24px 4px;">'
                      f'<a href="{e(href)}" '
                      f'style="display:inline-block;background:{theme["color"]};color:#ffffff;'
                      f'text-decoration:none;padding:9px 20px;border-radius:6px;font-size:13px;'
                      f'font-weight:600;">{label}</a></td></tr>')

        # 头部：单色底（无渐变），左侧产品名右侧时间
        header = (f'<tr><td style="background:#1d2129;padding:14px 24px;">'
                  f'<span style="color:#ffffff;font-size:15px;font-weight:700;">日迹</span>'
                  f'<span style="color:#86909c;font-size:12px;margin-left:8px;">'
                  f'{"待办提醒" if ctx["event"] == "todo" else "倒数日提醒" if ctx["event"] == "countdown" else "服务监控"}</span>'
                  f'<span style="float:right;color:#86909c;font-size:12px;">{ctx["time_str"]}</span>'
                  f'</td></tr>')

        footer = (f'<tr><td style="padding:12px 24px;background:#f7f8fa;'
                  f'border-top:1px solid #e8ecf4;">'
                  f'<span style="color:#86909c;font-size:12px;">'
                  f'日迹 · 本地记录与监控</span></td></tr>')

        return f"""<!doctype html><html><body style="margin:0;padding:0;background:#f4f6f9;">
<div style="padding:24px 12px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
<table role="presentation" width="600" cellpadding="0" cellspacing="0"
       style="max-width:600px;width:100%;background:#ffffff;border:1px solid #e8ecf4;
              border-radius:10px;overflow:hidden;{font}">
  {header}
  {head_row}
  <tr><td style="padding:0 24px;">{details}</td></tr>
  {button}
  {footer}
</table>
</td></tr></table>
</div>
</body></html>"""
