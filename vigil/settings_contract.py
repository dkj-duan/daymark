"""settings 表契约：默认值、前端可见形状、敏感字段脱敏。

这里是「一项设置长什么样」的唯一来源。新增/修改设置的固定步骤：

1. 在 DEFAULTS 里补默认值（有嵌套就写进对应 domain）；
2. 需要进 UI 的，把它加进下面对应 *_view / settings_view 的返回；
3. 可写的，在 api_settings 的 save_settings / _save_* 里接字段并校验；
4. 前端面板：frontend/src/pages/settings/panels/，分类见 settingsMeta.js；
5. 调用方（scheduler/notify/hotkey/…）直接 storage.get_setting(domain)，
   缺字段时用 DEFAULTS 里的值兜底，不要各自写死魔法默认值。

只描述「形状与默认」，不碰读写副作用（热键 reload、ffmpeg override 等）。
"""
from __future__ import annotations

import logging
import re
from datetime import date
from typing import Any

log = logging.getLogger("vigil.settings")

# 各 domain 的默认形状。get_setting 读出的是用户已存的子集；
# 与 DEFAULTS 合并后才是完整配置。
DEFAULTS: dict[str, Any] = {
    "app": {
        "hotkey_enabled": True,
        "hotkey": "ctrl+alt+h",
        "palette_hotkey_enabled": True,
        "palette_hotkey": "ctrl+k",
        "snip_hotkey_enabled": True,
        "snip_hotkey": "ctrl+shift+s",
        # 界面主题：前端 localStorage 只是快取，**这里才是能跨启动/跨设备留存的那份**
        # （WebView 的 localStorage 在 InPrivate 下不保留，2026-10 真踩过）
        "theme": "light",
        "light_palette": "pure",
        "dark_palette": "charcoal",
    },
    # 应用自更新策略（多通道感知、测试版通道开关、启动静默检查、安装模式、已跳过版本）
    "updater": {
        "auto_check": True,
        "auto_download": False,
        "channel": "auto",          # auto / slim / lite / full
        "include_prerelease": False,  # 开启后同时比对 dev 分支测试版与 master 正式版
        "install_mode": "silent",   # silent（/SILENT 极简进度条）/ wizard（完整安装向导）
        "skipped_version": "",
    },
    "clipboard": {
        "enabled": True,
        "hotkey_enabled": True,
        "hotkey": "ctrl+alt+v",
        "keep_days": 7,
    },
    "todo": {
        "hotkey_enabled": True,
        "hotkey": "ctrl+alt+t",
    },
    "repo_eval": {
        "default_mode": "static",
        "default_focus": ["deploy", "compat", "arch", "security", "activity"],
        "custom_concerns": "",
        "default_ssh_host_id": "",
        "docker_timeout_sec": 120,
    },
    "ssh": {
        "quick_hotkey_enabled": True,
        "quick_hotkey": "ctrl+alt+s",
        # 外部 SSH 客户端 / 堡垒机兼容策略
        "external_mux_default": True,
        "external_skip_tofu": True,
        "external_legacy_algos": False,
        "external_focus_window": True,
    },
    # SSH 定时自动批量巡检策略（接入 scheduler 定时巡检与阈值告警）
    "ssh_inspect": {
        "enabled": False,
        "mode": "daily",            # daily（每天固定时刻） / interval（每 N 小时）
        "time": "09:00",            # HH:MM
        "interval_hours": 12,       # 1~72
        "host_ids": [],             # 空 = 巡检全部已保存主机
        "preset": "health",
        "disk_warn_pct": 85,        # 磁盘占用告警阈值（%）
        "mem_warn_pct": 90,         # 内存占用告警阈值（%）
        "alert_docker_exited": True,
        "alert_failed_svc": True,
        "alert_unreachable": True,
        "notify_ok": False,
    },
    # IP 工具小窗热键（页面 #/ip、小窗 /ip-quick）
    "ip": {
        "hotkey_enabled": True,
        "hotkey": "ctrl+alt+i",
    },
    "report": {
        "hotkey_enabled": True,
        "hotkey": "ctrl+alt+d",
        # daily_time / weekly_* / template / email 等见 reports.report_settings
    },
    # LLM 连接注册表：多厂商多 key，各场景任选一条连接（见 llm_config）。
    # 每条连接 {id, name, provider, base_url, model, api_key, thinking, enabled}；
    # api_key 落库由 Storage 边界用 DPAPI 加密（见 secrets.py），API 出口一律脱敏
    # （llm_registry_view），调用方拿到的仍是明文；
    # thinking 是该模型的思考开关默认值（auto/on/off，见 THINKING_VALUES）。
    "llm": {
        "connections": [],
        "default_id": "",          # 默认连接 id；空 = 第一条已启用且有 key 的
        "temperature": 0.3,        # 全局默认温度（场景可覆盖）
        "max_tokens": 4096,        # 全局输出上限（场景区只抬高、不压低）
        "timeout_sec": 60,         # 全局超时
        # 会话上下文预算（实际压缩逻辑唯一实现在 context_budget）：
        #   max_context  模型上下文窗口（token），例如 10000000
        #   compress_at  会话历史累计到多少 token 就压成摘要；0 = 按窗口取八成
        # 两个都留 0 = 不压缩（带会话记忆的链：SSH AI / 自动化编排 / 报告精修）。
        "max_context": 0,
        "compress_at": 0,
    },
    # report.llm 的提示词侧形状见 REPORT_LLM_DEFAULTS（报告域不是顶层 domain）。
    "ai": {
        # 场景级 AI 设置（区别于 llm 域的连接注册表）：连接/模型选择、思考开关/强度 +
        # 人设追加 / 温度 / 输出上限。temperature < 0（默认 -1）= 跟随各动作
        # 内置值（notes 各动作 0.2~0.6，ssh 0.4）。ssh 场景另多个 screen_kb：
        # 「附终端输出」的上限（KB，默认 32，4~256）——一轮跑很多命令时 4KB 只剩尾巴。
        "ssh": {"connection_id": "", "model": "", "thinking": "auto",
                "system_extra": "", "temperature": -1, "max_tokens": 4000,
                "screen_kb": 32, "agent_turns": 0},
        "notes": {"connection_id": "", "model": "", "thinking": "auto",
                  "system_extra": "", "temperature": -1, "max_tokens": 4000,
                  "copilot_rounds": 0, "copilot_tool_calls": 0},
        # github 场景：GitHub 热榜的 LLM 中文总结（trending.summarize）。
        "github": {"connection_id": "", "model": "", "thinking": "auto",
                   "system_extra": "", "temperature": -1, "max_tokens": 4000},
        # translate 场景：多引擎翻译（vigil/translate.py，截图识字与原位翻译）。
        # engine: ai / youdao / baidu / tencent / google
        "translate": {"connection_id": "", "model": "",
                      "system_extra": "", "temperature": -1, "max_tokens": 4000,
                      "target_lang": "auto", "thinking": "off", "ocr_format": False,
                      "engine": "ai",
                      "providers": {
                          "youdao": {"app_key": "", "app_secret": ""},
                          "baidu": {"app_id": "", "secret_key": ""},
                          "tencent": {"secret_id": "", "secret_key": ""},
                          "google": {"api_key": ""},
                      }},
        # files 场景：文件管理页的 AI 批量重命名（vigil/tools/ai_rename.py）。
        "files": {"connection_id": "", "model": "", "thinking": "off",
                  "system_extra": "", "temperature": -1, "max_tokens": 4000},
        # git 场景：Git 项目页的 AI 提交总结（Changelog / 站会 / 阶段总结 / 提测清单）。
        "git": {"connection_id": "", "model": "", "thinking": "auto",
                "system_extra": "", "temperature": -1, "max_tokens": 4000},
        # inbox 场景：统一收件箱的 AI 智能归类与摘要（vigil/inbox.py::ai_classify）。
        "inbox": {"connection_id": "", "model": "", "thinking": "auto",
                  "system_extra": "", "temperature": -1, "max_tokens": 4000},
        # auto 场景：自动化任务的 AI 编排（compile_graph）与节点生成（ai_generate）。
        # temperature -1 = 跟随引擎内置（编排 0.2、生成 0.4）；max_tokens 只抬高
        # 节点自身 max_chars 推出的额度，不压低（见 auto_engine._llm_cfg）。
        # 下面五个上限/超时全部 **0 = 用引擎内置值**（同一口径，
        # 见 int_limit）：默认行为必须和没有这些设置时一模一样。
        #   timeout_sec  单次模型调用读超时（0 = 跟随全局 AI 设置）
        #   tool_calls   AI 查证节点的工具调用次数上限（内置 8）
        #   tool_turns   AI 查证的模型↔工具轮次上限（内置 6）
        #   flow_turns   对话编排一次请求里的往复轮次（内置 5）
        #   max_repairs  单次运行的 AI 自愈次数（内置 3）
        "auto": {"connection_id": "", "model": "", "thinking": "auto",
                 "system_extra": "", "temperature": -1, "max_tokens": 4000,
                 "timeout_sec": 0, "tool_calls": 0, "tool_turns": 0,
                 "flow_turns": 0, "max_repairs": 0,
                 # 画布/落图的节点与连线数量闸（0 = 内置 30/60，见
                 # auto_engine.graph_limits）；只管「新图落库」那一侧，
                 # 存量任务照常执行与改图
                 "max_nodes": 0, "max_edges": 0},
    },
    "notify": {
        "toast": True,
        "desktop_popup": True,
        "webhooks": [],
        "email": {},
    },
    "images": {
        "output_dir": "",
        "draft_limit_gib": 2,
    },
    "videos": {
        "ffmpeg_path": "",
        "output_dir": "",
    },
    "record": {
        "output_dir": "",          # 用户选定目录；空 = 数据目录 records/
        "mode": "screen",          # screen / region（上次用的，热键复用）
        "monitor": -1,             # -1 整个虚拟桌面，>=0 显示器索引
        "fps": 30,                 # 可选值见 RECORD_FRAME_RATES
        "delay": 3,                # 倒计时秒数 0-30
        "mic": False,
        "mic_device": "",
        "window_hwnd": 0,          # 窗口模式：上次录的窗口句柄
        "speaker": False,          # 系统声音（WASAPI loopback）
        "show_cursor": True,       # 操作录制：鼠标高亮圈
        "show_click": True,        # 操作录制：点击高亮（录制时实时画在注解层上）
        "show_keys": True,         # 操作录制：按键气泡
        # 采集链（2026-10 采集核心改造）：auto 一律按机器实测探测，探测不过就降级
        "engine": "auto",          # auto / ddagrab（桌面复制）/ gdigrab
        "encoder": "auto",         # 默认 H.264，可显式选用 AV1 / HEVC 硬件编码
        "max_mbps": 0,              # 0 智能，-1 原有画质优先，正数手动限码率
        "quality": "balanced",     # fast / balanced / high / ultra
        "zoom_percent": 0,         # 点击后跟随放大，0 关闭
        "limit_sec": 0,             # 有效录制秒数，0 不限时
        "segment_sec": 300,        # 分段秒数：崩溃/断电只丢当前段；0 = 单文件老行为
        "record_hotkey": "ctrl+alt+r",
        "record_hotkey_enabled": True,
    },
    "profile": {
        "name": "",
        "avatar": "",
        "avatar_rev": 0,
    },
    "memory": {
        "screen_enabled": False,       # 屏幕截存总开关（默认关：全屏截图+OCR 很吃 CPU）
        "capture_scope": "desktop",    # desktop = 所有屏幕，window = 仅当前窗口
        "activity_enabled": False,     # 时间追踪总开关（默认关：两项采集都由用户按需开启）
        "paused": False,               # 一键暂停（应急/隐私，两项采集都停）
        "interval_sec": 120,           # 截屏间隔 2-300 秒（默认 2 分钟：OCR 单帧数秒，太密追不上）
        "idle_skip": True,             # 空闲/锁屏期间不截屏不计时
        "idle_timeout_sec": 300,       # 判定空闲的无输入秒数 60-3600
        "jpeg_quality": 45,            # 存档画质 30-85
        "max_width": 1680,             # 存档宽度上限 960-3840
        "dedupe_threshold": 4,         # dhash 汉明距离 ≤ 阈值视为画面未变 0-16
        "ocr_enabled": True,           # 帧文字识别（需 RapidOCR，可降级）
        "ocr_game_skip": True,         # 前台全屏/游戏进程时跳过该帧识别（画面照存）
        "image_keep_days": 1,          # 图片保留 1-90 天（行与文字另算）
        "text_keep_days": 1,           # 帧行与文字保留 1-3650 天
        "activity_interval_sec": 120,  # 前台采样间隔 2-300 秒（默认 2 分钟）
        "activity_keep_days": 1,       # 活动区间保留 1-3650 天
        "excluded_apps": [],           # 排除进程名（子串匹配，不区分大小写）
    },
    "audio": {
        "output_dir": "",              # 音频处理输出目录（空 = 数据目录/audio）
    },
    "pdfs": {
        "output_dir": "",              # PDF 工具保存位置（空 = 数据目录/pdfs）
    },
    "qr": {
        "output_dir": "",              # 二维码保存位置（空 = 数据目录/qr）
    },
    # GitHub 热榜抓取凭证：Search/README 接口提额（匿名 60 次/时 → 5000 次/时）。
    # 落库同样走 DPAPI 加密（同 LLM api_key 口径），API 出口一律掩码成 has_token（github_view）。
    # auto_fetch：每天由调度器把各口径榜单落一次库——星标增量、排名升降、连续在榜
    # 都要跟**上一期的历史**比，只靠用户打开页面抓的话，没打开的那天直接缺失。
    # fetch_time：每天几点抓（"HH:MM"，00:00 = 应用一起来就抓）。过了点还没抓到
    # 的（应用当时没开、或抓取失败在退避），当天之后每轮检查都会补，不用等第二天。
    "github": {
        "token": "",
        "auto_fetch": True,
        "fetch_time": "09:00",
        "blocked_repos": [],
        "blocked_owners": [],
        "blocked_keywords": [],
        "sub_keywords": [],
        "sub_notify": True,
        "watch_own_repos": False,
        "stale_months": 12,
    },
    # 文件管理 / 本地搜索索引。roots = 要扫描建立索引的根目录（绝对路径，最多
    # 20 个；「一键全盘」= 全部本地磁盘的盘符根）；auto_interval_min = 定时增量
    # 扫描间隔（分钟，0 = 关闭自动，只手动刷新）；custom_excludes = 在默认排除表
    # （Windows / Program Files / AppData / Temp / node_modules 等）之外追加的目录名。
    # 索引本体在独立库 file_index.db（可重建缓存，schema 版本见 storage.index_store），
    # 最近一次结果记在 files_index_meta。
    # hotkey 是文件搜索小窗的热键（见 hotkey.FEATURE_SEARCH）。
    "files": {
        "roots": [],
        "auto_interval_min": 60,
        "custom_excludes": [],
        # 内容索引按根开关：正文（每文件前 64KB）只对这些根摄取供「内容:词」
        # 检索，空 = 只建名称索引——正文索引是库体积主凶（8.4 万文件 ≈ 1GB 原文，
        # FTS 化后再放大数倍），Windows Search / DocFetcher 这类成熟工具的
        # 内容索引也都是范围可配。
        "content_roots": [],
        # 正文索引全局预算（MB，0 = 不限）：摄取到顶即停，状态明示 content_capped
        "content_budget_mb": 1024,
        "hotkey_enabled": True,
        "hotkey": "ctrl+alt+f",
        # 资源管理器里选中文件按空格 = Quick Look 预览（PowerToys Peek 同款）
        "peek_enabled": True,
    },
    # 人生进度页（#/life）。只存输入，全部计算在 vigil/life.py：
    # birth_day 空 = 还没填（页面给设置态，不画半条进度）；lifespan 只是「按人均
    # 口径估算」的那根轴，不是预测；retire_age / work_days 供退休倒计时那一块用。
    # birth_mode=lunar 时公历由农历反推并写回 birth_day（见 life_view）——人生轴、
    # 周岁、退休全只认公历那一份，农历只是**录入方式**，不是第二个生日口径。
    # urgency = 紧迫感模式（暖色 + 剩余优先），纯显示，不参与任何计算。
    "life": {
        "birth_day": "",
        "birth_mode": "solar",
        "lunar_year": 0,
        "lunar_month": 0,        # 负数 = 闰月（与倒数日同口径）
        "lunar_day": 0,
        "urgency": False,
        "lifespan": 80,
        "retire_age": 60,
        "work_days": 5,
    },
    # 局域网设备直传（#/lan）。**服务的开与关是运行态，不落库**——用户要求
    # 「不用的时候关闭」，所以关掉就是真关（不留监听端口），下次要用再开。
    # 这里只记需要跨重启活下来的项：auto_start = 随应用启动自动开启服务；
    # device_name = 设备列表里显示的名字；device_id = 本机身份（首次生成后
    # 不变，配对关系靠它认人）；inbox = 收件目录（空 = 数据目录/lan-inbox）。
    "lan": {
        "auto_start": False,
        "device_name": "",
        "device_id": "",
        "inbox": "",
        "port": 45301,
        "pair_code": "",
    },
    # 手机伴侣（原生 Android App）：常驻固定端口 + UDP 自动发现 + 永久配对设备。
    "mobile": {
        "auto_start": True,
        "port": 18689,
        "discovery_port": 18688,
        "device_name": "",
        "pc_id": "",
        "allow_remote": False,
        "browse_roots": [],
    },
    # 网络抓包代理（#/proxy，基于 mitmproxy）：
    # 运行状态不落库，只持久化监听参数、上游代理策略、解密模式（all/allowlist/off）、
    # 白名单/透传域名和最大条数。
    "proxy": {
        "listen_host": "0.0.0.0",
        "port": 8888,
        "https_decrypt": True,
        "decrypt_mode": "all",       # all / allowlist / off
        "auto_sysproxy": True,
        "capture_lan": False,        # True = 从系统代理绕过表移除 10.*/172.16-31.*/192.168.* 等局域网段
        "upstream_mode": "auto",     # auto / custom / direct
        "upstream_url": "",
        "ssl_insecure": True,
        "max_flows": 5000,
        "ignore_hosts": [],
        "allow_hosts": [],
    },
}

