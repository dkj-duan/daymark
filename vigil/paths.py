"""资源路径解析（唯一真源）：仓库根 / 打包产物 / 模型目录的定位。

**为什么要有这个模块（2026-10 目录重构的教训）**
重构把扁平模块收进同名子包，`__file__` 到「根」的层数随之改变——
`vigil/desktop.py` → `vigil/desktop/__init__.py`、`vigil/colorizer.py` →
`vigil/tools/colorizer.py`、`vigil/desktop_runtime.py` → `vigil/desktop/runtime.py`
都多了一层。凡是靠「调用方 `__file__` 往上数 N 层」的路径推算**全部失效**，
而且因为都有「找不到就返回空 / 降级」的兜底，**坏得很安静**：

* 托盘图标定位不到 → 托盘没图标（只有一行 warning）；
* 5 个 AI 模型路径全指向不存在的 `vigil/models/` → `available()` 恒为 False；
* `app_base_dir()` 指向 `vigil/` → 旧数据迁移（`<仓库根>/data/vigil.db`）永不触发。

修法不是把每个调用点的层数改对（下次搬家还会错），而是把「根在哪」收进本模块：
**根一律由 `vigil` 包自身位置推出，与调用方文件深度无关。**

依赖方向：只依赖标准库 `os` / `sys`，**不许** import 本包其他模块（否则形成环）。
"""
import os
import sys

__all__ = [
    "package_root", "repo_root", "is_frozen", "app_dir", "meipass_dir",
    "assets_dir", "static_dir", "models_dir", "model_dirs",
    "set_model_data_dir", "model_data_dir",
]

# 进程级「模型数据目录」：由入口（vigil.py / run_desktop）在数据目录确定后注册一次。
# 为什么需要：推理引擎（lama / cutout / restorer / colorizer）是在 image_tools 深处被
# 无参调用的，没有 data_dir 可传——应用内下载的模型落在 `<data_dir>/bin`，
# 不注册就永远找不到（下载完仍显示「模型未就绪」）。
# 只在入口调用，测试里不会被污染（model_dirs() 默认值保持空）。
_MODEL_DATA_DIR = ""


def package_root() -> str:
    """`vigil` 包目录（`.../vigil`）。由本文件位置推出，与调用方无关。"""
    return os.path.dirname(os.path.abspath(__file__))


def repo_root() -> str:
    """源码仓库根（`vigil/` 的上一级）——`models/` `assets/` `data/` `docs/` 都在这一层。"""
    return os.path.dirname(package_root())


def is_frozen() -> bool:
    """是否运行在 PyInstaller 打包产物中。"""
    return bool(getattr(sys, "frozen", False))


def app_dir() -> str:
    """应用基目录：打包后是 exe 所在目录，开发态是仓库根。"""
    if is_frozen():
        return os.path.dirname(os.path.abspath(sys.argv[0]))
    return repo_root()


def meipass_dir() -> str:
    """PyInstaller 一次性解包目录；无 `_MEIPASS` 时回落 exe 所在目录。"""
    return getattr(sys, "_MEIPASS",
                   os.path.dirname(os.path.abspath(sys.executable)))


def assets_dir() -> str:
    """品牌资源目录（图标 / 位图）——仅源码运行有意义，打包态由各调用点自列候选。"""
    return os.path.join(repo_root(), "assets")


def static_dir() -> str:
    """前端构建产物目录（`vigil/static`）。"""
    return os.path.join(package_root(), "static")


def models_dir() -> str:
    """AI 模型目录（`<仓库根>/models`）——仅源码运行命中，打包态由打包脚本随包。"""
    return os.path.join(repo_root(), "models")


def set_model_data_dir(data_dir: str) -> None:
    """登记模型数据目录（入口调用一次；传空串即取消登记）。"""
    global _MODEL_DATA_DIR
    _MODEL_DATA_DIR = os.path.abspath(data_dir) if data_dir else ""


def model_data_dir() -> str:
    """已登记的模型数据目录（未登记为空串）。"""
    return _MODEL_DATA_DIR


def model_dirs(data_dir: str = "") -> list:
    """AI 模型候选目录，**顺序即优先级**（`vigil/tools` 的 5 个推理引擎共用）：

    ① `<data_dir>/bin`   —— 不换安装包就能更新模型（应用内下载的落点）
    ② 打包资源根         —— PyInstaller 解包目录 / exe 所在目录
    ③ 仓库 `models/`     —— 仅源码运行命中

    `data_dir` 为空时回落入口登记的模型数据目录（`set_model_data_dir`）；
    两者都没有才跳过 ①，与各引擎历史行为一致。
    """
    data_dir = data_dir or _MODEL_DATA_DIR
    dirs = []
    if data_dir:
        dirs.append(os.path.join(data_dir, "bin"))
    if is_frozen():
        dirs.append(meipass_dir())
        dirs.append(os.path.dirname(os.path.abspath(sys.executable)))
    dirs.append(models_dir())
    return dirs
