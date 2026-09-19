# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：Vigil 桌面端单 exe。

用法：
    python -m PyInstaller vigil_desktop.spec --noconfirm
产物：dist/Vigil.exe（免安装，前端已内嵌）
"""
import os
import re
import sys

block_cipher = None
ROOT = os.path.abspath(SPECPATH)
sys.path.insert(0, ROOT)
from vigil import __version__  # noqa: E402  版本号单一来源

# 生成 VSVersionInfo，让 exe 属性里能看到产品名/版本（资源写入 build/ 临时文件）
ver_parts = [int(p) for p in re.findall(r"\d+", __version__)[:4]]
ver_tuple = tuple(ver_parts + [0] * (4 - len(ver_parts)))
os.makedirs(os.path.join(ROOT, "build"), exist_ok=True)
version_file = os.path.join(ROOT, "build", "version_info.txt")
with open(version_file, "w", encoding="utf-8") as f:
    f.write(f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={ver_tuple!r},
    prodvers={ver_tuple!r},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('080404b0', [
        StringStruct('CompanyName', 'Vigil'),
        StringStruct('FileDescription', 'Vigil 日报助手'),
        StringStruct('FileVersion', '{__version__}'),
        StringStruct('InternalName', 'Vigil'),
        StringStruct('OriginalFilename', 'Vigil.exe'),
        StringStruct('ProductName', 'Vigil 日报助手'),
        StringStruct('ProductVersion', '{__version__}')
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)""")

a = Analysis(
    [os.path.join(ROOT, "desktop.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[(os.path.join(ROOT, "vigil", "static"), "vigil/static")],
    hiddenimports=[
        "webview.platforms.edgechromium",  # Windows WebView2 后端
        "pystray._win32",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="Vigil",
    version=version_file,
    icon=os.path.join(ROOT, "assets", "vigil.ico"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,       # 无黑窗
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