# report.llm 的提示词侧默认形状（report 是顶层 domain，llm 是它里面的子块）。
# 另有旧版单连接字段 provider/base_url/model/api_key/temperature/max_tokens/
# timeout_sec 留在存量数据里：只作 llm 域连接注册表的迁移来源与回滚兼容，
# 新代码读连接一律走 llm_config / llm_registry。
REPORT_LLM_DEFAULTS = {
    "enabled": False,
    "connection_id": "",       # 报告场景（开发日志/周报）选用的连接；空 = 默认连接
    "segmented": False,
    "persona_role": "",
    "persona_audience": "",
    "persona_style": "",
    "system_extra": "",
    "examples": "",
}

# API 输出时抹掉明文、只回 has_* 标记的字段（按 domain.field 路径）
SECRET_FIELDS = {
    "notify.email.password": "has_password",
    "report.llm.api_key": "has_key",
}


def domain_defaults(domain: str) -> dict:
    """返回某 domain 的默认配置拷贝。"""
    import copy

    return copy.deepcopy(DEFAULTS.get(domain) or {})


def merge_defaults(domain: str, stored: dict | None) -> dict:
    """stored（用户已存）覆盖 DEFAULTS，得到完整配置。"""
    out = domain_defaults(domain)
    if isinstance(stored, dict):
        out.update(stored)
    return out


