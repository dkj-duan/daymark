# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：Daymark 桌面端目录模式（onedir）。

用法：
    python -m PyInstaller vigil_desktop.spec --noconfirm
产物：dist/Daymark/（Daymark.exe + _internal 运行库，由 Inno Setup 整个打进安装包）

不用单文件（onefile）的原因：onefile 每次启动把运行时解压到 %TEMP%\_MEIxxxx、
退出再删除，升级重启的瞬间会出现解压目录被提前回收的竞态，弹
「Failed to load Python DLL」错误；目录模式直接从安装目录运行，无解压、
启动更快，该类报错根除。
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
        StringStruct('CompanyName', 'Daymark'),
        StringStruct('FileDescription', '日迹 Daymark'),
        StringStruct('FileVersion', '{__version__}'),
        StringStruct('InternalName', 'Daymark'),
        StringStruct('OriginalFilename', 'Daymark.exe'),
        StringStruct('ProductName', '日迹 Daymark'),
        StringStruct('ProductVersion', '{__version__}')
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)""")

# 去水印/旧照修复/抠图 AI 模型（models/*.onnx）与协议文件：存在才打进安装包——
# 模型不入 git（超 Gitee 单文件限制），发布前放 <repo>/models/ 即可。
# 缺失时打包照常成功，对应 AI 能力自动降级并提示。
# *.LICENSE / NOTICE.md 必须随包，满足第三方开源模型再分发署名要求。
#
# 打包模式（环境变量 VIGIL_PACK_MODE，默认 full）：
#   full — 离线完整包：全部模型随包（LaMa/抠图/清晰化/上色/人脸增强/人脸检测），
#          供无网络环境分发。
#   lite — 轻量包：带人脸检测 + LaMa/抠图/清晰化（约 530MB），剔除上色与
#          人脸增强；上色仍可在应用内按需下载，人脸增强关闭。
#   slim — 精简包（pack.cmd 默认项）：只带人脸检测 yunet_face.onnx（0.2MB），
#          前四个大模型支持应用内「按需下载」（落 <数据目录>/bin/）；
#          人脸增强（GFPGAN）不开放下载，slim 下自动关闭。
#   注意：人声分离模型 htdemucs.onnx 任何包都不带，界面按需下载。
PACK_MODE = os.environ.get("VIGIL_PACK_MODE", "full").strip().lower() or "full"
if PACK_MODE not in ("full", "lite", "slim"):
    PACK_MODE = "full"
print(f"[spec] 打包模式：{PACK_MODE.upper()}"
      + {"full": "（离线完整包：全部模型随包）",
         "lite": "（轻量包：带修补/抠图/清晰化，不含上色/人脸增强）",
         "slim": "（精简包：仅人脸检测随包，大模型应用内按需下载）"}[PACK_MODE])

_pack_mode_file = os.path.join(ROOT, "build", "pack_mode.txt")
with open(_pack_mode_file, "w", encoding="utf-8", newline="\n") as f:
    f.write(PACK_MODE + "\n")

_datas = [
    (_pack_mode_file, "."),
    (os.path.join(ROOT, "vigil", "static"), "vigil/static"),
    (os.path.join(ROOT, "assets", "daymark-icon.png"), "assets"),
    (os.path.join(ROOT, "assets", "vigil.ico"), "assets"),
]
_MODELS = ["yunet_face.onnx"]
if PACK_MODE != "slim":
    _MODELS += ["lama_fp32.onnx", "realesrgan_x4.onnx", "u2net_human_seg.onnx"]
if PACK_MODE == "full":
    _MODELS += ["colorize.onnx", "gfpgan_v1.4.onnx"]
for _model in _MODELS:
    _mp = os.path.join(ROOT, "models", _model)
    if os.path.isfile(_mp):
        _datas.append((_mp, "."))
    else:
        print(f"[spec] 警告：models/{_model} 不存在，安装包将不含该随包模型（可应用内补装的仍可下载）")
# 第三方协议与说明（与权重同级分发，法律上必须带上）
# AI 推理运行时：onnxruntime 不在 desktop.py 的显式 import 链上（运行时按需
# import），PyInstaller 仅凭自动探测偶尔收集不到原生 DLL（capi/*.dll、
# *pyd）——包里缺了它，AI 能力全部报「引擎未就绪」。这里显式收集：
# 构建环境装了就打包；没装只警告不阻断（与 models 同一降级策略）。
_binaries = []
try:
    from PyInstaller.utils.hooks import collect_dynamic_libs
    _binaries += collect_dynamic_libs("onnxruntime")
    if not _binaries:
        print("[spec] 警告：构建环境未安装 onnxruntime，安装包的 AI 能力"
              "（去水印/抠图/上色/修复）将不可用。"
              "打包机先执行 pip install -r requirements-desktop.txt")
except ImportError:
    print("[spec] 警告：构建环境未安装 onnxruntime，安装包的 AI 能力"
          "（去水印/抠图/上色/修复）将不可用。"
          "打包机先执行 pip install -r requirements-desktop.txt")

# 截图 OCR 本地引擎：rapidocr-onnxruntime 自带 PaddleOCR 模型文件与配置，
# 必须随包收数据文件与子模块，否则装好的桌面版截图识字直接缺引擎。
_rapid_hidden = []
try:
    from PyInstaller.utils.hooks import collect_data_files, collect_submodules
    _rapid_datas = collect_data_files("rapidocr_onnxruntime")
    if _rapid_datas:
        _datas += _rapid_datas
        _rapid_hidden = collect_submodules("rapidocr_onnxruntime")
        print(f"[spec] rapidocr 模型文件已收包（{len(_rapid_datas)} 个）")
    else:
        print("[spec] 警告：构建环境未安装 rapidocr-onnxruntime，"
              "安装包的截图识字将只剩系统 OCR 兜底。")
except ImportError:
    print("[spec] 警告：构建环境未安装 rapidocr-onnxruntime，"
          "安装包的截图识字将只剩系统 OCR 兜底。")

# 录屏扬声器：PyAudioWPatch（WASAPI loopback）运行时按需 import，
# 必须显式收集模块 + 原生 PortAudio DLL，否则安装包里勾选「扬声器」报缺组件。
_audio_hidden = []
try:
    from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules
    _audio_libs = collect_dynamic_libs("pyaudiowpatch") or collect_dynamic_libs("pyaudio")
    if _audio_libs:
        _binaries += _audio_libs
    _audio_hidden = collect_submodules("pyaudiowpatch")
    print(f"[spec] pyaudiowpatch 已收集（libs={len(_audio_libs)}, subs={len(_audio_hidden)}）")
except ImportError:
    print("[spec] 警告：构建环境未安装 PyAudioWPatch，"
          "安装包将无法录制扬声器（麦克风仍可用）。"
          "打包机先执行 pip install -r requirements-desktop.txt")

# 录屏/视频 FFmpeg：imageio-ffmpeg 的 PyInstaller hook 会自动把其
# imageio_ffmpeg/binaries/ffmpeg-*.exe 收进包（约 100MB）。
# 不要再往 _binaries 塞第二份到 bin/——那样一份包里有 200MB 重复 ffmpeg，
# 而 find_ffmpeg 最终走 imageio_ffmpeg.get_ffmpeg_exe() 定位这一份。
import importlib.util as _ilu_ff
if _ilu_ff.find_spec("imageio_ffmpeg") is not None:
    print("[spec] ffmpeg 由 imageio_ffmpeg hook 随包提供（单份，去重后省约 100MB）")
else:
    print("[spec] 警告：构建环境未安装 imageio-ffmpeg，"
          "安装包的录屏/视频处理需运行时一键安装 FFmpeg")

# 网络抓包引擎：mitmproxy 运行时按需 import，构建环境装了就一并收包。
_mitm_hidden = []
try:
    from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules
    import importlib.util as _ilu
    if _ilu.find_spec("mitmproxy") is not None:
        _mitm_hidden = collect_submodules("mitmproxy")
        _datas += collect_data_files("mitmproxy")
        for _pkg in ("mitmproxy_rs", "mitmproxy_windows", "aioquic", "brotli", "zstandard"):
            if _ilu.find_spec(_pkg) is not None:
                _binaries += collect_dynamic_libs(_pkg)
                _datas += collect_data_files(_pkg)
                _mitm_hidden += collect_submodules(_pkg)
        print(f"[spec] mitmproxy 已收集（hidden={len(_mitm_hidden)}）")
    else:
        print("[spec] 提示：构建环境未安装 mitmproxy，安装包网络抓包需运行时补装或安装完整包")
except Exception as _e:
    print(f"[spec] 提示：收集 mitmproxy 跳过（{_e}）")

# 扩展文件预览可选包（xlrd / olefile / py7zr / pillow_heif）：构建环境装了就一并收包，
# 缺失时自动降级不阻断打包。
_preview_hidden = []
try:
    from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules
    import importlib.util as _ilu_pv
    for _pkg in ("xlrd", "olefile", "py7zr", "pillow_heif"):
        if _ilu_pv.find_spec(_pkg) is not None:
            _preview_hidden += collect_submodules(_pkg)
            if _pkg in ("pillow_heif", "py7zr"):
                _binaries += collect_dynamic_libs(_pkg)
    if _ilu_pv.find_spec("pillow_heif") is not None:
        _binaries += collect_dynamic_libs("_pillow_heif")
except Exception as _e:
    print(f"[spec] 提示：收集扩展预览依赖跳过（{_e}）")

_models_dir = os.path.join(ROOT, "models")
if os.path.isdir(_models_dir):
    for _name in os.listdir(_models_dir):
        # .LICENSE 仅几 KB，全部随包保留——lite 下未随包的模型支持应用内下载，
        # 下载后的权重同样需要对应开源许可文本；NOTICE.md / LICENSE 总是随包。
        if _name.endswith(".LICENSE") or _name in ("NOTICE.md", "LICENSE"):
            _datas.append((os.path.join(_models_dir, _name), "."))

a = Analysis(
    [os.path.join(ROOT, "desktop.py")],
    pathex=[ROOT],
    binaries=_binaries,
    datas=_datas,
    hiddenimports=[
        "webview.platforms.edgechromium",  # Windows WebView2 后端
        "pystray._win32",
        # 笔记云同步：oss2 在 cloud.py 里按需 import，显式声明防止打包漏掉
        "oss2",
        "crcmod",
        "requests",
        # AI 推理运行时：desktop.py 按需 import，显式声明防漏
        "onnxruntime",
        # 截图 OCR 本地引擎（按需 import，防漏；模型数据在上方 collect）
        "rapidocr_onnxruntime",
        *_rapid_hidden,
        # 录屏扬声器（WASAPI loopback，运行时 import）
        "pyaudiowpatch",
        *_audio_hidden,
        # FFmpeg 定位：pip 一键装后 find_ffmpeg 会 import imageio_ffmpeg
        "imageio_ffmpeg",
        # 网络抓包引擎（mitmproxy，按需 import）
        *_mitm_hidden,
        # 扩展文件预览（xlrd / olefile / py7zr / pillow_heif）
        *_preview_hidden,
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
    [],
    exclude_binaries=True,  # onedir：二进制与数据交给下面的 COLLECT 落盘
    name="Daymark",
    version=version_file,
    icon=os.path.join(ROOT, "assets", "vigil.ico"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    console=False,       # 无黑窗
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# 目录模式产物：dist/Daymark/{Daymark.exe, _internal/...}，整体进安装包
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Daymark",
)
