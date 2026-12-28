#!/usr/bin/env python3
"""一键发布：改版本号 → 打包 → 生成更新清单（含 sha256）。版本号自己填。

用法：
    python tools/release.py 1.0.4
    python tools/release.py 1.0.4 --slim           # 精简包（仅人脸检测随包，大模型按需下载）
    python tools/release.py 1.0.4 --lite           # 轻量包（带修补/抠图/清晰化，不含上色/人脸增强）
    python tools/release.py 1.0.4 --notes "修复升级流程"
    python tools/release.py 1.0.4 --dry-run        # 只打印将执行的步骤，不动任何文件

脚本做三件事（失败即停，版本号新于当前才允许）：
    1. 把 vigil/__init__.py 的 __version__ 改成指定版本；
    2. 依次执行前端构建 → PyInstaller 打包 → Inno Setup 编译安装包
       （与 build_desktop.bat 相同步骤）；
    3. 调 make_manifest.py 生成 update.json（自动按安装包算 sha256）。

打包解释器优先 `.venv-desktop\Scripts\python.exe`（与 build_desktop.bat 同一
环境，keyboard 等桌面依赖都在里面），没有 venv 才退回当前解释器——用全局
Python 调它打出来的包会静默缺桌面依赖（2026-11-06 真实踩坑）。

`--slim`（精简包）与 `--lite`（轻量包）都与完整包并列独立分发：
精简包安装包 `DaymarkSetup-slim-<版本>.exe`、清单 `update-slim.json`；
轻量包安装包 `DaymarkSetup-lite-<版本>.exe`、清单 `update-lite.json`。
两者**都不会改动 update.json**（应用内自动更新只读 update.json），
也不会把已装完整版自动换成精简/轻量版。

剩下两步必须人工完成，顺序不能反：
    1. 到 Gitee 发发行版：标签 v<版本>，附件上传对应的安装包；
    2. 确认附件就位后，再提交并推送清单（完整包 update.json / 轻量包
       update-lite.json）和版本号改动 —— update.json 一推出去，所有已装
       应用立刻就能看到新版本并开始下载，附件没传好就会 404。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from shutil import which

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INIT_PY = os.path.join(ROOT, "vigil", "__init__.py")
MANIFEST_PY = os.path.join(ROOT, "tools", "make_manifest.py")
RELEASE_DATA = os.path.join(ROOT, "frontend", "scripts", "release-data.mjs")
PACKAGE_VERSION = os.path.join(ROOT, "tools", "verify_package_version.ps1")

# 脚本节点捆绑的内嵌 Python（与应用同 3.11 系；PSF 许可允许再分发）。
# zip 缓存在 build/ 下，重复打包不重复下载。
PYTHON_EMBED_VERSION = "3.11.9"
PYTHON_EMBED_URL = ("https://www.python.org/ftp/python/{ver}/"
                    "python-{ver}-embed-amd64.zip")


def run(cmd, cwd=None):
    """执行命令，非零退出码即终止脚本。"""
    printable = " ".join(cmd) if isinstance(cmd, list) else cmd
    print(f"\n+ {printable}")
    r = subprocess.run(cmd, cwd=cwd or ROOT, shell=isinstance(cmd, str))
    if r.returncode != 0:
        sys.exit(f"✗ 命令失败（退出码 {r.returncode}）：{printable}")


def verify_package_version(path: str, version: str) -> None:
    run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         PACKAGE_VERSION, "-Path", path, "-Expected", version])


def read_current_version() -> str:
    try:
        with open(INIT_PY, encoding="utf-8") as f:
            m = re.search(r'__version__ = "([^"]+)"', f.read())
    except OSError:
        sys.exit(f"✗ 读不到 {INIT_PY}")
    if not m:
        sys.exit("✗ vigil/__init__.py 中未找到 __version__ 定义")
    return m.group(1)


def set_version(new_ver: str):
    with open(INIT_PY, encoding="utf-8") as f:
        src = f.read()
    src, n = re.subn(r'__version__ = "[^"]+"', f'__version__ = "{new_ver}"', src)
    if n != 1:
        sys.exit("✗ vigil/__init__.py 中未找到唯一的 __version__ 定义")
    with open(INIT_PY, "w", encoding="utf-8", newline="\n") as f:
        f.write(src)
    print(f"✓ 版本号已写入 vigil/__init__.py：{new_ver}")


def pack_python() -> str:
    """打包用的解释器：优先 .venv-desktop（与 build_desktop.bat 同一环境），
    没有 venv 才退回当前解释器。

    PyInstaller 步骤拿「调用它的解释器」跑——2026-11-06 用全局 Python 调过
    一次：全局缺 keyboard（打出来的包热键静默退化，日志只有一行「未安装
    keyboard」），依赖口径也与 build_desktop.bat 不一致。venv 是打包的正源，
    存在就必须用；venv 缺依赖由 ensure_build_env 按同一口径补装。"""
    venv_py = os.path.join(ROOT, ".venv-desktop", "Scripts", "python.exe")
    return venv_py if os.path.isfile(venv_py) else sys.executable


def _missing_distributions(req_path: str, py: str) -> list:
    """返回依赖清单里「没装」的发行包名单（空 = 全就绪）。

    用 pip show 而不是 import 探测——发行名与导入名不一致的包（PyMuPDF→fitz、
    python-pptx→pptx）也认；清单里加新依赖不用改这里的代码。"""
    if not os.path.isfile(req_path):
        return []
    names = []
    with open(req_path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            name = re.split(r"[<>=!~;\[]", line, maxsplit=1)[0].strip()
            if name:
                names.append(name)
    if not names:
        return []
    r = subprocess.run([py, "-m", "pip", "show", *names],
                       capture_output=True)
    # pip show 的退出码不可靠（「部分命中、部分缺失」时仍返回 0），
    # 缺失名单只能从它的 WARNING 文本里解析
    missing = []
    for blob in (r.stdout or b"", r.stderr or b""):
        m = re.search(r"not found:\s*(.+)", blob.decode("utf-8", "replace"))
        if m:
            missing += [x.strip() for x in m.group(1).split(",") if x.strip()]
    if missing:
        return missing
    return [] if r.returncode == 0 else names   # 整体失败（pip 崩了）→ 整份当缺失


def ensure_build_env(dry_run: bool = False) -> None:
    """构建环境自举——新打包机只要装了 Python 3 / Node.js / Inno Setup 6，
    其余依赖全部自动补齐，不必记得「上次装过什么」：

    1. PyInstaller / packaging：试导入，缺了自动 pip 补装；
    2. requirements-desktop.txt：缺了自动补装——漏了它 PyInstaller 分析
       import 时会报英文栈（2026-10-15 真实发生）；
    3. requirements.txt（基础可选依赖：黄历 / 二维码 / DXF / JSON 校验 /
       拼音搜索……）：与 build_desktop.bat 同一口径补装——漏装 = 打出来的包
       静默降级（拼音搜索这类能力直接消失），而且单看桌面那份探测不出来；
    4. npm：前端构建的前提，缺失直接给出带安装命令的中文提示。

    补装/预检都打在 pack_python() 选出的解释器里（venv 优先），不是当前
    解释器——不然 venv 存在时探的是调用方环境，装也装错地方。
    """
    py = pack_python()
    probe = ("import importlib.util, sys; ok = all("
             "importlib.util.find_spec(m) for m in ('PyInstaller', 'packaging')); "
             "sys.exit(0 if ok else 1)")
    missing = subprocess.run([py, "-c", probe]).returncode != 0
    req = os.path.join(ROOT, "requirements-desktop.txt")
    base_req = os.path.join(ROOT, "requirements.txt")
    miss_desktop = _missing_distributions(req, py)
    miss_base = _missing_distributions(base_req, py)
    has_npm = which("npm") is not None
    if dry_run:
        print(f"[dry] 打包解释器：{py}")
        print(f"[dry] 构建依赖预检：PyInstaller/packaging "
              f"{'缺失' if missing else '就绪'}；"
              f"桌面依赖 {'需补装（' + '、'.join(miss_desktop) + '）' if miss_desktop else '就绪'}；"
              f"基础可选依赖 {'需补装（' + '、'.join(miss_base) + '）' if miss_base else '就绪'}；"
              f"npm {'缺失' if not has_npm else '就绪'}")
        return
    if missing:
        print("⚠ 构建依赖缺失（PyInstaller / packaging），自动补装…")
        run([py, "-m", "pip", "install", "--quiet",
             "pyinstaller", "packaging"])
    if miss_desktop:
        print(f"⚠ 桌面依赖缺失（{'、'.join(miss_desktop)}），"
              "自动补装 requirements-desktop.txt …")
        run([py, "-m", "pip", "install", "--quiet", "-r", req])
    if miss_base:
        print(f"⚠ 基础可选依赖缺失（{'、'.join(miss_base)}），"
              "自动补装 requirements.txt …")
        run([py, "-m", "pip", "install", "--quiet", "-r", base_req])
    if not has_npm:
        sys.exit("✗ 未找到 npm（Node.js），前端构建需要它："
                 "winget install -e --id OpenJS.NodeJS.LTS（装完重开终端再跑）")


def find_iscc() -> str:
    """按 build_desktop.bat 同样的顺序找 Inno Setup 6。"""
    candidates = [
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"),
        os.path.expandvars(r"%ProgramFiles%\Inno Setup 6\ISCC.exe"),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    sys.exit("✗ 未找到 Inno Setup 6，请先安装：winget install -e --id JRSoftware.InnoSetup")


def _safe(text: str) -> str:
    """把带 `✓`/`⚠` 的日志行适配成当前控制台编码能打出来的样子。

    中文 Windows 的默认代码页是 936（GBK），`print("✓ …")` 会抛
    UnicodeEncodeError——日志不该反过来把流程带崩，所以打印前先按
    stdout 的实际编码试编一次，编不过就丢掉这些装饰符号。"""
    enc = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(enc)
        return text
    except (UnicodeEncodeError, LookupError):
        return text.replace("✓", "[OK]").replace("⚠", "[!]").replace("↓", ">") \
                   .replace("…", "...").replace("✗", "[X]")


def _embed_ready(target: str) -> bool:
    """内嵌 Python 是否真的可用（python.exe + site-packages 里的 pip）。

    只看 python.exe 会把「解压完就失败」的半成品当成已捆绑静默跳过；
    而 pip 缺失时脚本节点仍能用，所以 pip 存在与否当成品判据是够的。"""
    if not os.path.isfile(os.path.join(target, "python.exe")):
        return False
    return os.path.isdir(os.path.join(target, "Lib", "site-packages", "pip"))


def _drop_embed_halfway(target: str, exc: Exception) -> None:
    """捆绑失败后的收尾：清半成品 + 把真实原因说出来。

    清目录失败**不能静默**——半成品留着会被下次发布当成「已捆绑」跳过，
    所以要把「还剩什么、为什么剩」讲清楚，让人知道该删哪个目录。"""
    try:
        shutil.rmtree(target, ignore_errors=True)
    except OSError as drop_exc:      # 被别的进程占着（杀软/资源管理器）也别炸
        print(_safe(f"⚠ 清理半成品目录失败（{drop_exc}），请手工删除 {target}"))
    tail = "，半成品已清理" if not os.path.exists(target) else \
           f"，但残目录没清掉（{target}）——下次重新捆绑前请手工删除它"
    print(_safe(f"⚠ 捆绑内嵌 Python 失败（{exc}）{tail}；脚本节点将退回系统 Python"))


def ensure_embedded_python(dist_dir: str) -> None:
    """把内嵌 Python 捆绑进 dist/Daymark/python/（脚本节点开箱即用）。

    打包版里 sys.executable 是 Daymark.exe，脚本节点的 Python 必须有真实
    解释器——捆绑官方 embeddable 包（auto_engine._python_executable 会
    优先找 安装目录/python/python.exe）。流程：缓存下载 → 解压 →
    ._pth 启用 import site → get-pip → 预装 requests（用户脚本最常见依赖）。
    任何一步失败只警告并清掉半成品，安装包照常出——脚本节点退回
    「找系统 Python」的口径（_python_executable 有明确提示）。

    两个坑（2026-10-17 真踩过，一次发布白折腾了半小时）：
    ① **只有最终那一行 print 留在 try 里**。成功提示里带 `✓`，而 GBK 控制台
       打印它会抛 UnicodeEncodeError（cp936 编码不了 U+2713）——旧写法把这行
       放在 try 内、异常处理顺手 rmtree，于是「捆绑其实全成功（pip 与 requests
       都装好了）却被当成失败、目录被删」，用户看到的是那张吓人的失败提示；
       连失败提示自己的 `⚠` 也会同样炸掉，真正的失败原因反而消失。
       入口 release.py 会先把 stdout 转成 UTF-8，但**别的调用方（手工
       `python tools/release.py`、老终端）不保证**，所以这里不靠入口自觉。
    ② **判断「已捆绑」要看到成品**（python.exe + site-packages 里的 pip），
       只看 python.exe 会把上面那种半成品当成已捆绑静默跳过。
    """
    target = os.path.join(dist_dir, "python")
    if _embed_ready(target):
        print(_safe("✓ 内嵌 Python 已捆绑，跳过（重新捆绑请先删 dist/Daymark/python）"))
        return
    zip_path = os.path.join(
        ROOT, "build", f"python-{PYTHON_EMBED_VERSION}-embed-amd64.zip")
    os.makedirs(os.path.dirname(zip_path), exist_ok=True)
    if not os.path.isfile(zip_path):
        url = PYTHON_EMBED_URL.format(ver=PYTHON_EMBED_VERSION)
        print(_safe(f"↓ 下载内嵌 Python {PYTHON_EMBED_VERSION}（缓存到 build/）…"))
        try:
            with urllib.request.urlopen(url, timeout=120) as resp, \
                    open(zip_path, "wb") as f:
                f.write(resp.read())
        except Exception as exc:  # noqa: BLE001 - 网络失败不该中断发布
            print(_safe(f"⚠ 下载失败（{exc}），跳过捆绑：脚本节点将退回系统 Python"))
            return
    getpip = os.path.join(target, "get-pip.py")
    try:
        import zipfile
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(target)
        # embeddable 默认禁用 site（python311._pth 里注释掉 import site），
        # 不启用则 site-packages 不进 sys.path，pip 装的库全部无效
        tag = "".join(PYTHON_EMBED_VERSION.split(".")[:2])   # 311
        pth = os.path.join(target, f"python{tag}._pth")
        with open(pth, encoding="utf-8") as f:
            text = f.read()
        if "#import site" in text:
            with open(pth, "w", encoding="utf-8") as f:
                f.write(text.replace("#import site", "import site"))
        exe = os.path.join(target, "python.exe")
        with urllib.request.urlopen("https://bootstrap.pypa.io/get-pip.py",
                                    timeout=120) as resp, \
                open(getpip, "wb") as f:
            f.write(resp.read())
        # 构建期忽略用户站点目录：别把开发机的包（及其缺失依赖的告警）掺进内嵌环境
        os.environ["PYTHONNOUSERSITE"] = "1"
        try:
            run([exe, getpip, "--no-warn-script-location", "--quiet"])
            run([exe, "-m", "pip", "install", "--quiet",
                 "--no-warn-script-location", "requests"])
        finally:
            os.environ.pop("PYTHONNOUSERSITE", None)
    except Exception as exc:  # noqa: BLE001 - 捆绑失败不该中断发布
        _drop_embed_halfway(target, exc)
        return
    finally:
        # 这个文件跟捆绑成败无关，别让它留进安装包（写残了也一样）
        try:
            if os.path.exists(getpip):
                os.remove(getpip)
        except OSError as exc:
            print(_safe(f"⚠ 删不掉 {getpip}（{exc}），它会留在 dist/Daymark/python 里"))
    print(_safe(f"✓ 内嵌 Python 已捆绑：{target}（含 pip 与 requests）"))


def _force_utf8_console() -> None:
    """发布日志全中文 + `✓`/`⚠`/`…`：中文 Windows 控制台默认 cp936 会
    UnicodeEncodeError（2026-10-17 就是这么把一次成功的捆绑打成「失败」的）。
    build_desktop.bat 靠 PYTHONIOENCODING 兜着，直接 `python tools/release.py`
    没有——这里自己兜，与 desktop.py / vigil.py 同一写法。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError) as exc:
            print(f"[warn] 无法把输出切到 UTF-8（{exc}），"
                  "中文日志可能显示为乱码", file=sys.stderr)