def mask_secrets(payload: dict) -> dict:
    """按 SECRET_FIELDS 抹掉明文密钥，只留 has_* 布尔标记。原地修改并返回。"""
    for path, flag in SECRET_FIELDS.items():
        parts = path.split(".")
        node: Any = payload
        for p in parts[:-1]:
            if not isinstance(node, dict):
                node = None
                break
            node = node.get(p)
        leaf = parts[-1]
        if isinstance(node, dict) and node.get(leaf):
            node[flag] = True
            node[leaf] = ""
    return payload


def llm_view(raw: dict | None) -> dict:
    """report.llm 子块的前端形状（报告提示词侧 + 旧版单连接字段）：补默认 + 脱敏。"""
    llm = {**REPORT_LLM_DEFAULTS, **(raw or {})}
    if llm.get("api_key"):
        llm["has_key"] = True
        llm["api_key"] = ""
    else:
        llm["has_key"] = False
        llm["api_key"] = ""
    return llm


# ---------- LLM 连接注册表（多厂商多 key） ----------

def _conn_view(c: dict) -> dict:
    """单条连接的前端形状：api_key 永不出前端，只留 has_key。"""
    return {
        "id": str(c.get("id") or ""),
        "name": str(c.get("name") or "")[:60],
        "provider": str(c.get("provider") or "custom")[:40],
        "base_url": str(c.get("base_url") or "")[:300],
        "model": str(c.get("model") or "")[:100],
        "models": model_catalog(c.get("models")),
        "fetched_models": [str(x).strip()[:120] for x in (c.get("fetched_models") or []) if str(x).strip()][:300]
            if isinstance(c.get("fetched_models"), list) else [],
        "fetched_at": _clamp_int(c.get("fetched_at"), 0, 10 ** 15, 0),
        "thinking": _thinking_val(c.get("thinking")),
        "enabled": bool(c.get("enabled", True)),
        "has_key": bool(str(c.get("api_key") or "").strip()),
        "api_key": "",
    }


def model_catalog(value) -> list[dict]:
    """归一化连接内模型目录，限制元数据形状和大小，避免配置无限膨胀。"""
    if not isinstance(value, list):
        return []
    allowed_inputs = {"text", "image", "audio", "video", "pdf"}
    allowed_efforts = {"low", "medium", "high", "xhigh", "max"}
    models, seen = [], set()
    for raw in value[:100]:
        if not isinstance(raw, dict):
            continue
        model_id = str(raw.get("id") or "").strip()[:100]
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        raw_inputs = raw.get("input_types") if isinstance(raw.get("input_types"), list) else []
        raw_efforts = raw.get("reasoning_levels") if isinstance(raw.get("reasoning_levels"), list) else []
        inputs = [v for v in raw_inputs
                  if isinstance(v, str) and v in allowed_inputs]
        efforts = [v for v in raw_efforts
                   if isinstance(v, str) and v in allowed_efforts]
        models.append({
            "id": model_id,
            "name": str(raw.get("name") or model_id).strip()[:100],
            "context_tokens": _clamp_int(raw.get("context_tokens"), 0, 10 ** 9, 0),
            "max_output_tokens": _clamp_int(raw.get("max_output_tokens"), 0, 10 ** 9, 0),
            "input_types": ["text", *[v for v in inputs if v != "text"]],
            "reasoning_levels": list(dict.fromkeys(efforts)),
        })
    return models


def llm_registry_view(stored: dict | None) -> dict:
    """llm 域（连接注册表）的前端形状：连接列表脱敏 + 全局调用参数。"""
    raw = stored if isinstance(stored, dict) else {}
    conns = [_conn_view(c) for c in (raw.get("connections") or [])
             if isinstance(c, dict) and c.get("id")]
    return {
        "connections": conns,
        "default_id": str(raw.get("default_id") or ""),
        "temperature": _clamp_float(raw.get("temperature"), 0.0, 1.5, 0.3),
        "max_tokens": _clamp_field(raw, "max_tokens", 256, 10 ** 9, 4096),
        "timeout_sec": _clamp_field(raw, "timeout_sec", 5, 10 ** 9, 60),
        "max_context": _clamp_field(raw, "max_context", 0, 10 ** 9, 0),
        "compress_at": _clamp_field(raw, "compress_at", 0, 10 ** 9, 0),
    }


