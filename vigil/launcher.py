"""全局启动器（uTools 式）：聚合搜索 + 动作执行。

quick 热键小窗升级而来。三个结果源：
1. 内置动作：页面导航 / 新建待办 / 速记 / 屏幕记忆暂停恢复……（静态表）；
2. 本机应用：开始菜单 + 桌面的 .lnk 快捷方式（TTL 缓存，纯标准库扫描）；
3. 日迹内容：待办 / 笔记 / 日报 / 开发日志 / 报告 / Git 项目 / 剪贴板 / 文件库，
   查询口径与主应用全局搜索一致（storage 直读）。

执行分发 execute() 只认白名单 kind，动作路由到对应域；页面类结果返回
navigate href，由调用方（桌面桥 / API）负责把主窗口唤起并跳转。
"""
from __future__ import annotations

import datetime
import os
import subprocess
import threading
import time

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
                    seen[key] = {"name": stem, "path": os.path.join(dirpath, name)}
        except OSError:
            continue
    items = sorted(seen.values(), key=lambda a: a["name"].lower())
    with _apps_lock:
        _apps_cache["at"] = time.time()
        _apps_cache["items"] = items
    return items


def _score(name: str, q: str):
    """简单匹配评分：前缀 > 词首 > 子串；不命中返回 None。小写比较。"""
    n, k = name.lower(), q.lower()
    if not k:
        return 0
    if n.startswith(k):
        return 0
    idx = n.find(k)
    if idx < 0:
        return None
    # 词首匹配（前面是分隔符或驼峰）略优于普通子串
    word_start = idx == 0 or not (n[idx - 1].isalnum())
    return 1 if word_start else 2


def search_apps(q: str, limit: int = APP_RESULT_MAX) -> list:
    hits = []
    for app in scan_apps():
        s = _score(app["name"], q)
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
    {"id": "act-records", "kind": "page", "title": "打开记录", "sub": "日报 / 开发日志 / 周报",
     "href": "#/records"},
    {"id": "act-notes", "kind": "page", "title": "打开笔记", "sub": "图文记录 · 跨设备同步",
     "href": "#/notes"},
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
    {"id": "act-upload", "kind": "page", "title": "打开文件上传", "sub": "文件库 · OSS 直传 · 分享链接",
     "href": "#/upload"},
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
    {"id": "act-mshare", "kind": "page", "title": "打开手机传文件", "sub": "扫码局域网直传，不经云端",
     "href": "#/mshare"},
    {"id": "act-refine", "kind": "page", "title": "周报 AI 精修", "sub": "压缩 / 补成果 / 拆结构",
     "href": "#/generate?refine=1"},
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
]

_KIND_LABEL = {
    "page": "页面", "app": "应用", "todo": "待办", "note": "笔记",
    "entry": "日报", "devlog": "开发日志", "report": "报告", "project": "Git 项目",
    "clip": "剪贴板", "file": "文件库", "quick-save": "速记", "todo-new": "待办",
    "form": "速记", "memory-toggle": "屏幕记忆",
    "monitor": "监听", "port": "端口",
}


def kind_label(kind: str) -> str:
    return _KIND_LABEL.get(kind, kind)


# ---------- 聚合搜索 ----------

def _clip1(text, limit: int = 60) -> str:
    s = " ".join(str(text or "").split())
    return s[:limit] + ("…" if len(s) > limit else "")


