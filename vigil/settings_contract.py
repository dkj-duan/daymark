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
        "show_click": True,        # 操作录制：点击涟漪
        "show_keys": True,         # 操作录制：按键气泡
        "record_hotkey": "ctrl+alt+r",
        "record_hotkey_enabled": True,
    },
    "profile": {
        "name": "",
        "avatar": "",
        "avatar_rev": 0,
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