def main() -> int:
    _force_utf8_console()
    ap = argparse.ArgumentParser(description="一键发布：改版本 → 打包 → 生成更新清单")
    ap.add_argument("version", help="新版本号，如 1.0.4")
    ap.add_argument("--notes", default=None, help="更新说明（缺省使用本版更新日志标题）")
    mode_group = ap.add_mutually_exclusive_group()
    mode_group.add_argument("--lite", action="store_true",
                            help="轻量包：带修补/抠图/清晰化，不含上色/人脸增强（DaymarkSetup-lite / update-lite.json）")
    mode_group.add_argument("--slim", action="store_true",
                            help="精简包：仅人脸检测随包、大模型应用内按需下载（DaymarkSetup-slim / update-slim.json）")
    ap.add_argument("--dry-run", action="store_true", help="只打印步骤，不执行构建、不改版本号")
    ap.add_argument("--no-pause", action="store_true", help="结束后不停顿（供脚本调用）")
    args = ap.parse_args()

    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.\d+)?", args.version):
        sys.exit(f"✗ 版本号格式应为 x.y.z 或 x.y.z-beta.1，收到：{args.version}")
    current = read_current_version()
    _stage_rank = {"alpha": 1, "beta": 2, "rc": 3}

    def _ver_key(v: str):
        core, sep, pre = v.partition("-")
        base = tuple(int(x) for x in core.split("."))
        if not sep or not pre:
            return (*base, 1, 0, 0)
        m_pre = re.fullmatch(r"(alpha|beta|rc)\.(\d+)", pre)
        if not m_pre:
            return (*base, 0, 0, 0)
        return (*base, 0, _stage_rank[m_pre.group(1)], int(m_pre.group(2)))

    if _ver_key(args.version) < _ver_key(current):
        sys.exit(f"✗ 新版本 {args.version} 不能低于当前版本 {current}")
    if _ver_key(args.version) == _ver_key(current):
        print(f"⚠ 新版本与当前版本相同（{current}）：适用于同版本重新打包（注意重新生成清单后"
              " sha256 会变，需替换 Gitee 上的附件）")

    # 显式参数优先；也兼容外部已设 VIGIL_PACK_MODE 的批处理调用。
    env_mode = os.environ.get("VIGIL_PACK_MODE", "").strip().lower()
    if args.slim:
        pack_mode = "slim"
    elif args.lite:
        pack_mode = "lite"
    elif env_mode in ("lite", "slim"):
        pack_mode = env_mode
        print(f"⚠ 检测到环境变量 VIGIL_PACK_MODE={env_mode}，"
              f"建议改用 --{env_mode} 参数，避免和其他脚本串模式。")
    else:
        pack_mode = "full"
    os.environ["VIGIL_PACK_MODE"] = pack_mode

    installer_name = {
        "full": f"DaymarkSetup-{args.version}.exe",
        "lite": f"DaymarkSetup-lite-{args.version}.exe",
        "slim": f"DaymarkSetup-slim-{args.version}.exe",
    }[pack_mode]
    mode_labels = {"full": "完整", "lite": "轻量", "slim": "精简"}
    tag_args = {"lite": "/DPACK_TAG=-lite", "slim": "/DPACK_TAG=-slim"}
    installer = os.path.join(ROOT, "dist", installer_name)
    manifest_name = {
        "full": "update.json",
        "lite": "update-lite.json",
        "slim": "update-slim.json",
    }[pack_mode]
    manifest_out = os.path.join(ROOT, manifest_name)
    iscc = None if args.dry_run else find_iscc()

    print(f"\n=== 发布 {args.version}（当前 {current}，{mode_labels[pack_mode]}包） ===")

    # 1. 构建环境自举（新机器只需 Python/Node/Inno，其余自动补齐）
    ensure_build_env(dry_run=args.dry_run)

    # 1. 版本号
    if args.dry_run:
        print(f"[dry] 写入版本号 {args.version} -> vigil/__init__.py")
    else:
        set_version(args.version)

    # 2. 打包（与 build_desktop.bat 相同三步 + 捆绑内嵌 Python）
    iscc_cmd = [iscc or "ISCC", f"/DAPP_VERSION={args.version}"]
    if pack_mode in tag_args:
        iscc_cmd.append(tag_args[pack_mode])
    iscc_cmd.append(os.path.join("installer", "vigil.iss"))
    if args.dry_run:
        print("[dry] cd frontend && npm run build")
        print(f"[dry] 校验更新日志、桌面程序和安装包中的版本 {args.version}")
        print("[dry] python -m PyInstaller vigil_desktop.spec --noconfirm"
              f"（VIGIL_PACK_MODE={pack_mode}）")
        print("[dry] 捆绑内嵌 Python 到 dist/Daymark/python（缓存下载 + 解压 + pip 装 requests）")
        print(f"[dry] {' '.join(iscc_cmd)}")
    else:
        run("npm run build", cwd=os.path.join(ROOT, "frontend"))
        run(["node", RELEASE_DATA, "verify", args.version])
        # PyInstaller 必须用打包解释器（venv 优先）：应用依赖都装在 venv 里，
        # 拿调用方解释器分析 import 会缺 keyboard 这类桌面依赖（2026-11-06）
        run([pack_python(), "-m", "PyInstaller", "vigil_desktop.spec",
             "--noconfirm"])
        packaged_static = os.path.join(ROOT, "dist", "Daymark", "_internal", "vigil", "static")
        run(["node", RELEASE_DATA, "verify", args.version, packaged_static])
        verify_package_version(os.path.join(ROOT, "dist", "Daymark", "Daymark.exe"), args.version)
        ensure_embedded_python(os.path.join(ROOT, "dist", "Daymark"))
        run(iscc_cmd)
        if not os.path.isfile(installer):
            sys.exit(f"✗ 编译完成但找不到安装包：{installer}")
        verify_package_version(installer, args.version)

    # 3. 更新清单（版本号取自安装包文件名，sha256 自动计算）
    # 轻量包/精简包写独立清单，绝不覆盖应用内更新读取的 update.json。
    manifest_cmd = [sys.executable, MANIFEST_PY, installer,
                    "--out", manifest_out]
    if args.notes is not None:
        manifest_cmd += ["--notes", args.notes]
    if args.dry_run:
        print(f"[dry] {' '.join(manifest_cmd[1:])}")
    else:
        run(manifest_cmd)

    if pack_mode != "full":
        follow_up = f"""
=== 本地发布步骤完成（{mode_labels[pack_mode]}包） ===
产物：dist\\{installer_name}
清单：{manifest_name}（version={args.version}，已含 sha256）

注意：{manifest_name} 不参与应用内自动更新（那边只读 update.json），
本次发布不会把已装完整版换成{mode_labels[pack_mode]}包，只适合独立分发/留档。

接下来人工完成：
  1. Gitee 仓库页「发行动作/新建发行版」：标签 v{args.version}，
     附件上传 dist\\{installer_name}；
  2. 确认附件可下载后，提交并推送：vigil/__init__.py + {manifest_name}
     （前端有变化时连同 vigil/static 构建产物一起提交）。
"""
    else:
        follow_up = f"""
=== 本地发布步骤完成 ===
产物：dist\\{installer_name}
清单：{manifest_name}（version={args.version}，已含 sha256）

接下来人工完成（顺序不能反）：
  1. Gitee 仓库页「发行动作/新建发行版」：标签 v{args.version}，标题随意，
     附件上传 dist\\{installer_name}；
  2. 确认附件可下载后，提交并推送改动：vigil/__init__.py + {manifest_name}
     （前端有变化时连同 vigil/static 构建产物一起提交）。
"""
    print(follow_up)
    if not args.no_pause and not args.dry_run:
        try:
            input("按回车退出...")
        except EOFError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
