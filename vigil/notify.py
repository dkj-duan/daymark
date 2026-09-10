"""通知渠道：Windows Toast（PowerShell）、Webhook（钉钉/飞书/企业微信/Discord/Slack/通用）、SMTP 邮件。

设置存放在 storage 的 "notify" 键下：
{
  "toast": true,
  "webhooks": [{"type": "dingtalk", "url": "https://...", "enabled": true}],
  "email": {"enabled": false, "host": "...", "port": 465, "ssl": true,
            "user": "...", "password": "...", "from": "...", "to": "a@x.com,b@x.com"}
}

所有发送动作失败都不会抛异常（通知不该拖垮监控本身），只记录结果。
"""
import json
import os
import smtplib
import subprocess
import ssl as ssl_mod
import time
import traceback
import urllib.request
from email.header import Header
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


def _xml_escape(s: str) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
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


class Notifier:
    def __init__(self, storage):
        self.storage = storage

    # ---------- 对外入口 ----------

    def settings(self) -> dict:
        value = self.storage.get_setting("notify", {})
        return value if isinstance(value, dict) else {}

    def send_state(self, mon: dict, event: str, message: str, duration_ms=None):
        """监控状态变化时分发通知。event: "down" | "up"。"""
        try:
            self.dispatch(mon, event, message, duration_ms)
        except Exception:
            traceback.print_exc()

    def dispatch(self, mon: dict, event: str, message: str, duration_ms=None) -> list:
        """向所有已启用渠道发送，返回 [(渠道名, 结果), ...]。"""
        s = self.settings()
        title, body = self._compose(mon, event, message, duration_ms)
        results = []
        if s.get("toast"):
            results.append(("toast", self._toast(title, body)))
        for wh in s.get("webhooks") or []:
            if wh.get("enabled", True) and wh.get("url"):
                results.append((f"webhook({wh.get('type', 'generic')})",
                                self._webhook(wh, mon, event, title, body, duration_ms)))
        mail = s.get("email") or {}
        if mail.get("enabled") and mail.get("to"):
            results.append(("email", self._email(mail, title, body)))
        for name, res in results:
            if res != "ok":
                print(f"[vigil] 通知渠道 {name} 发送失败：{res}")
        return results

    # ---------- 文案 ----------

    def _compose(self, mon: dict, event: str, message: str, duration_ms):
        name = mon.get("name") or mon.get("target") or "监控目标"
        if event == "down":
            return f"{name} 已宕机", (message or "检查失败").strip()
        dur = fmt_duration(duration_ms)
        return f"{name} 已恢复", f"故障持续 {dur}；最近检查：{(message or '-').strip()}"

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

    def _email(self, mail: dict, title: str, body: str) -> str:
        try:
            msg = MIMEText(body, "plain", "utf-8")
            msg["Subject"] = Header(title, "utf-8")
            msg["From"] = mail.get("from") or mail.get("user") or "vigil"
            msg["To"] = mail["to"]
            host = mail.get("host")
            if not host:
                return "失败：未配置 SMTP 服务器"
            port = int(mail.get("port") or 465)
            if mail.get("ssl", port == 465):
                server = smtplib.SMTP_SSL(host, port, timeout=10, context=ssl_mod.create_default_context())
            else:
                server = smtplib.SMTP(host, port, timeout=10)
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
