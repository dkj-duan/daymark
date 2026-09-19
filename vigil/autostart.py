"""开机自启动：读写 HKCU Run 注册表键（仅 Windows，无需管理员权限）。

与 Inno Setup 安装器的 autostart 任务使用同一个键值名（Vigil），
安装时勾选的自启与这里的开关状态互通。
"""
import os
import sys

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE_NAME = "Vigil"


def supported() -> bool:
    return os.name == "nt"


def _command() -> str:
    """自启动命令。启动即隐藏到托盘（--tray），保持监控常驻。"""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --tray'
    app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    desktop_py = os.path.join(app_dir, "desktop.py")
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    py = pythonw if os.path.isfile(pythonw) else sys.executable
    return f'"{py}" "{desktop_py}" --desktop --tray'


def is_enabled(value_name: str = _VALUE_NAME) -> bool:
    if not supported():
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            winreg.QueryValueEx(k, value_name)
        return True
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
            else:
                try:
                    winreg.DeleteValue(k, value_name)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
