# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：Vigil 桌面端单 exe。

用法：
    cd F:/dkj/project/create
    pyinstaller vigil_desktop.spec --noconfirm
产物：dist/Vigil.exe（免安装，前端已内嵌）
"""
import os

block_cipher = None
ROOT = os.path.abspath(SPECPATH)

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