def build_results(storage, q: str, limit: int = 18) -> list:
    """启动器结果列表（顺序即默认优先级）：
    q 为空 → 只回内置动作；有词 → 自由文本动作 + 应用 + 内容各取若干。"""
    q = (q or "").strip()
    out = []

    def hit(a) -> bool:
        k = q.lower()
        return (not k) or k in a["title"].lower() or k in (a.get("sub") or "").lower()

    if not q:
        # 空查询展示全部页面动作：路由表里的每个页面都能从这里直达（列表可滚动）
        return [dict(a) for a in ACTIONS if a["id"] != "act-memory-toggle"]

    # 1) 自由文本动作：随手一段话直接入库，uTools 式的默认出口
    out.append({"id": "q-quick", "kind": "quick-save", "title": f"速记：{_clip1(q, 40)}",
                "sub": "保存为今天的工作记录", "href": "", "text": q})
    out.append({"id": "q-todo", "kind": "todo-add", "title": f"新建待办：{_clip1(q, 40)}",
                "sub": "截止今天 18:00 · 中优先级", "href": "", "text": q})
    # 2) 内置动作
    out += [dict(a) for a in ACTIONS if hit(a) and a["id"] not in ("act-quick-form", "act-memory-toggle")]
    # 3) 本机应用
    for app in search_apps(q):
        out.append({"id": f"app-{app['path']}", "kind": "app", "title": app["name"],
                    "sub": "启动本机应用", "href": "", "path": app["path"]})
    # 4) 日迹内容（分组与条数对齐命令面板 / 全局搜索的口径）
    try:
        k = q.lower()
        for t in storage.search_todos(q, limit=5):
            out.append({"id": f"todo-{t['id']}", "kind": "todo", "title": t["title"],
                        "sub": "待办" + (" · 已完成" if t.get("done") else ""),
                        "href": f"#/todo?q={q}"})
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
            out.append({"id": f"report-{r['kind']}-{r['period']}", "kind": "report",
                        "title": f"{'周报' if r['kind'] == 'weekly' else '日报'} · {r['period']}",
                        "sub": "报告归档", "href": f"#/records?tab=weekly&day={r['period']}"})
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
        # 端口占用（复用全局搜索的 netstat 缓存；查端口号/进程名都可）
        try:
            from .api_home import HomeApiMixin
            for p in HomeApiMixin._search_ports(q)[:3]:
                name = p.get("name") or p.get("process") or ""
                out.append({"id": f"port-{p.get('port')}-{p.get('pid')}", "kind": "port",
                            "title": f"{p.get('port')} · {name}".rstrip(" ·"),
                            "sub": f"端口 · pid {p.get('pid')}",
                            "href": f"#/ports?q={p.get('port')}"})
        except Exception:
            log.debug("启动器端口搜索失败（跳过）", exc_info=True)
    except Exception:
        log.exception("启动器内容搜索失败（跳过该分组）")
    return out[:max(4, int(limit or 18))]


# ---------- 执行分发 ----------

def execute(storage, item: dict) -> dict:
    """执行一条结果。返回 {ok, navigate?, message?}：
    navigate 非空表示要「唤起主窗口并跳 hash」，由调用方完成窗口层动作。"""
    kind = str((item or {}).get("kind") or "")
    if kind == "quick-save":
        text = str(item.get("text") or item.get("title") or "").strip()
        text = text.removeprefix("速记：").strip() if text.startswith("速记：") else text
        if not text:
            return {"ok": False, "error": "内容为空"}
        # 一句话速记进标题字段：日报列表直接可见可搜，不用展开正文（与标题上限 100 字对齐）
        storage.add_report_entry(
            day=datetime.datetime.now().strftime("%Y-%m-%d"),
            content="", source="manual", title=text[:100])
        msg = "已记录" if len(text) <= 100 else "已记录（超过 100 字的部分已截断）"
        return {"ok": True, "message": msg}

    if kind == "todo-add":
        text = str(item.get("text") or item.get("title") or "").strip()
        text = text.removeprefix("新建待办：").strip() if text.startswith("新建待办：") else text
        if not text:
            return {"ok": False, "error": "标题为空"}
        # 与待办小窗同一套默认：截止今天 18:00、提醒提前 2 小时
        now = datetime.datetime.now()
        due = now.replace(hour=18, minute=0, second=0, microsecond=0)
        if due <= now:
            due += datetime.timedelta(days=1)
        tid = storage.add_todo(
            text[:200], notes="", priority=1,
            due_at=int(due.timestamp() * 1000),
            remind_at=int((due - datetime.timedelta(hours=2)).timestamp() * 1000),
            source="launcher")
        return {"ok": True, "message": "待办已创建", "navigate": "#/todo"}

    if kind == "memory-toggle":
        from .settings_contract import memory_view
        cfg = memory_view(storage.get_setting("memory", {}))
        cfg["paused"] = not cfg["paused"]
        storage.set_setting("memory", cfg)
        return {"ok": True,
                "message": "屏幕记忆已暂停" if cfg["paused"] else "屏幕记忆已恢复"}

    if kind == "app":
        r = safe_open_app(item.get("path"))
        return r

    if kind in ("page", "todo", "note", "entry", "devlog", "report", "project",
                "clip", "file", "monitor", "port"):
        href = str(item.get("href") or "").strip()
        if not href.startswith("#/"):
            return {"ok": False, "error": "无效的跳转目标"}
        return {"ok": True, "navigate": href}

    # form / 未知：form 由前端切换视图，不需要后端
    return {"ok": False, "error": f"不支持的动作类型：{kind}"}
