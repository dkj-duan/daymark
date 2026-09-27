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
import html
import json
import os
import smtplib
import subprocess
import ssl as ssl_mod
import time
import traceback
import urllib.request
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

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

    def send_state(self, mon: dict, event: str, message: str, duration_ms=None):
        """监控/待办/提醒类通知分发。event: "down" | "up" | "todo" | "remind"。
        返回各渠道结果列表；异常时返回空列表（通知不该拖垮调用方）。"""
        try:
            return self.dispatch(mon, event, message, duration_ms)
        except Exception:
            traceback.print_exc()
            return []

    def dispatch(self, mon: dict, event: str, message: str, duration_ms=None) -> list:
        """向所有已启用渠道发送，返回 [(渠道名, 结果), ...]。"""
        s = self.settings()
        title, body = self._compose(mon, event, message, duration_ms)
        ctx = self._build_context(mon, event, message, duration_ms, title, body)
        results = []
        # 本机通知：优先右上角桌面弹窗；弹窗关闭/不可用/失败时回退系统 Toast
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
        for wh in s.get("webhooks") or []:
            if wh.get("enabled", True) and wh.get("url"):
                results.append((f"webhook({wh.get('type', 'generic')})",
                                self._webhook(wh, mon, event, title, body, duration_ms)))
        mail = s.get("email") or {}
        if mail.get("enabled") and mail.get("to"):
            results.append(("email", self._email(mail, ctx)))
        for name, res in results:
            if res != "ok":
                print(f"[vigil] 通知渠道 {name} 发送失败：{res}")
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
        if event == "down":
            return f"{name} 已宕机", (message or "检查失败").strip()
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
        elif event == "todo":
            subject = f"【日迹 待办提醒】{name}"
        else:
            subject = "【日迹】测试通知 —— 邮件渠道工作正常"
        now_ms = int(time.time() * 1000)
        recent, uptime24 = [], None
        mid = mon.get("id")
        if mid:
            try:
                recent = self.storage.recent_beats(mid, 10)
                uptime24 = self.storage.uptime_map(now_ms - 86_400_000).get(mid)
            except Exception:
                pass
        url = ""
        if self.dashboard_url:
            if event == "todo":
                url = f"{self.dashboard_url}/#/todo"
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
            msg["From"] = mail.get("from") or mail.get("user") or "vigil"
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
        if ctx["event"] == "todo":
            lines += [f"提醒时间：{ctx['start_str']}", ""]
            if ctx["url"]:
                lines += [f"打开待办：{ctx['url']}", ""]
            lines.append(f"—— 由 日迹 待办提醒自动发送 · {ctx['time_str']}")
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
        lines += ["", f"—— 由 日迹 监控自动发送 · {ctx['time_str']}"]
        return "\n".join(lines)

    def _email_html(self, ctx: dict) -> str:
        e = html.escape
        theme = {
            "down": {"color": "#dc2626", "bg": "#fef2f2", "border": "#fecaca",
                     "banner": "故障告警 · 服务不可用"},
            "up": {"color": "#16a34a", "bg": "#ecfdf5", "border": "#a7f3d0",
                   "banner": "服务已恢复"},
            "todo": {"color": "#7c3aed", "bg": "#f5f3ff", "border": "#ddd6fe",
                     "banner": "待办提醒"},
            "test": {"color": "#2563eb", "bg": "#eff6ff", "border": "#bfdbfe",
                     "banner": "测试通知"},
        }.get(ctx["event"], {
            "color": "#2563eb", "bg": "#eff6ff", "border": "#bfdbfe",
            "banner": "通知",
        })
        mon = ctx["mon"]
        font = "font-family:system-ui,'Segoe UI','Microsoft YaHei',sans-serif;"

        def detail_row(label, value):
            if value is None:
                return ""
            return (f'<tr>'
                    f'<td style="padding:7px 14px;color:#667085;font-size:13px;width:110px;'
                    f'border-bottom:1px solid #f0f3f7;">{label}</td>'
                    f'<td style="padding:7px 14px;color:#17212b;font-size:13px;'
                    f'border-bottom:1px solid #f0f3f7;word-break:break-all;">{value}</td>'
                    f'</tr>')

        details = ""
        if ctx["event"] == "todo":
            details = (
                '<div style="font-size:13px;font-weight:700;color:#17212b;margin:0 0 8px;">提醒信息</div>'
                '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                'style="border:1px solid #e7ebf1;border-radius:8px;background:#ffffff;">'
                + detail_row("提醒时间", ctx["start_str"])
                + '</table>')
        elif ctx["event"] != "test":
            interval = ctx.get("interval")
            retries = ctx.get("retries")
            details = (
                '<div style="font-size:13px;font-weight:700;color:#17212b;margin:0 0 8px;">详细信息</div>'
                '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                'style="border:1px solid #e7ebf1;border-radius:8px;background:#ffffff;">'
                + detail_row("监控目标", e(str(mon.get("target", "-"))))
                + detail_row("监控类型", e(str(mon.get("type", "-")).upper()))
                + detail_row("发生时间", ctx["start_str"])
                + (detail_row("故障持续", fmt_duration(ctx["duration_ms"])) if ctx["event"] == "up" else "")
                + (detail_row("24h 在线率", f"{ctx['uptime24']:.2f}%") if ctx["uptime24"] is not None else "")
                + detail_row("检查间隔", f"{interval} 秒" if interval else None)
                + detail_row("故障判定", f"连续失败 {retries} 次" if retries else None)
                + '</table>')

            beat_rows = ""
            for b in ctx["recent"]:
                if b["status"] == 0:
                    dot, result, lat = "#dc2626", "失败", "—"
                elif b["status"] == 2:
                    dot, result, lat = "#d97706", "缓慢", f"{b['latency']:.0f} ms"
                else:
                    dot, result, lat = "#16a34a", "正常", f"{b['latency']:.0f} ms"
                note = e((b["msg"] or "")[:46])
                beat_rows += (
                    '<tr>'
                    f'<td style="padding:6px 12px;font-size:12px;color:#667085;border-bottom:1px solid #f0f3f7;white-space:nowrap;">{_hms(b["time"])}</td>'
                    f'<td style="padding:6px 12px;font-size:12px;border-bottom:1px solid #f0f3f7;white-space:nowrap;">'
                    f'<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:{dot};margin-right:6px;"></span>'
                    f'<span style="color:{dot};">{result}</span></td>'
                    f'<td style="padding:6px 12px;font-size:12px;color:#17212b;border-bottom:1px solid #f0f3f7;white-space:nowrap;">{lat}</td>'
                    f'<td style="padding:6px 12px;font-size:12px;color:#98a2b3;border-bottom:1px solid #f0f3f7;">{note}</td>'
                    '</tr>')
            if beat_rows:
                details += (
                    '<div style="font-size:13px;font-weight:700;color:#17212b;margin:18px 0 8px;">最近检查记录</div>'
                    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                    'style="border:1px solid #e7ebf1;border-radius:8px;background:#ffffff;">'
                    '<tr style="background:#f8fafc;">'
                    '<td style="padding:6px 12px;font-size:12px;color:#98a2b3;">时间</td>'
                    '<td style="padding:6px 12px;font-size:12px;color:#98a2b3;">结果</td>'
                    '<td style="padding:6px 12px;font-size:12px;color:#98a2b3;">延迟</td>'
                    '<td style="padding:6px 12px;font-size:12px;color:#98a2b3;">备注</td>'
                    '</tr>' + beat_rows + '</table>')

        button = ""
        if ctx["url"]:
            href = ctx["url"]
            label = "打开待办" if ctx["event"] == "todo" else "打开监控面板"
            accent = theme["color"] if ctx["event"] == "todo" else "#2563eb"
            button = (f'<a href="{e(href)}" '
                      f'style="display:inline-block;background:{accent};color:#ffffff;text-decoration:none;'
                      f'padding:10px 32px;border-radius:8px;font-size:14px;font-weight:600;">{label}</a>')

        brand = "日迹 · 待办提醒" if ctx["event"] == "todo" else "日迹 · 服务监控"
        brand_sub = "本地待办" if ctx["event"] == "todo" else "本地服务监控"
        brand_style = (
            "background:#7c3aed;background-image:linear-gradient(135deg,#a78bfa,#7c3aed);"
            if ctx["event"] == "todo"
            else "background:#2563eb;background-image:linear-gradient(135deg,#0ea5e9,#6366f1);"
        )
        return f"""<!doctype html><html><body style="margin:0;padding:0;background:#f4f6f9;">
<div style="margin:0;padding:24px 12px;background:#f4f6f9;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
<table role="presentation" width="600" cellpadding="0" cellspacing="0"
       style="max-width:600px;width:100%;background:#ffffff;border:1px solid #e7ebf1;border-radius:12px;overflow:hidden;{font}">
  <tr><td style="{brand_style}padding:14px 24px;">
    <span style="color:#ffffff;font-size:16px;font-weight:700;">{brand}</span>
    <span style="color:rgba(255,255,255,.75);font-size:12px;">&nbsp;&nbsp;{brand_sub}</span>
  </td></tr>
  <tr><td style="padding:22px 24px 0;">
    <div style="background:{theme['bg']};border:1px solid {theme['border']};border-left:4px solid {theme['color']};
                border-radius:10px;padding:16px 20px;">
      <div style="color:{theme['color']};font-size:20px;font-weight:700;">{e(ctx['title'])}</div>
      <div style="color:{theme['color']};font-size:12px;margin-top:3px;letter-spacing:1px;">{theme['banner']}</div>
    </div>
  </td></tr>
  <tr><td style="padding:14px 24px 0;">
    <div style="background:#f8fafc;border:1px solid #e7ebf1;border-radius:8px;padding:10px 14px;
                font-size:13px;color:#17212b;word-break:break-all;line-height:1.6;">{e(ctx['body'])}</div>
  </td></tr>
  <tr><td style="padding:18px 24px 0;">{details}</td></tr>
  <tr><td style="padding:24px;" align="center">{button}</td></tr>
  <tr><td style="padding:12px 24px;background:#f8fafc;border-top:1px solid #e7ebf1;text-align:center;">
    <span style="color:#98a2b3;font-size:12px;">此邮件由 {'日迹 待办提醒' if ctx['event']=='todo' else '日迹 服务监控'}自动发送 · {ctx['time_str']}</span>
  </td></tr>
</table>
</td></tr></table>
</div>
</body></html>"""
