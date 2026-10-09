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

from typing import Any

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
    "ssh": {
        "quick_hotkey_enabled": True,
        "quick_hotkey": "ctrl+alt+s",
    },
    "report": {
        "hotkey_enabled": True,
        "hotkey": "ctrl+alt+d",
        # daily_time / weekly_* / template / email 等见 reports.report_settings
    },
    "llm": {
        "enabled": False,
        "provider": "deepseek",
        "base_url": "",
        "model": "",
        "api_key": "",
        "temperature": 0.3,
        "max_tokens": 4096,
        "timeout_sec": 30,
        "segmented": False,
        "persona_role": "",
        "persona_audience": "",
        "persona_style": "",
        "system_extra": "",
        "examples": "",
    },
    "ai": {
        # 场景级 AI 设置（区别于 llm 域的共用连接）：人设追加 / 温度 / 输出上限。
        # temperature < 0（默认 -1）= 跟随各动作内置值（notes 各动作 0.2~0.6，ssh 0.4）。
        "ssh": {"system_extra": "", "temperature": -1, "max_tokens": 4000},
        "notes": {"system_extra": "", "temperature": -1, "max_tokens": 4000},
        # novel 场景：写手/评审分模型、循环轮次、工具与润色开关（智能体）
        "novel": {"system_extra": "", "temperature": -1, "max_tokens": 16000,
                  "model": "", "review_model": "", "loop_rounds": 3,
                  "review_extra": "", "auto_polish": True,
                  "tools_enabled": True},
    },
    "notify": {
        "toast": True,
        "desktop_popup": True,
        "webhooks": [],
        "email": {},
    },
    "images": {
        "output_dir": "",
    },
    "videos": {
        "ffmpeg_path": "",
        "output_dir": "",
    },
    "record": {
        "output_dir": "",          # 用户选定目录；空 = 数据目录 records/
        "mode": "screen",          # screen / region（上次用的，热键复用）
        "monitor": -1,             # -1 整个虚拟桌面，>=0 显示器索引
        "fps": 30,                 # 15/24/25/30/60
        "delay": 3,                # 倒计时秒数 0-30
        "mic": False,
        "mic_device": "",
        "window_hwnd": 0,          # 窗口模式：上次录的窗口句柄
        "speaker": False,          # 系统声音（WASAPI loopback）
        "show_cursor": True,       # 操作录制：鼠标高亮圈
        "show_click": True,        # 操作录制：点击高亮（半透明圆，淡出）
        "show_keys": True,         # 操作录制：按键气泡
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
        "activity_enabled": True,      # 时间追踪总开关
        "paused": False,               # 一键暂停（应急/隐私，两项采集都停）
        "interval_sec": 60,            # 截屏间隔 2-60（默认拉满：OCR 单帧数秒，5s 会追不上）
        "idle_skip": True,             # 空闲/锁屏期间不截屏不计时
        "idle_timeout_sec": 300,       # 判定空闲的无输入秒数 60-3600
        "jpeg_quality": 45,            # 存档画质 30-85
        "max_width": 1680,             # 存档宽度上限 960-3840
        "dedupe_threshold": 4,         # dhash 汉明距离 ≤ 阈值视为画面未变 0-16
        "ocr_enabled": True,           # 帧文字识别（需 RapidOCR，可降级）
        "ocr_game_skip": True,         # 前台全屏/游戏进程时跳过该帧识别（画面照存）
        "image_keep_days": 7,          # 图片保留 1-90 天（行与文字另算）
        "text_keep_days": 180,         # 帧行与文字保留 7-3650 天
        "activity_interval_sec": 5,    # 前台采样间隔 2-120
        "activity_keep_days": 365,     # 活动区间保留 30-3650 天
        "excluded_apps": [],           # 排除进程名（子串匹配，不区分大小写）
    },
    "snips": {
        "enabled": True,               # 截图 OCR 后自动入库（可全文检索）
        "keep_days": 180,              # 入库截图保留天数，0 = 永久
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
    """前端 LLM 表单形状：补默认 + 脱敏。"""
    llm = merge_defaults("llm", raw or {})
    if llm.get("api_key"):
        llm["has_key"] = True
        llm["api_key"] = ""
    else:
        llm["has_key"] = False
        llm["api_key"] = ""
    return llm


def app_view(stored: dict | None) -> dict:
    raw = stored or {}
    return {
        "hotkey_enabled": bool(raw.get("hotkey_enabled", True)),
        "hotkey": str(raw.get("hotkey") or "ctrl+alt+h"),
        "palette_hotkey_enabled": bool(raw.get("palette_hotkey_enabled", True)),
        "palette_hotkey": str(raw.get("palette_hotkey") or "ctrl+k"),
        "snip_hotkey_enabled": bool(raw.get("snip_hotkey_enabled", True)),
        "snip_hotkey": str(raw.get("snip_hotkey") or "ctrl+shift+s"),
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
    return {"output_dir": str(raw.get("output_dir") or "")}


def videos_view(stored: dict | None) -> dict:
    raw = stored or {}
    return {
        "ffmpeg_path": str(raw.get("ffmpeg_path") or ""),
        "output_dir": str(raw.get("output_dir") or ""),
    }


def record_view(stored: dict | None) -> dict:
    raw = stored or {}
    mode = str(raw.get("mode") or "screen")
    try:
        fps = int(raw.get("fps") or 30)
    except (TypeError, ValueError):
        fps = 30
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
        "fps": fps if fps in (15, 24, 25, 30, 60) else 30,
        "delay": delay,
        "mic": bool(raw.get("mic")),
        "mic_device": str(raw.get("mic_device") or ""),
        "window_hwnd": int(raw.get("window_hwnd") or 0),
        "speaker": bool(raw.get("speaker")),
        "show_cursor": bool(raw.get("show_cursor", True)),
        "show_click": bool(raw.get("show_click", True)),
        "show_keys": bool(raw.get("show_keys", True)),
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
        "activity_enabled": bool(raw.get("activity_enabled", True)),
        "paused": bool(raw.get("paused")),
        "interval_sec": _clamp_field(raw, "interval_sec", 2, 60, 60),
        "idle_skip": bool(raw.get("idle_skip", True)),
        "idle_timeout_sec": _clamp_field(raw, "idle_timeout_sec", 60, 3600, 300),
        "jpeg_quality": _clamp_field(raw, "jpeg_quality", 30, 85, 45),
        "max_width": _clamp_field(raw, "max_width", 960, 3840, 1680),
        "dedupe_threshold": _clamp_field(raw, "dedupe_threshold", 0, 16, 4),
        "ocr_enabled": bool(raw.get("ocr_enabled", True)),
        "ocr_game_skip": bool(raw.get("ocr_game_skip", True)),
        "image_keep_days": _clamp_field(raw, "image_keep_days", 1, 90, 7),
        "text_keep_days": _clamp_field(raw, "text_keep_days", 7, 3650, 180),
        "activity_interval_sec": _clamp_field(raw, "activity_interval_sec", 2, 120, 5),
        "activity_keep_days": _clamp_field(raw, "activity_keep_days", 30, 3650, 365),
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


def snips_view(stored: dict | None) -> dict:
    """snips 域（截图库）输出形状：入库开关 + 保留期（0 = 永久）。"""
    raw = stored or {}
    return {
        "enabled": bool(raw.get("enabled", True)),
        "keep_days": _clamp_field(raw, "keep_days", 0, 3650, 180),
    }


def _ai_temperature(raw) -> float:
    """场景温度归一：<0 = 跟随动作内置值（存成 -1），否则钳到 0~1.5。"""
    try:
        t = float(raw)
    except (TypeError, ValueError):
        return -1.0
    return -1.0 if t < 0 else max(0.0, min(1.5, t))


def _merge_novel(novel_raw: dict | None) -> dict:
    """novel 场景正文生成量大，未显式设置 max_tokens 时默认 16000。"""
    n = dict(novel_raw or {})
    if n.get("max_tokens") is None:
        n["max_tokens"] = 16000
    return n


def ai_view(stored: dict | None) -> dict:
    """ai 域（SSH / 笔记 / 小说三个场景）输出形状：类型归一 + 区间钳制。

    novel 场景多出智能体字段：分角色模型、评审轮次、评审附加要求、
    润色与工具开关——空 model = 跟随全局。"""
    raw = stored or {}

    def scene(s_raw: dict) -> dict:
        return {
            "system_extra": str(s_raw.get("system_extra") or "")[:4000],
            "temperature": _ai_temperature(s_raw.get("temperature")),
            "max_tokens": _clamp_field(s_raw, "max_tokens", 256, 10 ** 9, 4000),
        }

    novel_raw = _merge_novel(raw.get("novel"))
    novel = scene(novel_raw)
    novel.update({
        "model": str(novel_raw.get("model") or "")[:100],
        "review_model": str(novel_raw.get("review_model") or "")[:100],
        "loop_rounds": _clamp_field(novel_raw, "loop_rounds", 1, 10, 3),
        "review_extra": str(novel_raw.get("review_extra") or "")[:4000],
        "auto_polish": bool(novel_raw.get("auto_polish", True)),
        "tools_enabled": bool(novel_raw.get("tools_enabled", True)),
    })
    return {"ssh": scene(raw.get("ssh") or {}),
            "notes": scene(raw.get("notes") or {}),
            "novel": novel}


def ai_scene_settings(storage, scene: str) -> dict:
    """调用方入口（api_ssh / api_ai / api_novels）：场景 AI 设置。

    max_tokens 跟随设置页全局 Max Tokens：场景值只抬高、绝不压低全局
    （否则用户设了 131072 仍会被场景默认 4000/16000 顶掉）。
    全局 LLM 存在 report.llm 域（与周报共用连接），不是顶层 llm。
    """
    out = ai_view(storage.get_setting("ai", {})).get(scene) or {}
    rep = storage.get_setting("report", {}) or {}
    g = 0
    try:
        g = int((rep.get("llm") or {}).get("max_tokens") or 0)
    except (TypeError, ValueError):
        g = 0
    if g > 0:
        out["max_tokens"] = max(int(out.get("max_tokens") or 0), g)
    return out
