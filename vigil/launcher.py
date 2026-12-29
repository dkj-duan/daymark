"""全局启动器（uTools 式）：聚合搜索 + 动作执行。

quick 热键小窗升级而来。四个结果源：
1. 内置动作：页面导航 / 新建待办 / 速记 / 屏幕记忆暂停恢复……（静态表）；
2. 本机应用：开始菜单 + 桌面的 .lnk 快捷方式（TTL 缓存，纯标准库扫描）；
3. 日迹内容：待办 / 笔记 / 日报 / 开发日志 / 报告 / Git 项目 / 剪贴板 / 文件库，
   查询口径与主应用全局搜索一致（storage 直读）；
4. 自动化任务：输入命中任务名称 / 需求描述 / 节点标题时，直接给出「运行」入口。

执行分发 execute() 只认白名单 kind，动作路由到对应域；页面类结果返回
navigate href，由调用方（桌面桥 / API）负责把主窗口唤起并跳转。

剪贴板/粘贴/拖入的内容识别（JSON、图片、任意文件、CSV、代码、URL）在
launcher_content.py；那里的动作以 kind=content-open 回到本文件 execute。
"""
from __future__ import annotations

import datetime
import os
import re
import subprocess
import threading
import time
import urllib.parse

from . import pinyin_text, report_period

log = __import__("logging").getLogger("vigil.launcher")

SCAN_TTL_SEC = 600          # 开始菜单/桌面扫描缓存
APP_RESULT_MAX = 8

# ---------- 本机应用 ----------


def app_roots() -> list:
    """快捷方式扫描根：用户/公共开始菜单 + 桌面。不存在与非法路径自动跳过。"""
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    programdata = os.environ.get("ProgramData") or os.path.join(
        os.path.splitdrive(appdata)[0] or "C:", "ProgramData")
    return [
        os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs"),
        os.path.join(programdata, "Microsoft", "Windows", "Start Menu", "Programs"),
        os.path.join(os.path.expanduser("~"), "Desktop"),
    ]


_apps_cache: dict = {"at": 0.0, "items": []}
_apps_lock = threading.Lock()


def _clean_shortcut_name(stem: str) -> str:
    name = stem.strip()
    for suffix in (" - 快捷方式", " - Shortcut", " — 快捷方式"):
        if name.endswith(suffix):
            name = name[: -len(suffix)].strip()
    return name


