"""开机自启动：读写 HKCU Run 注册表键（仅 Windows，无需管理员权限）。

与 Inno Setup 安装器的 autostart 任务使用同一个键值名（Daymark），
安装时勾选的自启与这里的开关状态互通；并兼容迁移旧版 Vigil 键值。
"""
import os
import sys

from .paths import repo_root

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE_NAME = "Daymark"
_LEGACY_VALUE_NAME = "Vigil"


def supported() -> bool:
    return os.name == "nt"


def _command() -> str:
    """自启动命令。默认直接打开主窗口（不带 --tray），开机即可进入界面。"""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    root = repo_root()
    desktop_py = os.path.join(root, "desktop.py")
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    py = pythonw if os.path.isfile(pythonw) else sys.executable
    return f'"{py}" "{desktop_py}" --desktop'


def _has_value(key, name: str) -> bool:
    import winreg
    try:
        winreg.QueryValueEx(key, name)
        return True
    except OSError:
        return False


def is_enabled(value_name: str = _VALUE_NAME) -> bool:
    if not supported():
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            if _has_value(k, value_name):
                return True
            if value_name == _VALUE_NAME and _has_value(k, _LEGACY_VALUE_NAME):
                return True
        return False
    except OSError:
        return False


def set_enabled(enabled: bool, value_name: str = _VALUE_NAME) -> bool:
    """写入/删除自启动键。返回是否成功（不支持的平台返回 False）。"""
    if not supported():
        return False
    import winreg
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            if enabled:
                winreg.SetValueEx(k, value_name, 0, winreg.REG_SZ, _command())
                if value_name == _VALUE_NAME:
                    try:
                        winreg.DeleteValue(k, _LEGACY_VALUE_NAME)
                    except FileNotFoundError:
                        pass
            else:
                try:
                    winreg.DeleteValue(k, value_name)
                except FileNotFoundError:
                    pass
                if value_name == _VALUE_NAME:
                    try:
                        winreg.DeleteValue(k, _LEGACY_VALUE_NAME)
                    except FileNotFoundError:
                        pass
        return True
    except OSError:
        return False