def _clamp_float(value, lo: float, hi: float, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _clamp_int(value, lo: int, hi: int, default: int) -> int:
    try:
        v = int(float(value))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _legacy_llm(storage) -> dict:
    """旧版单连接 + 旧调用参数（report.llm 子块）。"""
    rep = storage.get_setting("report", {}) or {}
    llm = rep.get("llm") if isinstance(rep, dict) else None
    return llm if isinstance(llm, dict) else {}


def llm_registry(storage) -> dict:
    """llm 域完整配置（合并默认值）+ 惰性迁移。

    旧版只有一条全局连接（report.llm.provider/base_url/model/api_key）：
    首次读到 connections 为空时把它搬成注册表首条并落库，旧字段原样保留
    （回滚兼容）。调用方拿到的就是「连接列表 + 默认连接 + 全局参数」。
    """
    raw = storage.get_setting("llm", {}) or {}
    raw = raw if isinstance(raw, dict) else {}
    conns = [c for c in (raw.get("connections") or [])
             if isinstance(c, dict) and c.get("id")]
    if conns:
        out = merge_defaults("llm", raw)
        out["connections"] = conns
        return out

    legacy = _legacy_llm(storage)
    fields = {k: str(legacy.get(k) or "").strip()
              for k in ("provider", "base_url", "model", "api_key")}
    out = merge_defaults("llm", raw)
    if not any(fields.values()):
        return out

    provider = fields["provider"] or "custom"
    try:
        from . import reports
        label = (reports.LLM_PROVIDERS.get(provider) or {}).get("label") or provider
    except Exception:  # noqa: BLE001 - 标签拿不到就用厂商 id
        label = provider
    import uuid
    entry = {"id": "c" + uuid.uuid4().hex[:8], "name": str(label)[:60],
             "provider": provider, "base_url": fields["base_url"][:300],
             "model": fields["model"][:100], "api_key": fields["api_key"],
             "enabled": True}
    # 旧调用参数一并搬家：用户设过的值不能因迁移丢掉
    for key, default in (("temperature", 0.3), ("max_tokens", 4096),
                         ("timeout_sec", 60)):
        if legacy.get(key) is not None and key not in raw:
            out[key] = legacy[key]
    out["connections"] = [entry]
    out["default_id"] = entry["id"]
    try:
        # 只落「显式有过」的调用参数：默认值不落库，
        # 否则 ai_scene_settings 会把它当成用户显式设置去抬高场景值
        stored = dict(raw)
        stored["connections"] = [entry]
        stored["default_id"] = entry["id"]
        for key in ("temperature", "max_tokens", "timeout_sec"):
            if key not in raw and legacy.get(key) is not None:
                stored[key] = legacy[key]
        storage.set_setting("llm", stored)
    except Exception as e:  # noqa: BLE001 - 迁移写失败不挡读路径
        log.warning("LLM 旧配置迁移失败（下次启动会再试）：%s", e)
    return out


def pick_connection(reg: dict, connection_id: str = "") -> dict:
    """按场景选连接：指定 id → 默认 id → 第一条有 key 的 → 第一条。"""
    conns = [c for c in (reg.get("connections") or []) if isinstance(c, dict)]
    if not conns:
        return {}
    cid = str(connection_id or "").strip()
    if cid:
        for c in conns:
            if str(c.get("id") or "") == cid and c.get("enabled", True):
                return c
    did = str(reg.get("default_id") or "").strip()
    if did:
        for c in conns:
            if str(c.get("id") or "") == did and c.get("enabled", True):
                return c
    for c in conns:
        if c.get("enabled", True) and str(c.get("api_key") or "").strip():
            return c
    return conns[0]


def connection_cfg(storage, connection_id: str = "") -> dict:
    """一条连接的扁平调用字段（供场景切换连接用）。"""
    conn = pick_connection(llm_registry(storage), connection_id)
    return {
        "provider": str(conn.get("provider") or "custom"),
        "base_url": str(conn.get("base_url") or ""),
        "api_key": str(conn.get("api_key") or ""),
        "model": str(conn.get("model") or ""),
    }


def has_any_key(storage) -> bool:
    """任一连接配了 key 即视为「AI 已配置」（前端门禁用）。"""
    for c in llm_registry(storage).get("connections") or []:
        if str((c or {}).get("api_key") or "").strip():
            return True
    return False


def _global_llm_params(storage, legacy: dict) -> dict:
    """全局调用参数：llm 域显式值 → 旧 report.llm 值 → 默认。"""
    raw = storage.get_setting("llm", {}) or {}
    raw = raw if isinstance(raw, dict) else {}

    def pick(key: str, default):
        if raw.get(key) is not None:
            return raw[key]
        if legacy.get(key) is not None:
            return legacy[key]
        return default

    return {
        "temperature": _clamp_float(pick("temperature", 0.3), 0.0, 1.5, 0.3),
        "max_tokens": _clamp_field({"max_tokens": pick("max_tokens", 4096)},
                                   "max_tokens", 256, 10 ** 9, 4096),
        "timeout_sec": _clamp_field({"timeout_sec": pick("timeout_sec", 60)},
                                    "timeout_sec", 5, 10 ** 9, 60),
    }


def llm_config(storage, scene: str = "report", scene_cfg: dict | None = None) -> dict:
    """调用方统一入口：扁平连接配置（给 reports.llm_call 系列）。

    scene: report / devlog / ssh / notes / github / translate / files / auto。
    = 注册表里选中的连接（厂商/接口/密钥/默认模型）+ 场景的模型覆盖
    + 思考开关（场景→连接→模型默认）+ 全局调用参数 + 报告侧提示词字段。
    scene_cfg 传入时用它代替从存储读场景。
    temperature / max_tokens 默认使用全局兼容参数；报告与开发日志可用各自页面
    配置覆盖。其它 AI 场景仍由各自调用链通过 ai_scene_settings 处理专属参数。
    """
    legacy = _legacy_llm(storage)
    reg = llm_registry(storage)
    ai = ai_view(storage.get_setting("ai", {}))
    key = str(scene or "report")

    base_cfg = legacy if key in ("report", "devlog") else {}
    if key in ("report", "devlog"):
        s_cfg = scene_cfg if isinstance(scene_cfg, dict) else base_cfg
    elif scene_cfg is not None:
        s_cfg = scene_cfg
    else:
        s_cfg = ai.get(key) or {}
    conn_id = str(s_cfg.get("connection_id") or base_cfg.get("connection_id") or "")
    conn = pick_connection(reg, conn_id)

    model = str(s_cfg.get("model") or "").strip()
    model = model or str(conn.get("model") or "").strip()

    catalog = model_catalog(conn.get("models"))
    model_meta = next((item for item in catalog if item["id"] == model), {})

    # 思考开关：场景显式值 → 连接 → 模型默认
    t_src = s_cfg.get("thinking")
    think = _thinking_val(t_src)
    if think == "auto":
        think = _thinking_val(conn.get("thinking"))

    params = _global_llm_params(storage, legacy)
    temperature = params["temperature"]
    max_tokens = params["max_tokens"]
    if key in ("report", "devlog"):
        if s_cfg.get("temperature") is not None:
            temperature = _clamp_float(s_cfg.get("temperature"), 0.0, 1.5, temperature)
        if s_cfg.get("max_tokens") is not None:
            max_tokens = _clamp_int(s_cfg.get("max_tokens"), 256, 10 ** 9, max_tokens)
    cfg = {
        # 报告/日志各类型自己的 enabled；老配置未存 = 关（保持旧语义）
        "enabled": (bool(s_cfg.get("enabled", base_cfg.get("enabled")))
                    if key in ("report", "devlog") else True),
        "provider": str(conn.get("provider") or "custom"),
        "base_url": str(conn.get("base_url") or ""),
        "api_key": str(conn.get("api_key") or ""),
        "model": model,
        "model_context_tokens": model_meta.get("context_tokens", 0),
        "model_max_output_tokens": model_meta.get("max_output_tokens", 0),
        "model_reasoning_levels": model_meta.get("reasoning_levels", []),
        "reasoning_effort": str(s_cfg.get("reasoning_effort") or ""),
        "thinking": _thinking_flag(think),
        "temperature": temperature,
        "max_tokens": max_tokens,
        "_scene": key,
        "timeout_sec": params["timeout_sec"],
    }
    if key in ("report", "devlog"):
        for f in ("persona_role", "persona_audience", "persona_style",
                  "system_extra", "examples"):
            cfg[f] = str(s_cfg.get(f, base_cfg.get(f)) or "")[:8000]
        cfg["segmented"] = bool(s_cfg.get("segmented", base_cfg.get("segmented")))
    return cfg


def app_view(stored: dict | None) -> dict:
    raw = stored or {}
    return {
        "hotkey_enabled": bool(raw.get("hotkey_enabled", True)),
        "hotkey": str(raw.get("hotkey") or "ctrl+alt+h"),
        "palette_hotkey_enabled": bool(raw.get("palette_hotkey_enabled", True)),
        "palette_hotkey": str(raw.get("palette_hotkey") or "ctrl+k"),
        "snip_hotkey_enabled": bool(raw.get("snip_hotkey_enabled", True)),
        "snip_hotkey": str(raw.get("snip_hotkey") or "ctrl+shift+s"),
        "theme": "dark" if str(raw.get("theme") or "").lower() == "dark" else "light",
        "light_palette": (
            str(raw.get("light_palette") or "").strip().lower()
            if str(raw.get("light_palette") or "").strip().lower() in ("pure", "paper", "neutral", "slate")
            else "pure"
        ),
        "dark_palette": (
            str(raw.get("dark_palette") or "").strip().lower()
            if str(raw.get("dark_palette") or "").strip().lower() in ("charcoal", "midnight", "oled", "warm")
            else "charcoal"
        ),
    }


def updater_view(stored: dict | None) -> dict:
    raw = stored or {}
    ch = str(raw.get("channel") or "auto").strip().lower()
    if ch not in ("auto", "slim", "lite", "full"):
        ch = "auto"
    mode = str(raw.get("install_mode") or "silent").strip().lower()
    if mode not in ("silent", "wizard"):
        mode = "silent"
    return {
        "auto_check": bool(raw.get("auto_check", True)),
        "auto_download": bool(raw.get("auto_download", False)),
        "channel": ch,
        "include_prerelease": bool(raw.get("include_prerelease", False)),
        "install_mode": mode,
        "skipped_version": str(raw.get("skipped_version") or "").strip()[:40],
    }


def ssh_inspect_view(stored: dict | None) -> dict:
    """SSH 定时自动巡检配置归一化视图。"""
    raw = stored or {}
    mode = str(raw.get("mode") or "daily").strip().lower()
    if mode not in ("daily", "interval"):
        mode = "daily"
    tm = str(raw.get("time") or "09:00").strip()
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", tm):
        tm = "09:00"
    try:
        iv = max(1, min(72, int(raw.get("interval_hours", 12))))
    except (TypeError, ValueError):
        iv = 12
    try:
        disk_pct = max(50, min(99, int(raw.get("disk_warn_pct", 85))))
    except (TypeError, ValueError):
        disk_pct = 85
    try:
        mem_pct = max(50, min(99, int(raw.get("mem_warn_pct", 90))))
    except (TypeError, ValueError):
        mem_pct = 90
    raw_ids = raw.get("host_ids")
    host_ids: list[int] = []
    if isinstance(raw_ids, list):
        for x in raw_ids:
            try:
                n = int(x)
                if n > 0 and n not in host_ids:
                    host_ids.append(n)
            except (TypeError, ValueError):
                continue
    preset = str(raw.get("preset") or "health").strip() or "health"
    return {
        "enabled": bool(raw.get("enabled", False)),
        "mode": mode,
        "time": tm,
        "interval_hours": iv,
        "host_ids": host_ids,
        "preset": preset,
        "disk_warn_pct": disk_pct,
        "mem_warn_pct": mem_pct,
        "alert_docker_exited": bool(raw.get("alert_docker_exited", True)),
        "alert_failed_svc": bool(raw.get("alert_failed_svc", True)),
        "alert_unreachable": bool(raw.get("alert_unreachable", True)),
        "notify_ok": bool(raw.get("notify_ok", False)),
    }


def clipboard_view(stored: dict | None) -> dict:
    raw = stored or {}
    return {
        "enabled": bool(raw.get("enabled", True)),
        "hotkey_enabled": bool(raw.get("hotkey_enabled", True)),
        "hotkey": str(raw.get("hotkey") or "ctrl+alt+v"),
        "keep_days": int(raw.get("keep_days", 7) or 7),
    }


def todo_view(stored: dict | None) -> dict:
    raw = stored or {}
    return {
        "hotkey_enabled": bool(raw.get("hotkey_enabled", True)),
        "hotkey": str(raw.get("hotkey") or "ctrl+alt+t"),
    }


def images_view(stored: dict | None) -> dict:
    raw = stored or {}
    return {
        "output_dir": str(raw.get("output_dir") or ""),
        "draft_limit_gib": _clamp_int(raw.get("draft_limit_gib"), 1, 16, DEFAULTS["images"]["draft_limit_gib"]),
    }


def videos_view(stored: dict | None) -> dict:
    raw = stored or {}
    return {
        "ffmpeg_path": str(raw.get("ffmpeg_path") or ""),
        "output_dir": str(raw.get("output_dir") or ""),
    }


def zoom_percent(value) -> int:
    return int(value) if value in (150, 200, 250) else 0


RECORD_FRAME_RATES = (15, 24, 25, 30, 60, 90, 120, 144, 165, 180, 200, 240, 300, 320)
RECORD_ENCODERS = ("auto", "x264", "nvenc", "amf", "qsv", "av1_nvenc", "hevc_nvenc")


def record_max_mbps(value) -> int:
    try:
        limit = int(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    return limit if -1 <= limit <= 200 else 0


def record_fps(value) -> int:
    """配置、预热、录前检查和实际采集共用同一组目标帧率。"""
    try:
        fps = int(value)
    except (TypeError, ValueError, OverflowError):
        return 30
    return fps if fps in RECORD_FRAME_RATES else 30


def record_view(stored: dict | None) -> dict:
    raw = stored or {}
    mode = str(raw.get("mode") or "screen")
    try:
        monitor = int(raw.get("monitor") if raw.get("monitor") is not None else -1)
    except (TypeError, ValueError):
        monitor = -1
    try:
        delay = max(0, min(30, int(raw.get("delay") if raw.get("delay") is not None else 3)))
    except (TypeError, ValueError):
        delay = 3
    return {
        "output_dir": str(raw.get("output_dir") or ""),
        "mode": mode if mode in ("screen", "region", "window") else "screen",
        "monitor": monitor,
        "fps": record_fps(raw.get("fps")),
        "delay": delay,
        "mic": bool(raw.get("mic")),
        "mic_device": str(raw.get("mic_device") or ""),
        "window_hwnd": int(raw.get("window_hwnd") or 0),
        "speaker": bool(raw.get("speaker")),
        "show_cursor": bool(raw.get("show_cursor", True)),
        "show_click": bool(raw.get("show_click", True)),
        "show_keys": bool(raw.get("show_keys", True)),
        # 采集链：值域收在这里，调用方（record_tools）不再各自兜底
        "engine": (str(raw.get("engine") or "auto").lower()
                   if str(raw.get("engine") or "auto").lower()
                   in ("auto", "ddagrab", "gdigrab") else "auto"),
        "encoder": (str(raw.get("encoder") or "auto").lower()
                    if str(raw.get("encoder") or "auto").lower()
                    in RECORD_ENCODERS else "auto"),
        "max_mbps": record_max_mbps(raw.get("max_mbps")),
        "quality": (str(raw.get("quality") or "balanced").lower()
                    if str(raw.get("quality") or "balanced").lower()
                    in ("fast", "balanced", "high", "ultra") else "balanced"),
        "zoom_percent": zoom_percent(raw.get("zoom_percent")),
        "limit_sec": _clamp_field(raw, "limit_sec", 0, 86400, 0),
        "segment_sec": _clamp_field(raw, "segment_sec", 0, 3600, 300),
        "record_hotkey": str(raw.get("record_hotkey") or "ctrl+alt+r"),
        "record_hotkey_enabled": bool(raw.get("record_hotkey_enabled", True)),
    }


def _clamp_field(raw: dict, key: str, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(raw.get(key) if raw.get(key) is not None else default)))
    except (TypeError, ValueError):
        return default


def memory_view(stored: dict | None) -> dict:
    """memory 域输出形状：类型归一 + 区间钳制（存进来的都是过校验的，
    这里兜底历史值/手改库的脏数据，采集线程才不会被带偏）。"""
    raw = stored or {}
    excluded = []
    for item in raw.get("excluded_apps") or []:
        s = str(item).strip()[:60]
        if s:
            excluded.append(s)
    return {
        "screen_enabled": bool(raw.get("screen_enabled", False)),
        "capture_scope": "window" if raw.get("capture_scope") == "window" else DEFAULTS["memory"]["capture_scope"],
        "activity_enabled": bool(raw.get("activity_enabled", False)),
        "paused": bool(raw.get("paused")),
        "interval_sec": _clamp_field(raw, "interval_sec", 2, 300, 120),
        "idle_skip": bool(raw.get("idle_skip", True)),
        "idle_timeout_sec": _clamp_field(raw, "idle_timeout_sec", 60, 3600, 300),
        "jpeg_quality": _clamp_field(raw, "jpeg_quality", 30, 85, 45),
        "max_width": _clamp_field(raw, "max_width", 960, 3840, 1680),
        "dedupe_threshold": _clamp_field(raw, "dedupe_threshold", 0, 16, 4),
        "ocr_enabled": bool(raw.get("ocr_enabled", True)),
        "ocr_game_skip": bool(raw.get("ocr_game_skip", True)),
        "image_keep_days": _clamp_field(raw, "image_keep_days", 1, 90, 1),
        "text_keep_days": _clamp_field(raw, "text_keep_days", 1, 3650, 1),
        "activity_interval_sec": _clamp_field(raw, "activity_interval_sec", 2, 300, 120),
        "activity_keep_days": _clamp_field(raw, "activity_keep_days", 1, 3650, 1),
        "excluded_apps": excluded,
    }


def audio_view(stored: dict | None) -> dict:
    """audio 域（音频处理）输出形状：与 videos/images 的 output_dir 同款。"""
    raw = stored or {}
    return {"output_dir": str(raw.get("output_dir") or "")}


def pdfs_view(stored: dict | None) -> dict:
    """pdfs 域（PDF 工具）输出形状：与 videos/images/audio 的 output_dir 同款。"""
    raw = stored or {}
    return {"output_dir": str(raw.get("output_dir") or "")}


def qr_view(stored: dict | None) -> dict:
    """qr 域（二维码）输出形状：与 audio/pdfs 的 output_dir 同款。"""
    raw = stored or {}
    return {"output_dir": str(raw.get("output_dir") or "")}


def life_view(stored: dict | None) -> dict:
    """life 域（人生进度）输出形状与钳制——页面与 /api/life 读到的永远是这一份形状。

    公历 `birth_day` 是唯一真源：农历录入（birth_mode=lunar）时由农历年月日**反推**
    公历写回它，缺 lunar_python 或该农历日换算不出来就留空（宁可页面说「换算不了」，
    也不悄悄拿农历数字当公历存——那会把生日算错几十年）。
    日期不接未来、岁数夹在合理区间、每周工作日 0~7，都在这唯一一道闸里。
    """
    from . import life as life_mod

    raw = dict(DEFAULTS["life"])
    raw.update(stored or {})
    mode = "lunar" if str(raw.get("birth_mode") or "").lower() == "lunar" else "solar"
    raw_year = _clamp_int(raw.get("lunar_year"), 0, date.today().year, 0)
    lunar = {
        # 0 = 还没选；1~1899 也是没选（不能把它夹成 1900——那会让「没填」与
        # 「填了 1900」分不开，还会凭空造出一个 125 岁的生日）
        "lunar_year": raw_year if raw_year >= 1900 else 0,
        "lunar_month": _clamp_int(raw.get("lunar_month"), -12, 12, 0),
        "lunar_day": _clamp_int(raw.get("lunar_day"), 0, 30, 0),
    }
    # 刚切到农历、三段还没选齐：拿已有的公历反推一份种进去。不种的话一切换生日就
    # 清空、整条轴消失（用户看到的是「我一切农历我数据没了」）
    if (mode == "lunar" and not (lunar["lunar_year"] and lunar["lunar_month"] and lunar["lunar_day"])
            and life_mod.lunar_available()):
        seed = life_mod.solar_to_lunar(raw.get("birth_day"))
        seed_year = life_mod.lunar_year_of(raw.get("birth_day"))
        if seed and seed_year:
            lunar = {"lunar_year": seed_year, "lunar_month": seed[0], "lunar_day": seed[1]}
    if mode == "lunar" and lunar["lunar_year"] and lunar["lunar_month"] and lunar["lunar_day"]:
        birth = life_mod.lunar_to_solar(lunar["lunar_year"], lunar["lunar_month"],
                                        lunar["lunar_day"])
    else:
        birth = life_mod.parse_day(raw.get("birth_day"))
    today = date.today()
    return {
        "birth_day": birth.isoformat() if birth and birth < today else "",
        "birth_mode": mode,
        **lunar,
        "urgency": bool(raw.get("urgency", DEFAULTS["life"]["urgency"])),
        "lifespan": _clamp_int(raw.get("lifespan"), 40, 120, DEFAULTS["life"]["lifespan"]),
        "retire_age": _clamp_int(raw.get("retire_age"), 40, 75, DEFAULTS["life"]["retire_age"]),
        "work_days": _clamp_int(raw.get("work_days"), 0, 7, DEFAULTS["life"]["work_days"]),
    }


def files_view(stored: dict | None) -> dict:
    """files 域（文件索引）输出形状与钳制：根目录去重限长、间隔夹回、排除去空。

    set_setting 是整域覆盖，所以所有入口（设置页整包保存 / 文件页内联配置）
    都必须先过这里再落库，形状永远只有这一份。
    """
    raw = dict(DEFAULTS["files"])
    stored = stored or {}
    raw.update(stored)
    roots, seen = [], set()
    for item in (raw.get("roots") or [])[:64]:
        text = str(item or "").strip().strip('"')
        if not text:
            continue
        key = text.lower().replace("/", "\\").rstrip("\\")
        if key in seen:
            continue
        seen.add(key)
        roots.append(text)
    # 老设置没有 content_roots：由旧的全局 index_content 一次性派生
    # （True → 所有现根开，存量行为原样迁移；新装默认空 = 内容索引关）。
    # view 不再输出 index_content——下一次保存后旧键自然消失，口径只剩按根这一份。
    if "content_roots" not in stored:
        raw["content_roots"] = list(roots) if stored.get("index_content") else []
    content_roots, seen_cr = [], set()
    for item in (raw.get("content_roots") or [])[:64]:
        text = str(item or "").strip().strip('"')
        if not text:
            continue
        key = text.lower().replace("/", "\\").rstrip("\\")
        if key in seen_cr:
            continue
        seen_cr.add(key)
        content_roots.append(text)
    excludes = []
    for item in (raw.get("custom_excludes") or [])[:100]:
        text = str(item or "").strip().lower()
        if text and text not in excludes:
            excludes.append(text)
    return {
        "roots": roots[:20],
        "auto_interval_min": _clamp_field(raw, "auto_interval_min", 0, 1440, 60),
        "custom_excludes": excludes,
        "peek_enabled": bool(raw.get("peek_enabled", True)),
        "content_roots": content_roots[:20],
        "content_budget_mb": _clamp_field(raw, "content_budget_mb", 0, 65536, 1024),
        # 热键字段原样透传：files 域是整域覆盖保存，view 不带就会被静默抹掉
        "hotkey_enabled": bool(raw.get("hotkey_enabled", True)),
        "hotkey": (str(raw.get("hotkey") or "ctrl+alt+f").strip().lower()
                   or "ctrl+alt+f"),
    }


def files_settings(storage) -> dict:
    """文件索引设置的读取口径（调用方统一走这里，别再各自读 storage）。"""
    return files_view(storage.get_setting("files", {}))


def lan_view(stored: dict | None) -> dict:
    """lan 域（局域网设备直传）输出形状与钳制。

    服务的开与关不在这里——那是运行态（vigil/lan_transfer.LanTransfer.running），
    设置只管跨重启要记住的项。set_setting 是整域覆盖，所以每次保存都先过这里。
    """
    raw = dict(DEFAULTS["lan"])
    raw.update(stored or {})
    return {
        "auto_start": bool(raw.get("auto_start", False)),
        "device_name": str(raw.get("device_name") or "").strip()[:60],
        "device_id": str(raw.get("device_id") or "").strip()[:64],
        "inbox": str(raw.get("inbox") or "").strip()[:512],
        "port": _lan_port(raw.get("port")),
        "pair_code": _lan_pair_code(raw.get("pair_code")),
    }


def _lan_port(value) -> int:
    """监听端口钳制：必须是能绑的端口，越界回落默认值。"""
    try:
        port = int(value)
    except (TypeError, ValueError):
        port = 0
    return port if 1024 <= port <= 65535 else int(DEFAULTS["lan"]["port"])


def _lan_pair_code(value) -> str:
    """配对码钳制：6 位数字，空 = 还没生成（由服务首次开启时生成并落库）。"""
    code = str(value or "").strip()
    return code if len(code) == 6 and code.isdigit() else ""


def lan_settings(storage) -> dict:
    """局域网传输设置的读取口径（调用方统一走这里）。"""
    return lan_view(storage.get_setting("lan", {}))


def proxy_view(stored: dict | None) -> dict:
    """proxy 域（网络抓包代理）输出形状与边界钳制。"""
    raw = dict(DEFAULTS["proxy"])
    raw.update(stored or {})
    host = str(raw.get("listen_host") or "0.0.0.0").strip()
    if host not in ("0.0.0.0", "127.0.0.1"):
        host = "0.0.0.0"
    umode = str(raw.get("upstream_mode") or "auto").strip().lower()
    if umode not in ("auto", "custom", "direct"):
        umode = "auto"
    stored_dict = stored if isinstance(stored, dict) else {}
    if "decrypt_mode" in stored_dict and str(stored_dict.get("decrypt_mode") or "").strip():
        raw_dmode = str(stored_dict.get("decrypt_mode")).strip().lower()
        dmode = raw_dmode if raw_dmode in ("all", "allowlist", "off") else "all"
    elif "https_decrypt" in stored_dict:
        dmode = "all" if bool(stored_dict.get("https_decrypt")) else "off"
    else:
        dmode = str(DEFAULTS["proxy"].get("decrypt_mode") or "all")
    https_decrypt = dmode != "off"
    raw_ignore = raw.get("ignore_hosts")
    ignore_hosts = (
        [str(x).strip() for x in raw_ignore if str(x).strip()]
        if isinstance(raw_ignore, list) else []
    )
    raw_allow = raw.get("allow_hosts")
    allow_hosts = (
        [str(x).strip() for x in raw_allow if str(x).strip()]
        if isinstance(raw_allow, list) else []
    )
    return {
        "listen_host": host,
        "port": _clamp_int(raw.get("port"), 1, 65535, 8888),
        "https_decrypt": https_decrypt,
        "decrypt_mode": dmode,
        "auto_sysproxy": bool(raw.get("auto_sysproxy", True)),
        "capture_lan": bool(raw.get("capture_lan", False)),
        "upstream_mode": umode,
        "upstream_url": str(raw.get("upstream_url") or "").strip()[:200],
        "ssl_insecure": bool(raw.get("ssl_insecure", True)),
        "max_flows": _clamp_int(raw.get("max_flows"), 200, 20000, 5000),
        "ignore_hosts": ignore_hosts[:200],
        "allow_hosts": allow_hosts[:200],
    }


def _clean_str_list(val, max_items: int = 200, max_len: int = 80) -> list[str]:
    if not isinstance(val, (list, tuple)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in val:
        s = str(item or "").strip()[:max_len]
        if not s:
            continue
        k = s.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(s)
        if len(out) >= max_items:
            break
    return out


def github_view(stored: dict | None) -> dict:
    """github 域输出形状：token 永不回前端，只给 has_token 标记。"""
    raw = stored or {}
    return {
        "has_token": bool(str(raw.get("token") or "").strip()),
        "auto_fetch": bool(raw.get("auto_fetch",
                                   DEFAULTS["github"]["auto_fetch"])),
        "fetch_time": _hhmm(raw.get("fetch_time")),
        "blocked_repos": _clean_str_list(raw.get("blocked_repos")),
        "blocked_owners": _clean_str_list(raw.get("blocked_owners")),
        "blocked_keywords": _clean_str_list(raw.get("blocked_keywords")),
        "sub_keywords": _clean_str_list(raw.get("sub_keywords")),
        "sub_notify": bool(raw.get("sub_notify", DEFAULTS["github"]["sub_notify"])),
        "watch_own_repos": bool(raw.get("watch_own_repos", DEFAULTS["github"]["watch_own_repos"])),
        "stale_months": _clamp_int(raw.get("stale_months", DEFAULTS["github"]["stale_months"]), 0, 60, DEFAULTS["github"]["stale_months"]),
    }


_HHMM_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


def _hhmm(value) -> str:
    """"HH:MM" 归一（补零、非法回落默认值）——面板存进去的形状在这里一次定死。"""
    m = _HHMM_RE.match(str(value or "").strip())
    if not m:
        return DEFAULTS["github"]["fetch_time"]
    return f"{min(23, int(m.group(1))):02d}:{min(59, int(m.group(2))):02d}"


def github_fetch_time(storage) -> str:
    """每日落榜的时刻（"HH:MM"）。缺字段或存过脏值都回落默认，调用方不必再校验。"""
    raw = storage.get_setting("github", {}) if storage is not None else None
    if not isinstance(raw, dict):
        raw = {}
    return _hhmm(raw.get("fetch_time", DEFAULTS["github"]["fetch_time"]))


def github_token(storage) -> str:
    """热榜抓取用的 GitHub Token（设置里填的；环境变量回落在 trending._headers）。"""
    raw = storage.get_setting("github", {}) if storage is not None else None
    if not isinstance(raw, dict):
        raw = {}
    return str(raw.get("token") or DEFAULTS["github"]["token"]).strip()[:200]


def github_auto_fetch(storage) -> bool:
    """每日自动落榜开关（缺字段回落 DEFAULTS，别在调度器里写死默认值）。"""
    raw = storage.get_setting("github", {}) if storage is not None else None
    if not isinstance(raw, dict):
        raw = {}
    return bool(raw.get("auto_fetch", DEFAULTS["github"]["auto_fetch"]))


def _ai_temperature(raw) -> float:
    """场景温度归一：<0 = 跟随动作内置值（存成 -1），否则钳到 0~1.5。"""
    try:
        t = float(raw)
    except (TypeError, ValueError):
        return -1.0
    return -1.0 if t < 0 else max(0.0, min(1.5, t))


# 思考开关三级值：auto = 跟随上一层（场景→连接→模型默认），
# on = 强制保留思考，off = 按接口约定发 thinking.type=disabled 禁用。
THINKING_VALUES = ("auto", "on", "off")


def _thinking_val(raw) -> str:
    """思考开关归一：auto / on / off（兼容布尔：True=on、False=off）。"""
    if isinstance(raw, bool):
        return "on" if raw else "off"
    s = str(raw or "").strip().lower()
    return s if s in THINKING_VALUES else "auto"


def _reasoning_effort(raw) -> str:
    value = str(raw or "").strip().lower()
    return value if value in {"low", "medium", "high", "xhigh", "max"} else ""


def _thinking_flag(raw):
    """映射到 reports 的 cfg["thinking"]：off → False，on → True，auto → None。"""
    v = _thinking_val(raw)
    return False if v == "off" else (True if v == "on" else None)


def _target_lang_val(v) -> str:
    """翻译目标语种：auto（中英互译）/ zh / en；其他值一律回落 auto。"""
    v = str(v or "auto").strip().lower()
    return v if v in ("auto", "zh", "en") else "auto"


def _translate_engine_val(raw) -> str:
    s = str(raw or "").strip().lower()
    return s if s in ("ai", "youdao", "baidu", "tencent", "google") else "ai"


_TRANSLATE_SECRET_FIELDS = {
    "youdao": ("app_secret",),
    "baidu": ("secret_key",),
    "tencent": ("secret_id", "secret_key"),
    "google": ("api_key",),
}


def _translate_providers_val(raw, *, mask_secrets: bool = False) -> dict:
    src = raw if isinstance(raw, dict) else {}
    def _d(name):
        return src.get(name) if isinstance(src.get(name), dict) else {}
    out = {
        "youdao": {
            "app_key": str(_d("youdao").get("app_key") or "").strip(),
            "app_secret": str(_d("youdao").get("app_secret") or "").strip(),
        },
        "baidu": {
            "app_id": str(_d("baidu").get("app_id") or "").strip(),
            "secret_key": str(_d("baidu").get("secret_key") or "").strip(),
        },
        "tencent": {
            "secret_id": str(_d("tencent").get("secret_id") or "").strip(),
            "secret_key": str(_d("tencent").get("secret_key") or "").strip(),
        },
        "google": {
            "api_key": str(_d("google").get("api_key") or "").strip(),
        },
    }
    if not mask_secrets:
        return out
    masked = {}
    for pname, fields in out.items():
        sec_keys = _TRANSLATE_SECRET_FIELDS.get(pname, ())
        row = {}
        for k, v in fields.items():
            if k in sec_keys:
                row[k] = ""
                row[f"has_{k}"] = bool(v)
            else:
                row[k] = v
        masked[pname] = row
    return masked


def _translate_thinking_val(raw) -> str:
    """翻译场景默认关闭，也允许自动跟随连接的思考模式。"""
    value = _thinking_val(raw)
    return value if value != "auto" or str(raw or "").strip().lower() == "auto" \
        else DEFAULTS["ai"]["translate"]["thinking"]


def ai_view(stored: dict | None, *, mask_secrets: bool = True) -> dict:
    """ai 域（SSH / 笔记 / GitHub 热榜 / 翻译 / 自动化场景）
    输出形状：类型归一 + 区间钳制。

    每个场景可选连接（connection_id，空 = 默认连接）与模型覆盖（model，
    空 = 连接自带模型），并有场景级思考开关与推理强度。"""
    raw = stored or {}

    def scene(s_raw: dict, key: str) -> dict:
        return {
            "connection_id": str(s_raw.get("connection_id") or "")[:40],
            "model": str(s_raw.get("model") or "")[:100],
            "thinking": _thinking_val(s_raw.get(
                "thinking", DEFAULTS["ai"][key].get("thinking", "auto"))),
            "reasoning_effort": _reasoning_effort(s_raw.get("reasoning_effort")),
            "system_extra": str(s_raw.get("system_extra") or "")[:4000],
            "temperature": _ai_temperature(s_raw.get("temperature")),
            # 默认值单源：未设时回落 DEFAULTS，别在 clamp 里另写魔法默认值。
            "max_tokens": _clamp_field(
                s_raw, "max_tokens", 256, 10 ** 9,
                DEFAULTS["ai"][key]["max_tokens"]),
        }

    ssh_raw = raw.get("ssh") or {}
    ssh = scene(ssh_raw, "ssh")
    ssh["screen_kb"] = _clamp_field(ssh_raw, "screen_kb", 4, 256, 32)
    ssh["agent_turns"] = _clamp_field(ssh_raw, "agent_turns", 0, 50, 0)
    notes_raw = raw.get("notes") or {}
    notes = scene(notes_raw, "notes")
    notes["copilot_rounds"] = _clamp_field(notes_raw, "copilot_rounds", 0, 50, 0)
    notes["copilot_tool_calls"] = _clamp_field(notes_raw, "copilot_tool_calls", 0, 120, 0)
    auto_raw = raw.get("auto") or {}
    auto = scene(auto_raw, "auto")
    # 自动化 AI 的五个可调上限：0 = 引擎内置（见 int_limit），钳制区间与
    # api.settings._save_ai_settings 保持一致
    auto.update({
        "timeout_sec": _clamp_field(auto_raw, "timeout_sec", 0, 600, 0),
        "tool_calls": _clamp_field(auto_raw, "tool_calls", 0, 120, 0),
        "tool_turns": _clamp_field(auto_raw, "tool_turns", 0, 50, 0),
        "flow_turns": _clamp_field(auto_raw, "flow_turns", 0, 30, 0),
        "max_repairs": _clamp_field(auto_raw, "max_repairs", 0, 10, 0),
        # 节点/连线数量闸（0 = 内置 30/60；区间与 auto_engine 的硬顶一致）
        "max_nodes": _clamp_field(auto_raw, "max_nodes", 0, 200, 0),
        "max_edges": _clamp_field(auto_raw, "max_edges", 0, 400, 0),
    })
    return {"ssh": ssh,
            "notes": notes,
            "github": scene(raw.get("github") or {}, "github"),
            "files": scene(raw.get("files") or {}, "files"),
            "git": scene(raw.get("git") or {}, "git"),
            "inbox": scene(raw.get("inbox") or {}, "inbox"),
            "translate": dict(scene(raw.get("translate") or {}, "translate"),
                              target_lang=_target_lang_val(
                                  (raw.get("translate") or {}).get("target_lang")),
                              thinking=_translate_thinking_val(
                                  (raw.get("translate") or {}).get("thinking")),
                              ocr_format=bool((raw.get("translate") or {}).get(
                                  "ocr_format", DEFAULTS["ai"]["translate"]["ocr_format"])),
                              engine=_translate_engine_val(
                                  (raw.get("translate") or {}).get("engine")),
                              providers=_translate_providers_val(
                                  (raw.get("translate") or {}).get("providers"),
                                  mask_secrets=mask_secrets)),
            "auto": auto}


def context_settings(storage) -> dict:
    """会话上下文预算（llm 域原值）：`{max_context, compress_at}`，0 = 未启用。

    带会话记忆的 AI 链都从这里取数，判定与压缩一律交给 `context_budget`——
    临界比例、保底尾块这些口径只在那一个模块里算，别再在各域里各写一份。
    """
    reg = llm_registry(storage)
    return {
        "max_context": _clamp_field(reg, "max_context", 0, 10 ** 9, 0),
        "compress_at": _clamp_field(reg, "compress_at", 0, 10 ** 9, 0),
    }


def int_limit(scene: dict | None, key: str, default: int) -> int:
    """场景设置里的一个「上限」；**0 / 缺省 = 用 default（引擎内置值）**。

    把 0 当「没设」是刻意的：默认行为必须和没有这个设置时一模一样，用户想放开
    或收紧再填数字。自动化 AI 的 `auto_engine.limit_of` 复用本函数——别在域里另写 int 兜底。
    """
    try:
        value = int((scene or {}).get(key) or 0)
    except (TypeError, ValueError):
        value = 0
    return value or default


def ai_scene_settings(storage, scene: str) -> dict:
    """调用方入口（api_ssh / api_ai）：场景 AI 设置。

    max_tokens 跟随设置页全局 Max Tokens：场景值只抬高、绝不压低全局
    （否则用户设了 131072 仍会被场景默认 4000/16000 顶掉）。
    全局调用参数在 llm 域（连接注册表），旧 report.llm 值只作回落。
    """
    out = ai_view(storage.get_setting("ai", {}), mask_secrets=False).get(scene) or {}
    # 只跟「用户显式设过的」全局 Max Tokens 抬高：全局默认 4096 不参与，
    # 否则场景设的 1500/2048 会被默认值反向顶掉（旧语义：未设 = 不抬）。
    raw = storage.get_setting("llm", {}) or {}
    g = raw.get("max_tokens") if isinstance(raw, dict) else None
    if g is None:
        g = (_legacy_llm(storage) or {}).get("max_tokens")
    try:
        g = int(g or 0)
    except (TypeError, ValueError):
        g = 0
    if g > 0:
        out["max_tokens"] = max(int(out.get("max_tokens") or 0), g)
    return out


def scene_llm_params(storage, scene: str, *, temp_fallback: float,
                     tokens_fallback: int) -> tuple:
    """场景 → llm_call 的 (temperature, max_tokens)。

    温度 -1 / 未设 = 用调用方的内置默认（设置页 hint 承诺的「跟随内置」）；
    输出上限走 ai_scene_settings（已含「只抬高不压低全局」），场景没给有效值
    才回落调用方内置。返回值直接透传 llm_call 的同名参数——用户设什么用什么，
    调用方不许再写死盖掉（2026-10-20 用户反馈「一切按照我的设置来」）。
    """
    s = ai_scene_settings(storage, scene)
    try:
        t = float(s.get("temperature"))
    except (TypeError, ValueError):
        t = -1.0
    temperature = temp_fallback if t < 0 else t
    try:
        n = int(s.get("max_tokens") or 0)
    except (TypeError, ValueError):
        n = 0
    max_tokens = tokens_fallback if n <= 0 else n
    return temperature, max_tokens


def mobile_settings(storage) -> dict:
    """手机伴侣服务设置（含持久化 pc_id，首次访问自动生成一次）。"""
    import os
    import uuid

    raw = storage.get_setting("mobile", {}) if storage is not None else {}
    cfg = merge_defaults("mobile", raw if isinstance(raw, dict) else {})
    changed = False
    if not str(cfg.get("pc_id") or "").strip():
        cfg["pc_id"] = uuid.uuid4().hex[:16]
        changed = True
    if not str(cfg.get("device_name") or "").strip():
        cfg["device_name"] = (os.environ.get("COMPUTERNAME") or "日迹电脑")[:40]
    cfg["port"] = _clamp_int(cfg.get("port"), 1024, 65535, 18689)
    cfg["discovery_port"] = _clamp_int(cfg.get("discovery_port"), 1024, 65535, 18688)
    cfg["auto_start"] = bool(cfg.get("auto_start", True))
    cfg["allow_remote"] = bool(cfg.get("allow_remote", False))
    roots = cfg.get("browse_roots")
    cfg["browse_roots"] = roots if isinstance(roots, list) else []
    if changed and storage is not None:
        try:
            stored = dict(raw) if isinstance(raw, dict) else {}
            stored["pc_id"] = cfg["pc_id"]
            storage.set_setting("mobile", stored)
        except Exception as exc:
            log.warning("保存手机伴侣 pc_id 失败：%s", exc)
    return cfg
