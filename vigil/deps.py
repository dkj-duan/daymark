"""可选依赖自助安装：pip 镜像链统一入口。

video_tools（FFmpeg 一键安装）与 api_compare（PDF 支持安装）共用。
镜像优先：国内网络默认源经常超时，清华/阿里云几乎总可达；海外网络
访问镜像同样可用，所以镜像放前面没有代价。用户显式配置过
PIP_INDEX_URL（私有源/自建代理）时先尊重它。
"""
import os
import shutil
import subprocess

# (标签, -i 源)；None 表示不传 -i，让 pip 自己读环境配置
_INDEXES = [
    ("清华镜像", "https://pypi.tuna.tsinghua.edu.cn/simple"),
    ("阿里云镜像", "https://mirrors.aliyun.com/pypi/simple/"),
    ("官方源", None),   # 兜底
]


def pip_runners() -> list:
    """pip 的解释器候选。打包成 exe 后 sys.executable 是 Vigil.exe，
    「Vigil.exe -m pip」只会跑起自己——必须退回系统里的 python。"""
    import sys
    if not getattr(sys, "frozen", False):
        return [[sys.executable]]
    out = []
    for cmd in (["py", "-3"], ["python"]):
        if shutil.which(cmd[0]):
            out.append(cmd)
    return out


def pip_install(package: str, check, on_log) -> bool:
    """安装一个包：镜像链逐个尝试，每轮后调 check() 判断是否已就绪。

    check：无参回调，返回 True 表示目标能力已可用（例如二进制已出现、
    模块可导入）；on_log：str → None，接收过程日志。
    """
    import sys
    indexes: list = []
    if os.environ.get("PIP_INDEX_URL"):
        indexes.append(("PIP_INDEX_URL", None))
    indexes += _INDEXES
    for runner in pip_runners():
        for label, idx in indexes:
            for extra in (["--user"], []):
                args = runner + ["-m", "pip", "install", package,
                                 "--timeout", "30", "--retries", "1"] + extra
                if idx:
                    args += ["-i", idx]
                on_log(f"pip install {package}（{label}{' --user' if extra else ''}）…")
                try:
                    r = subprocess.run(
                        args, capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=300,
                        **_child_kwargs(),
                    )
                    on_log((r.stdout or r.stderr or "")[-400:])
                except Exception as e:
                    on_log(f"pip 失败（{label}）：{e}")
                    continue
                if check():
                    return True
    return False


CREATE_NO_WINDOW = 0x08000000   # Windows：spawn 子进程不闪黑控制台


def _child_kwargs():
    if os.name == "nt":
        return {"creationflags": CREATE_NO_WINDOW}
    return {}