# 词边界：空格/分隔符 + ASCII 驼峰（VisualStudioCode → Visual Studio Code）
_WORD_SPLIT = re.compile(r"[\s\-_\.]+|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def _initials(name: str) -> str:
    """词首字母缩写：'Visual Studio Code' → 'vsc'（供 _score 缩写匹配）。

    只保留纯 ASCII 字母数字结果；中文名等无缩写语义的返回 ''。
    """
    out = []
    for part in _WORD_SPLIT.split(name or ""):
        if part:
            out.append(part[0])
    s = "".join(out).lower()
    return s if s.isascii() and s.isalnum() else ""


def scan_apps(roots=None, force=False) -> list:
    """扫描快捷方式 → [{name, path}]，同名去重（先扫到的优先：用户目录在前）。
    roots 可注入（测试用）；生产用 app_roots()。"""
    with _apps_lock:
        if not force and _apps_cache["items"] and \
                time.time() - _apps_cache["at"] < SCAN_TTL_SEC:
            return _apps_cache["items"]
    roots = roots if roots is not None else app_roots()
    seen: dict = {}
    for root in roots:
        try:
            for dirpath, _dirs, names in os.walk(root):
                for name in names:
                    if not name.lower().endswith(".lnk"):
                        continue
                    stem = _clean_shortcut_name(os.path.splitext(name)[0])
                    if not stem:
                        continue
                    key = stem.lower()
                    if key in seen:
                        continue
                    py_initials, pinyin = pinyin_text.pinyin_forms(stem)
                    seen[key] = {"name": stem, "path": os.path.join(dirpath, name),
                                 "initials": _initials(stem),
                                 "pinyin": pinyin, "pinyin_initials": py_initials}
        except OSError:
            continue
    items = sorted(seen.values(), key=lambda a: a["name"].lower())
    with _apps_lock:
        _apps_cache["at"] = time.time()
        _apps_cache["items"] = items
    return items


def _score(name: str, q: str, initials: str = "",
           pinyin: str = "", pinyin_initials: str = ""):
    """简单匹配评分：前缀 > 词首 > 子串 > 英文缩写 > 拼音；不命中返回 None。小写比较。

    缩写档要求 q 纯 ASCII 字母数字且 ≥2 位（单字母子串已能命中，缩写太泛）；
    拼音档同口径（单字母会把所有中文应用刷进结果），全拼前缀 4 / 全拼子串 5 /
    拼音首字母 6——「微信」输入 wx 或 weixin 都能中，但真实名称命中永远更靠前。
    """
    n, k = name.lower(), q.lower()
    if not k:
        return 0
    if n.startswith(k):
        return 0
    idx = n.find(k)
    if idx >= 0:
        # 词首匹配（前面是分隔符或驼峰）略优于普通子串
        word_start = idx == 0 or not (n[idx - 1].isalnum())
        return 1 if word_start else 2
    if initials and len(k) >= 2 and k.isascii() and k.isalnum() \
            and initials.startswith(k):
        return 3
    if pinyin and len(k) >= 2 and k.isascii() and k.isalnum():
        if pinyin.startswith(k):
            return 4
        if k in pinyin:
            return 5
        if pinyin_initials and pinyin_initials.startswith(k):
            return 6
    return None


def search_apps(q: str, limit: int = APP_RESULT_MAX) -> list:
    hits = []
    for app in scan_apps():
        s = _score(app["name"], q, app.get("initials") or "",
                   app.get("pinyin") or "", app.get("pinyin_initials") or "")
        if s is None:
            continue
        hits.append((s, app["name"], app))
    hits.sort(key=lambda t: (t[0], t[1]))
    return [a for _s, _n, a in hits[:max(1, int(limit or APP_RESULT_MAX))]]


def safe_open_app(path: str) -> dict:
    """启动快捷方式。只放行扫描根之内、真实存在的 .lnk/.exe——
    启动器是本地免鉴权能力，不能变成「任意路径执行」。

    以 DETACHED + BREAKAWAY 方式启动：拉起的应用与日迹进程完全脱钩
    （打包器的作业对象、控制台、退出清理都不再连带它们），日迹退出/
    重启后应用照常运行——启动器只负责「打开」，不管理后续状态。"""
    p = str(path or "").strip()
    if not p:
        return {"ok": False, "error": "路径为空"}
    real = os.path.realpath(p)
    ext = os.path.splitext(real)[1].lower()
    if ext not in (".lnk", ".exe"):
        return {"ok": False, "error": "只支持快捷方式或可执行文件"}
    if not os.path.isfile(real):
        return {"ok": False, "error": "文件不存在或已被移动"}
    for root in app_roots():
        try:
            r = os.path.realpath(root)
            if not real.startswith(r + os.sep):
                continue
            # DETACHED_PROCESS 脱离控制台；BREAKAWAY 脱离作业对象
            # （PyInstaller onefile 的作业会随日迹退出杀掉子进程，必须脱离）。
            # .lnk 经 cmd start 解析（cmd 立即退出，目标成孤儿存活）。
            flags = (subprocess.DETACHED_PROCESS
                     | subprocess.CREATE_NEW_PROCESS_GROUP
                     | subprocess.CREATE_BREAKAWAY_FROM_JOB)
            try:
                if ext == ".exe":
                    subprocess.Popen([real], creationflags=flags, close_fds=True)
                else:
                    subprocess.Popen(["cmd.exe", "/c", "start", "", real],
                                     creationflags=flags, close_fds=True)
                return {"ok": True, "path": real}
            except OSError:
                # 作业对象禁止脱离等场景：回退 shell 启动（旧行为）
                os.startfile(real)  # noqa: S606
                return {"ok": True, "path": real, "fallback": True}
        except OSError as e:
            return {"ok": False, "error": f"启动失败：{e}"}
    return {"ok": False, "error": "路径不在开始菜单或桌面范围内"}


# ---------- 内置动作 ----------

ACTIONS = [
    {"id": "act-home", "kind": "page", "title": "打开首页", "sub": "工作台",
     "href": "#/"},
    {"id": "act-history-qa", "kind": "page", "title": "向你的历史提问", "sub": "AI 检索笔记、开发日志、周期报告与收件箱并附来源引用",
     "href": "#/?ask=1"},
    {"id": "act-devtools", "kind": "page", "title": "打开开发者离线工具台", "sub": "编解码 / JWT / 正则 / Cron / 哈希 / UUID / 色值",
     "href": "#/devtools"},
    {"id": "act-project-workspace", "kind": "page", "title": "打开项目视图", "sub": "项目提交、关联待办和笔记",
     "href": "#/git?view=project"},
    {"id": "act-closeout", "kind": "page", "title": "今日收尾", "sub": "整理今天的素材并保存日报",
     "href": "#/?closeout=1"},
    {"id": "act-records", "kind": "page", "title": "打开记录", "sub": "日报 / 开发日志",
     "href": "#/records"},
    {"id": "act-reports", "kind": "page", "title": "打开报告", "sub": "周报 / 月报 / 季报 / 年报 · 生成与归档",
     "href": "#/reports"},
    {"id": "act-notes", "kind": "page", "title": "打开笔记", "sub": "图文记录 · 跨设备同步",
     "href": "#/notes"},
    {"id": "go-inbox", "kind": "page", "title": "统一收件箱", "sub": "整理截图、剪贴板与速记",
     "href": "#/inbox"},
    {"id": "go-media-tasks", "kind": "page", "title": "后台任务中心", "sub": "音频、视频与 PDF 的进度和结果",
     "href": "#/media-tasks"},
    {"id": "act-todo", "kind": "page", "title": "打开待办", "sub": "任务管理",
     "href": "#/todo"},
    {"id": "act-clipboard", "kind": "page", "title": "打开剪贴板", "sub": "历史与置顶",
     "href": "#/clipboard"},
    {"id": "act-memory", "kind": "page", "title": "打开屏幕记忆", "sub": "搜索看过的画面 · 时间分布",
     "href": "#/memory"},
    {"id": "act-toolbox", "kind": "page", "title": "打开工具箱", "sub": "截图 / 图片 / 视频 / 对比 …",
     "href": "#/toolbox"},
    {"id": "act-git", "kind": "page", "title": "打开 Git 项目", "sub": "提交记录与项目看板",
     "href": "#/git"},
    {"id": "act-sites", "kind": "page", "title": "打开网站监听", "sub": "服务状态",
     "href": "#/sites"},
    {"id": "act-ssh", "kind": "page", "title": "打开 SSH 终端", "sub": "多标签远程终端 · SFTP · 端口转发",
     "href": "#/ssh"},
    {"id": "act-images", "kind": "page", "title": "打开图片处理", "sub": "压缩 / 转格式 / 水印 / AI 增强",
     "href": "#/images"},
    {"id": "act-videos", "kind": "page", "title": "打开视频处理", "sub": "压缩 / 裁剪 / GIF / 音频提取",
     "href": "#/videos"},
    {"id": "act-compare", "kind": "page", "title": "打开内容对比", "sub": "文本与文档 / 图片差异",
     "href": "#/compare"},
    {"id": "act-ports", "kind": "page", "title": "打开端口监听", "sub": "端口占用排查",
     "href": "#/ports"},
    {"id": "act-proxy", "kind": "page", "title": "打开网络抓包", "sub": "HTTP/HTTPS/WS 抓包 · Mock / 改写 / 断点 / 重放",
     "href": "#/proxy"},
    {"id": "act-upload", "kind": "page", "title": "打开文件上传", "sub": "文件库 · OSS 直传 · 分享链接",
     "href": "#/upload"},
    {"id": "act-files", "kind": "page", "title": "打开文件管理", "sub": "浏览 / 预览 / 整理本地文件",
     "href": "#/files"},
    {"id": "act-screenshot", "kind": "page", "title": "打开截图 OCR", "sub": "框选 / 识字 / 钉桌面",
     "href": "#/screenshot"},
    {"id": "act-record", "kind": "page", "title": "打开屏幕录制", "sub": "全屏 / 窗口 / 区域",
     "href": "#/record"},
    {"id": "act-pdf2cad", "kind": "page", "title": "打开 PDF 转 CAD", "sub": "矢量图纸 → 可编辑 DXF",
     "href": "#/pdf2cad"},
    {"id": "act-pdftools", "kind": "page", "title": "打开 PDF 工具集", "sub": "合并 / 拆分 / 压缩 / 提取文字",
     "href": "#/pdftools"},
    {"id": "act-audio", "kind": "page", "title": "打开音频处理", "sub": "剪辑 / 转换 / 合并 / 分离 / 降噪",
     "href": "#/audio"},
    {"id": "act-qr", "kind": "page", "title": "打开二维码", "sub": "生成 / 识别，全程本地处理",
     "href": "#/qr"},
    {"id": "act-decision", "kind": "page", "title": "打开决策器", "sub": "抛硬币 / 掷骰子 / 转盘",
     "href": "#/decision"},
    {"id": "act-countdown", "kind": "page", "title": "打开倒数日", "sub": "纪念日 / 倒数日 · 封面与提醒",
     "href": "#/countdown"},
    {"id": "act-life", "kind": "page", "title": "打开人生进度", "sub": "一年一格 · 今天 / 本周 / 本月 / 本年",
     "href": "#/life"},
    {"id": "act-json", "kind": "page", "title": "打开 JSON 处理", "sub": "格式化 · 查询 · 转换 · 结构对比，全程本地",
     "href": "#/json"},
    {"id": "act-passwords", "kind": "page", "title": "打开密码管理",
     "sub": "主密码解锁 · AES-256-GCM 本地加密", "href": "#/passwords"},
    {"id": "act-mshare", "kind": "page", "title": "打开手机传文件", "sub": "扫码局域网直传，不经云端",
     "href": "#/mshare"},
    {"id": "act-lan", "kind": "page", "title": "打开局域网传输", "sub": "配对码互认 · 电脑之间直传文件",
     "href": "#/lan"},
    {"id": "act-ip", "kind": "page", "title": "打开 IP 工具", "sub": "内网 / 公网 / 延迟 / DNS 出口",
     "href": "#/ip"},
    {"id": "act-trending", "kind": "page", "title": "打开 GitHub 热榜", "sub": "新贵榜 / 总榜 · AI 总结",
     "href": "#/trending"},
    {"id": "act-auto", "kind": "page", "title": "打开自动化任务", "sub": "一句话编排节点图 · 定时执行 · 逐节点留痕",
     "href": "#/auto"},
    {"id": "act-refine", "kind": "page", "title": "报告 AI 精修", "sub": "压缩 / 补成果 / 拆结构",
     "href": "#/reports?refine=1"},
    {"id": "act-todo-new", "kind": "todo-new", "title": "新建待办",
     "sub": "跳到待办并打开表单", "href": "#/todo?new=1"},
    {"id": "act-quick-form", "kind": "form", "title": "速记工作内容",
     "sub": "标题 + 正文 + 标签的完整表单", "href": ""},
    {"id": "act-memory-toggle", "kind": "memory-toggle", "title": "暂停 / 恢复屏幕记忆",
     "sub": "一键切换后台采集", "href": ""},
    {"id": "act-settings", "kind": "page", "title": "打开设置", "sub": "热键 / 通知 / 数据",
     "href": "#/settings"},
    {"id": "act-about", "kind": "page", "title": "打开关于", "sub": "版本与开源信息",
     "href": "#/about"},
    {"id": "act-changelog", "kind": "page", "title": "打开更新日志",
     "sub": "从第一个版本到现在的功能与修复", "href": "#/changelog"},
]

_KIND_LABEL = {
    "page": "页面", "app": "应用", "todo": "待办", "note": "笔记",
    "entry": "日报", "devlog": "开发日志", "report": "报告", "project": "Git 项目",
    "clip": "剪贴板", "file": "文件库", "local-file": "本机文件",
    "inbox": "收件箱", "ssh": "SSH", "countdown": "倒数日",
    "password": "密码库", "password-copy": "复制密码", "password-totp": "复制动态码",
    "quick-save": "速记", "todo-new": "待办",
    "form": "速记", "memory-toggle": "屏幕记忆",
    "monitor": "监听", "port": "端口", "app-rescan": "扫描", "trending": "热榜",
    "auto-run": "自动化",
}


def _default_todo_due(now: datetime.datetime | None = None):
    """启动器新建待办的默认截止（产品口径，别当 bug 改）：
    今天 18:00，过了 18:00 顺延明天；提醒 = 截止前 2 小时。
    返回 (due_ms, remind_ms)。提醒时间已过也照发——调度器扫 remind_at<=now
    会立即触发（30 秒一轮），语义是「马上截止」。"""
    now = now or datetime.datetime.now()
    due = now.replace(hour=18, minute=0, second=0, microsecond=0)
    if due <= now:
        due += datetime.timedelta(days=1)
    remind = due - datetime.timedelta(hours=2)
    return int(due.timestamp() * 1000), int(remind.timestamp() * 1000)


def kind_label(kind: str) -> str:
    return _KIND_LABEL.get(kind, kind)


# 记 MRU 的执行类动作：页面直达（可回放）；速记/待办内容一次一义不记
_MRU_KINDS = ("page", "todo-new", "monitor", "app")

# 空查询尾部固定一条「重新扫描」：新装应用不用等 10 分钟缓存过期
_RESCAN = {"id": "act-rescan", "kind": "app-rescan",
           "title": "重新扫描本机应用",
           "sub": "新装的应用默认要等 10 分钟缓存过期，这里立即生效", "href": ""}


def _touch_usage(storage, kind: str, key: str, title: str) -> None:
    """记一次使用；记录失败只打 debug，绝不影响「打开」本身。"""
    try:
        storage.touch_launcher_usage(kind, key, title)
    except Exception:   # noqa: BLE001
        log.debug("启动器使用记录失败（忽略）", exc_info=True)


def _mru_item(u: dict):
    """usage 行 → 可回放的结果项；识别不了返回 None。"""
    kind = str(u.get("kind") or "")
    key = str(u.get("key") or "")
    if not key:
        return None
    if kind == "app":
        return {"id": f"app-{key}", "kind": "app",
                "title": u.get("title") or os.path.basename(key),
                "sub": "启动本机应用 · 最近使用", "href": "", "path": key}
    if kind == "page":
        for a in ACTIONS:                      # 优先回内置动作（拿到完整 sub/图标语义）
            if a.get("href") == key:
                return dict(a)
    title = u.get("title") or ""
    if not title:
        return None
    return {"id": f"mru-{kind}-{key}", "kind": kind, "title": title,
            "sub": "最近使用", "href": key}


# ---------- 聚合搜索 ----------

def _clip1(text, limit: int = 60) -> str:
    s = " ".join(str(text or "").split())
    return s[:limit] + ("…" if len(s) > limit else "")


# ---------- 自动化任务匹配 ----------

AUTO_RESULT_MAX = 3
_AUTO_STATUS = {"ok": "成功", "failed": "失败", "running": "执行中",
                "skipped": "已跳过"}
_AUTO_WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def _auto_int(value, default: int = 0) -> int:
    """任务配置来自历史库，展示层不能因为一个坏数字把整次搜索打挂。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


_EVENT_LABELS = {
    "monitor.down": "站点故障",
    "monitor.up": "站点恢复",
    "monitor.expiry": "证书/域名临期",
    "inbox.created": "收件箱新条目",
    "git.commit": "Git 新提交",
    "github.watch": "GitHub 新动态",
}


def _auto_schedule_text(schedule) -> str:
    src = schedule if isinstance(schedule, dict) else {}
    kind = str(src.get("kind") or "daily")
    if kind == "event":
        ev = str(src.get("event") or "")
        return f"事件：{_EVENT_LABELS.get(ev, ev or '未知')}"
    if kind == "chain":
        return "链式触发"
    if kind == "interval":
        return f"每 {_auto_int(src.get('hours'), 24)} 小时"
    time_text = str(src.get("time") or "09:00")
    if kind == "weekly":
        day = _auto_int(src.get("day")) % 7
        return f"每周{_AUTO_WEEKDAYS[day]} {time_text}"
    return f"每天 {time_text}"


def _auto_status_text(task) -> str:
    last_run = _auto_int(task.get("last_run"))
    if not last_run:
        return "未运行过"
    try:
        when = datetime.datetime.fromtimestamp(last_run / 1000).strftime("%m-%d %H:%M")
    except (OSError, OverflowError, ValueError):
        return "上次运行时间未知"
    status = _AUTO_STATUS.get(str(task.get("last_status") or ""), "运行")
    return f"上次{status} {when}"


def _auto_item(task) -> dict:
    """任务行 → 启动器结果。标题动词化，用户一眼看出「回车会执行」。"""
    task_id = _auto_int(task.get("id"))
    name = str(task.get("name") or f"任务 {task_id}")
    bits = ["自动化", _auto_schedule_text(task.get("schedule")),
            _auto_status_text(task)]
    if not task.get("enabled"):
        bits.insert(1, "已停用 · 手动仍可执行")
    return {
        "id": f"auto-{task_id}",
        "kind": "auto-run",
        "title": f"运行自动化：{name}",
        "sub": " · ".join(bits),
        "task_id": task_id,
        "href": "",
    }


def _auto_haystack(task) -> tuple[str, str, str]:
    name = str(task.get("name") or "").lower()
    goal = str(task.get("goal") or "").lower()
    graph = task.get("graph") if isinstance(task.get("graph"), dict) else {}
    nodes = graph.get("nodes") if isinstance(graph.get("nodes"), list) else []
    titles = " ".join(str(n.get("title") or "") for n in nodes
                      if isinstance(n, dict)).lower()
    return name, goal, titles


def _auto_match_score(name: str, goal: str, titles: str,
                      raw: str, tokens: list[str]):
    """0 名称全等 / 1 名称前缀 / 2 名称子串 / 3 需求 / 4 节点标题。"""
    if name == raw:
        return 0
    if name.startswith(raw):
        return 1
    if raw in name:
        return 2
    best = 5
    for token in tokens:
        if token in name:
            best = min(best, 1 if name.startswith(token) else 2)
        elif token in goal:
            best = min(best, 3)
        elif token in titles:
            best = min(best, 4)
    return best if best < 5 else None


def search_auto_tasks(storage, q: str, limit: int = AUTO_RESULT_MAX) -> list:
    """按名称 / 需求描述 / 节点标题匹配自动化任务。

    多个空格分隔的词要求全部出现（可以分散在三个字段里）；单字符只认
    名称前缀，否则 goal 里随便带这个字的任务会把列表刷满。
    """
    raw = " ".join(str(q or "").split()).lower()
    if not raw:
        return []
    tokens = raw.split(" ")
    try:
        tasks = storage.list_auto_tasks()
    except Exception:   # noqa: BLE001 - 匹配是可选源，失败不能拖垮启动器搜索
        log.debug("启动器自动化任务读取失败（跳过）", exc_info=True)
        return []
    hits = []
    for task in tasks:
        name, goal, titles = _auto_haystack(task)
        if len(raw) < 2:
            if not name.startswith(raw):
                continue
        elif not all(t in f"{name} {goal} {titles}" for t in tokens):
            continue
        score = _auto_match_score(name, goal, titles, raw, tokens)
        if score is None:
            continue
        hits.append((score, -_auto_int(task.get("last_run")),
                     -_auto_int(task.get("id")), task))
    hits.sort(key=lambda row: row[:3])
    cap = max(1, int(limit or AUTO_RESULT_MAX))
    return [_auto_item(task) for _score, _last_run, _task_id, task in hits[:cap]]


def build_results(storage, q: str, limit: int = 18) -> list:
    """启动器结果列表（顺序即默认优先级）：
    q 为空 → 只回内置动作；有词 → 自由文本动作 + 应用 + 内容各取若干。"""
    q = (q or "").strip()
    out = []

    def hit(a) -> bool:
        k = q.lower()
        return (not k) or k in a["title"].lower() or k in (a.get("sub") or "").lower()

    if not q:
        # 空查询：最近用过的置顶（最多 5 条，去掉与后面重复的页面动作），
        # 再铺全部页面动作（路由表里的每个页面都能从这里直达，列表可滚动），
        # 尾部固定「重新扫描本机应用」
        out, used_hrefs = [], set()
        try:
            for u in storage.recent_launcher_usage(5):
                it = _mru_item(u)
                if it:
                    out.append(it)
                    if it.get("href"):
                        used_hrefs.add(it["href"])
        except Exception:   # noqa: BLE001
            log.debug("启动器 MRU 读取失败（跳过）", exc_info=True)
        out += [dict(a) for a in ACTIONS
                if a["id"] != "act-memory-toggle" and a.get("href") not in used_hrefs]
        out.append(dict(_RESCAN))
        return out

    # 自动化任务是「输入了什么就跑什么」的直接动作，命中时压过泛化的页面入口；
    # 先单独收集，等 MRU 加权结束后再置顶（否则最近用过的页面会把它挤下去）。
    auto_hits = search_auto_tasks(storage, q)

    # 1) 内置动作
    out += [dict(a) for a in ACTIONS if hit(a) and a["id"] not in ("act-quick-form", "act-memory-toggle")]
    # 2) 本机应用
    for app in search_apps(q):
        out.append({"id": f"app-{app['path']}", "kind": "app", "title": app["name"],
                    "sub": "启动本机应用", "href": "", "path": app["path"]})
    # 3) 日迹内容（分组与条数对齐命令面板 / 全局搜索的口径）
    try:
        k = q.lower()
        for t in storage.search_todos(q, limit=5):
            out.append({"id": f"todo-{t['id']}", "kind": "todo", "title": t["title"],
                        "sub": "待办" + (" · 已完成" if t.get("done") else ""),
                        "href": f"#/todo?focus={t['id']}"})
        for n in storage.search_notes(q, limit=4):
            out.append({"id": f"note-{n['uid']}", "kind": "note",
                        "title": n.get("title") or _clip1(n.get("body"), 40) or "笔记",
                        "sub": f"笔记 · {n.get('word_count', 0)} 字",
                        "href": f"#/notes?focus=note-{n['uid']}&hl={q}"})
        for e in storage.report_entries(q=q, order="desc", limit=4):
            out.append({"id": f"entry-{e['id']}", "kind": "entry",
                        "title": e.get("title") or _clip1(e.get("content"), 40) or "记录",
                        "sub": f"日报 · {e.get('day', '')}",
                        "href": f"#/records?tab=daily&day={e.get('day', '')}&focus=entry-{e['id']}&hl={q}"})
        for v in storage.list_devlogs(q=q, limit=3):
            out.append({"id": f"devlog-{v['id']}", "kind": "devlog",
                        "title": v.get("title") or f"{v.get('day', '')} 开发日志",
                        "sub": f"开发日志 · {v.get('day', '')}",
                        "href": f"#/records?tab=devlog&day={v.get('day', '')}"})
        for r in storage.list_reports(q=q, limit=3):
            kind = r["kind"]
            try:
                label = (r["period"] if kind == "daily"
                         else report_period.period_title(kind, r["period"]))
            except ValueError:
                label = r["period"]
            out.append({"id": f"report-{kind}-{r['period']}", "kind": "report",
                        "title": f"{report_period.kind_label(kind)} · {label}",
                        "sub": "报告归档",
                        "href": (f"#/?closeout={r['period']}" if kind == "daily"
                                 else f"#/reports?kind={kind}&period={r['period']}")})
        for p in storage.list_report_projects():
            if k in p["name"].lower() or k in p["path"].lower():
                out.append({"id": f"proj-{p['id']}", "kind": "project", "title": p["name"],
                            "sub": "Git 项目", "href": f"#/git?q={q}"})
            if sum(1 for x in out if x["kind"] == "project") >= 3:
                break
        # 网站监听：直达监控详情页
        mon_n = 0
        for m in storage.list_monitors():
            if k in (m.get("name") or "").lower() or k in (m.get("target") or "").lower():
                out.append({"id": f"mon-{m['id']}", "kind": "monitor",
                            "title": m.get("name") or m.get("target"),
                            "sub": f"监听 · {_clip1(m.get('target'), 40)}",
                            "href": f"#/m/{m['id']}"})
                mon_n += 1
                if mon_n >= 3:
                    break
        for c in storage.clipboard_items(q=q, limit=3):
            out.append({"id": f"clip-{c['id']}", "kind": "clip",
                        "title": _clip1(c.get("text_preview") or c.get("content"), 50) or "剪贴板条目",
                        "sub": f"剪贴板 · {c.get('kind', '')}",
                        "href": "#/clipboard"})
        for f in storage.search_uploads(q, limit=4):
            out.append({"id": f"file-{f['id']}", "kind": "file", "title": f.get("name") or "文件",
                        "sub": "文件库", "href": f"#/upload?focus={f['id']}"})
        # 统一收件箱命中
        try:
            ib_res = storage.list_inbox_items("pending", q, 3, 0) or {}
            for ib in (ib_res.get("items") or []):
                out.append({"id": f"inbox-{ib['id']}", "kind": "inbox",
                            "title": ib.get("title") or _clip1(ib.get("body"), 40) or "收件箱条目",
                            "sub": f"收件箱 · {ib.get('source', '')}",
                            "href": f"#/inbox/{ib['id']}"})
        except Exception as exc:
            log.debug("启动器收件箱搜索跳过：%s", exc)
        # SSH 主机命中
        try:
            ssh_n = 0
            for h in (storage.list_ssh_hosts() or []):
                hay = f"{h.get('name', '')} {h.get('host', '')} {h.get('username', '')} {h.get('group_name', '')}".lower()
                if k in hay:
                    out.append({"id": f"ssh-{h['id']}", "kind": "ssh",
                                "title": h.get("name") or h.get("host"),
                                "sub": f"SSH · {h.get('username', '')}@{h.get('host', '')}:{h.get('port', 22)}",
                                "href": "#/ssh"})
                    ssh_n += 1
                    if ssh_n >= 3:
                        break
        except Exception as exc:
            log.debug("启动器 SSH 搜索跳过：%s", exc)
        # 倒数日命中
        try:
            cd_n = 0
            for cd in (storage.list_countdowns() or []):
                if k in str(cd.get("title") or "").lower() or k in str(cd.get("note") or "").lower():
                    out.append({"id": f"cd-{cd.get('uid') or cd.get('id')}", "kind": "countdown",
                                "title": cd.get("title") or "倒数日",
                                "sub": f"倒数日 · {cd.get('day', '')}",
                                "href": "#/countdown"})
                    cd_n += 1
                    if cd_n >= 2:
                        break
        except Exception as exc:
            log.debug("启动器倒数日搜索跳过：%s", exc)
        # 本机已索引文件秒搜
        try:
            from . import file_index
            lf = file_index.search(storage, q, limit=3) or {}
            for it in (lf.get("items") or [])[:3]:
                p = str(it.get("path") or "")
                if not p:
                    continue
                out.append({"id": f"lf-{p}", "kind": "local-file",
                            "title": it.get("name") or os.path.basename(p),
                            "sub": f"本机文件 · {_clip1(it.get('dir') or os.path.dirname(p), 46)}",
                            "href": f"#/files?q={urllib.parse.quote(q)}"})
        except Exception as exc:
            log.debug("启动器本机文件索引搜索跳过：%s", exc)
        # 密码库秒取码（仅已解锁时匹配脱敏元信息，回车直接安全复制密码 / 2FA 动态码，30s 自动清空）
        try:
            from . import passwords as pw_mod
            for pw in pw_mod.search_meta(storage, q, limit=3):
                sub_acct = pw.get("username") or pw.get("url") or "已加密条目"
                out.append({"id": f"pw-copy-{pw['id']}", "kind": "password-copy",
                            "title": f"复制密码：{pw['title']}",
                            "sub": f"密码库 · {sub_acct} · 30 秒后自动清空",
                            "entry_id": pw["id"], "href": ""})
                if pw.get("has_totp"):
                    out.append({"id": f"pw-totp-{pw['id']}", "kind": "password-totp",
                                "title": f"复制 2FA 动态码：{pw['title']}",
                                "sub": f"密码库 · {sub_acct} · 30 秒后自动清空",
                                "entry_id": pw["id"], "href": ""})
        except Exception as exc:
            log.debug("启动器密码库搜索跳过：%s", exc)
        # GitHub 热榜命中：跳到项目所在日期/语言的那份榜（近期缓存子串匹配）
        # lang 必须 URL 编码——"C++" 不编码的话，前端 URLSearchParams 会把 + 当空格
        try:
            from . import trending as gh
            for t in gh.search_items(storage, q, limit=4):
                lang_qs = (f"&lang={urllib.parse.quote(t['lang'])}"
                           if t.get("lang") else "")
                out.append({"id": f"gh-{t['date']}-{t['lang']}-{t['full_name']}",
                            "kind": "trending", "title": t["full_name"],
                            "sub": f"GitHub 热榜 · ★{t['stars']} · {t['date']}",
                            "href": f"#/trending?date={t['date']}{lang_qs}"})
        except Exception:
            log.debug("启动器热榜搜索失败（跳过）", exc_info=True)
        # 端口占用（复用全局搜索的 netstat 缓存；查端口号/进程名都可）
        try:
            from .api.home import HomeApiMixin
            for p in HomeApiMixin._search_ports(q)[:3]:
                name = p.get("name") or p.get("process") or ""
                proto = p.get("proto") or "tcp"
                out.append({"id": f"port-{proto}-{p.get('addr')}-{p.get('port')}-{p.get('pid')}", "kind": "port",
                            "title": f"{p.get('port')} · {name}".rstrip(" ·"),
                            "sub": f"{proto.upper()} · {p.get('addr')} · PID {p.get('pid')}",
                            "href": f"#/ports?q={p.get('port')}%20{proto}&pid={p.get('pid')}"})
        except Exception:
            log.debug("启动器端口搜索失败（跳过）", exc_info=True)
    except Exception:
        log.exception("启动器内容搜索失败（跳过该分组）")
    # 查询加权：7 天内用过的 page/app 提到最前（按最近使用倒序），其余保持原序——
    # 「你开过的命令永远比陌生命中靠前」；内容类结果不参与，免得旧数据压掉新命中
    try:
        week_ago = time.time() * 1000 - 7 * 86400 * 1000
        fresh = {u["key"]: u["used_at"]
                 for u in storage.recent_launcher_usage(30)
                 if u.get("kind") in ("page", "app")
                 and int(u.get("used_at") or 0) >= week_ago}

        def _ukey(it):
            return it.get("path") if it.get("kind") == "app" else it.get("href")

        if fresh:
            hot = sorted([i for i in out if _ukey(i) in fresh],
                         key=lambda i: -fresh[_ukey(i)])
            hot_ids = {i["id"] for i in hot}
            out = hot + [i for i in out if i["id"] not in hot_ids]
    except Exception:   # noqa: BLE001
        log.debug("启动器使用加权失败（跳过）", exc_info=True)
    # 自由文本出口固定沉底：有真命中时第一行让给命中项（回车＝打开/跳转）；
    # 没有命中时第一项仍是速记，Enter 会继续直接记录日报。
    cap = max(4, int(limit or 18)) - 3
    # 副标题与 _default_todo_due 同口径：18:00 后新建顺延到明天
    _now = datetime.datetime.now()
    _due_day = "今天" if _now.hour < 18 else "明天"
    return (auto_hits + out)[:cap] + [
        {"id": "q-quick", "kind": "quick-save", "title": f"速记：{_clip1(q, 40)}",
         "sub": "保存为今天的工作记录", "href": "", "text": q},
        {"id": "q-todo", "kind": "todo-add", "title": f"新建待办：{_clip1(q, 40)}",
         "sub": f"截止{_due_day} 18:00 · 提前 2 小时提醒", "href": "", "text": q},
        {"id": "q-inbox", "kind": "inbox-capture", "title": f"稍后整理：{_clip1(q, 40)}",
         "sub": "存入统一收件箱", "href": "", "text": q},
    ]


# ---------- 执行分发 ----------

def _execute_auto_task(storage, item: dict, scheduler) -> dict:
    """启动器里点「运行自动化」：与主界面「立即运行」同一条调度链。

    先落 run 行再提交线程池，前端跳过去能立刻接上轮询；提交失败必须
    收尾那条 running 行，否则任务会一直显示执行中、再点又被 409 顶死。
    """
    try:
        task_id = int(item.get("task_id") or 0)
    except (TypeError, ValueError):
        task_id = 0
    task = storage.get_auto_task(task_id) if task_id else None
    if not task:
        return {"ok": False, "error": "自动化任务不存在或已删除"}
    if any(r["status"] == "running" for r in storage.list_auto_runs(task_id, 5)):
        return {"ok": False, "error": f"「{task['name']}」正在执行中，请稍候"}
    if scheduler is None:
        return {"ok": False, "error": "自动化调度器未就绪，请打开主窗口后重试"}
    run_id = storage.start_auto_run(task_id, "launcher")
    try:
        scheduler.submit_auto_run(task_id, run_id, "launcher")
    except Exception as exc:  # noqa: BLE001 - 执行体已起，run 行必须收尾
        log.exception("启动器提交自动化任务失败 task=%s", task_id)
        storage.finish_auto_run(run_id, "failed", error=f"提交执行失败：{exc}")
        return {"ok": False, "error": f"启动失败：{exc}"}
    return {
        "ok": True,
        "navigate": f"#/auto?task={task_id}&run={run_id}",
        "message": f"已开始执行「{task['name']}」",
    }


def _execute_lan_send(item: dict, lan_send) -> dict:
    """「局域网发送」：由 api 层注入的回调执行（要能开服务、起后台推送）。

    推送本身在后台线程跑（同步推大文件会把前台卡死），这里只负责挑目标、
    挑文件；失败一律给中文人话，不许静默。
    """
    if not callable(lan_send):
        return {"ok": False, "error": "局域网传输不可用"}
    peer_id = str((item or {}).get("peer_id") or "").strip()
    if not peer_id:
        return {"ok": False, "error": "没有指定发送目标"}
    paths = [str(p).strip().strip('"')
             for p in ((item or {}).get("paths") or []) if str(p or "").strip()]
    if not paths:
        return {"ok": False, "error": "没有可发送的文件"}
    try:
        return lan_send(peer_id, paths)
    except Exception as e:
        return {"ok": False, "error": str(e) or "发送失败"}


def execute(storage, item: dict, scheduler=None, lan_send=None) -> dict:
    """执行一条结果。返回 {ok, navigate?, message?}：
    navigate 非空表示要「唤起主窗口并跳 hash」，由调用方完成窗口层动作。"""
    kind = str((item or {}).get("kind") or "")
    if kind == "content-open":
        from . import launcher_content
        if str((item or {}).get("tool") or "") == "lan":
            return _execute_lan_send(item, lan_send)
        return launcher_content.execute_content(storage, item)
    if kind == "auto-run":
        return _execute_auto_task(storage, item, scheduler)
    if kind == "inbox-capture":
        from .inbox import capture_text
        try:
            capture_text(storage, item.get("text"))
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "message": "已存入收件箱"}
    if kind == "quick-save":
        text = str(item.get("text") or item.get("title") or "").strip()
        text = text.removeprefix("速记：").strip() if text.startswith("速记：") else text
        if not text:
            return {"ok": False, "error": "内容为空"}
        # 一句话速记＝纯内容（与 QuickNote「标题可留空」同口径）：
        # 全文进 content、title 留空，列表标题位由渲染侧用首行兜底，不再截断丢数据
        storage.add_report_entry(
            day=datetime.datetime.now().strftime("%Y-%m-%d"),
            content=text, source="manual", title="")
        return {"ok": True, "message": "已记录"}

    if kind == "todo-add":
        text = str(item.get("text") or item.get("title") or "").strip()
        text = text.removeprefix("新建待办：").strip() if text.startswith("新建待办：") else text
        if not text:
            return {"ok": False, "error": "标题为空"}
        # 启动器口径（与待办小窗的「干净捕获」不同，是产品明确要求的默认值）：
        # 今天 18:00 截止（过点顺延明天）+ 提前 2 小时提醒
        due, remind = _default_todo_due()
        storage.add_todo(
            text[:200], notes="", priority=1,
            due_at=due, remind_at=remind, source="launcher")
        due_s = datetime.datetime.fromtimestamp(due / 1000).strftime("%m-%d %H:%M")
        return {"ok": True, "message": f"待办已创建 · 截止 {due_s}（提前 2 小时提醒）",
                "navigate": "#/todo"}

    if kind == "memory-toggle":
        from .settings_contract import memory_view
        cfg = memory_view(storage.get_setting("memory", {}))
        cfg["paused"] = not cfg["paused"]
        storage.set_setting("memory", cfg)
        return {"ok": True,
                "message": "屏幕记忆已暂停" if cfg["paused"] else "屏幕记忆已恢复"}

    if kind == "app-rescan":
        items = scan_apps(force=True)
        return {"ok": True, "message": f"已重新扫描 · 共 {len(items)} 个应用"}

    if kind == "app":
        r = safe_open_app(item.get("path"))
        if r.get("ok"):
            _touch_usage(storage, "app", str(item.get("path") or ""),
                         str(item.get("title") or ""))
        return r

    if kind in ("password-copy", "password-totp"):
        from . import passwords as pw_mod
        entry_id = str(item.get("entry_id") or "").strip()
        if not entry_id:
            return {"ok": False, "error": "缺少密码条目 ID"}
        want = "totp" if kind == "password-totp" else "password"
        try:
            r = pw_mod.copy_secret_to_clipboard(storage, entry_id=entry_id, kind=want, clear_sec=30)
            if not r.get("copied"):
                return {"ok": False, "error": "写入系统剪贴板失败，请打开密码管理页面手动复制",
                        "navigate": "#/passwords"}
            label = "2FA 动态码" if want == "totp" else "密码"
            return {"ok": True, "message": f"已安全复制{label}（{r.get('clear_sec', 30)} 秒后自动清空剪贴板）"}
        except Exception as exc:
            return {"ok": False, "error": str(exc) or "密码库已锁定，请先解锁", "navigate": "#/passwords"}

    if kind in ("page", "todo-new", "todo", "note", "entry", "devlog", "report",
                "project", "clip", "file", "local-file", "inbox", "ssh",
                "countdown", "password", "monitor", "port", "trending"):
        href = str(item.get("href") or "").strip()
        if not href.startswith("#/"):
            return {"ok": False, "error": "无效的跳转目标"}
        if kind in _MRU_KINDS:      # 可回放的直达动作才记 MRU（内容类一次一义不记）
            _touch_usage(storage, kind, href, str(item.get("title") or ""))
        return {"ok": True, "navigate": href}

    # form / 未知：form 由前端切换视图，不需要后端
    return {"ok": False, "error": f"不支持的动作类型：{kind}"}
