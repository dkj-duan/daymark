"""Git 仓库深度能力：提交详情与 Diff、工作区实时状态、目录批量扫描、快捷打开与 AI 提交摘要。

纯标准库实现；所有 subprocess 在 Windows 下隐藏控制台窗（CREATE_NO_WINDOW），
任何异常均记录日志或返回清晰错误，不静默吞错。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import datetime
import logging
import os
import re
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

log = logging.getLogger("vigil.git_ops")

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_SKIP_SCAN_DIRS = frozenset({
    ".git", "node_modules", ".venv", ".venv-desktop", "venv", "__pycache__",
    "dist", "build", "out", "target", ".next", ".nuxt", ".idea", ".vscode",
    "vendor", "coverage", ".pytest_cache", ".mypy_cache", "site-packages",
})
_MAX_DIFF_BYTES = 180_000
_MAX_DIFF_FILES = 60

COMMIT_TYPE_PREFIXES = {
    "feat": ("feat", "add"),
    "fix": ("fix", "bug", "hotfix"),
    "style": ("style", "refactor", "perf", "ui"),
    "docs": ("docs", "doc"),
    "chore": ("test", "chore", "build", "ci", "revert"),
}

_MERGE_RE = re.compile(r"^\s*merge\b", re.I)


def classify_commit_type(msg: str) -> str:
    """按 Conventional Commits 前缀归类：feat/fix/style/docs/chore/other。"""
    s = (msg or "").strip().lower()
    if not s:
        return "other"
    for kind, prefixes in COMMIT_TYPE_PREFIXES.items():
        for p in prefixes:
            if s.startswith(p) and (len(s) == len(p) or s[len(p)] in (":", "(", " ", "：", "/")):
                return kind
    # 兜底：无冒号的旧写法（如 feat xxx / fixbug）
    for kind, prefixes in COMMIT_TYPE_PREFIXES.items():
        for p in prefixes:
            if s.startswith(p):
                return kind
    return "other"


def is_merge_subject(msg: str) -> bool:
    return bool(_MERGE_RE.match(msg or ""))


def _run_git(path: str, args: list[str], timeout: int = 15) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            ["git", "-C", path, *args],
            capture_output=True,
            timeout=timeout,
            creationflags=_NO_WINDOW,
        )
    except FileNotFoundError:
        return -1, "", "未找到 git 命令"
    except subprocess.TimeoutExpired:
        return -2, "", "git 执行超时"
    except OSError as e:
        return -3, "", str(e)
    out = (proc.stdout or b"").decode("utf-8", "replace")
    err = (proc.stderr or b"").decode("utf-8", "replace").strip()
    return proc.returncode, out, err


# ---------- 工作区实时状态 ----------

def _read_git_config_remotes(path: str) -> list[str] | None:
    """直接解析 .git/config 中的 remote url/pushurl（免起 git.exe 子进程，耗时 <1ms）。"""
    dotgit = os.path.join(path, ".git")
    git_dir = dotgit
    if os.path.isfile(dotgit):
        try:
            with open(dotgit, "r", encoding="utf-8", errors="replace") as f:
                first = f.readline().strip()
            if first.lower().startswith("gitdir:"):
                raw_dir = first.split(":", 1)[1].strip()
                git_dir = raw_dir if os.path.isabs(raw_dir) else os.path.normpath(os.path.join(path, raw_dir))
                commondir = os.path.join(git_dir, "commondir")
                if os.path.isfile(commondir):
                    with open(commondir, "r", encoding="utf-8", errors="replace") as cf:
                        rel = cf.readline().strip()
                    if rel:
                        git_dir = rel if os.path.isabs(rel) else os.path.normpath(os.path.join(git_dir, rel))
        except OSError:
            return None
    cfg_path = os.path.join(git_dir, "config")
    if not os.path.isfile(cfg_path):
        return None
    try:
        with open(cfg_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return None
    in_remote = False
    values = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_remote = bool(re.match(r'^\[remote\s+"[^"]+"\]$', line, re.I))
            continue
        if in_remote and "=" in line:
            k, _, v = line.partition("=")
            if k.strip().lower() in ("url", "pushurl"):
                val = v.strip().strip('"')
                if val:
                    values.append(val)
    return values


def github_remotes(path: str) -> set[str]:
    """Return GitHub owner/name pairs for fetch and push remotes of a local project."""
    if not os.path.isdir(path):
        return set()
    values = _read_git_config_remotes(path)
    if values is None:
        rc, out, err = _run_git(path, ["config", "--get-regexp", r"^remote\..*\.(url|pushurl)$"], timeout=6)
        if rc != 0:
            if rc != 1:
                log.debug("读取本地 Git 远端失败：%s", err[:160])
            return set()
        values = [line.partition(" ")[2].strip() for line in out.splitlines() if line.strip()]
    slugs = set()
    for value in values:
        ssh = re.fullmatch(r"(?:[^@\s]+@)?github\.com:(.+)", value, re.I)
        if ssh:
            slug = ssh[1]
        else:
            try:
                url = urlsplit(value)
            except ValueError:
                continue
            if url.scheme not in ("http", "https", "ssh", "git") or url.hostname != "github.com":
                continue
            slug = url.path.strip("/")
        slug = re.sub(r"\.git$", "", slug, flags=re.I)
        if re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", slug):
            slugs.add(slug.casefold())
    return slugs


def repo_status(path: str) -> dict:
    """读取单个本地仓库实时状态：分支、未提交数、领先/落后远端、HEAD 短哈希。"""
    base = {
        "ok": False,
        "missing": False,
        "branch": "",
        "head": "",
        "dirty": 0,
        "staged": 0,
        "unstaged": 0,
        "untracked": 0,
        "ahead": 0,
        "behind": 0,
        "error": "",
    }
    if not path or not os.path.isdir(path):
        base["missing"] = True
        base["error"] = "目录不存在"
        return base
    if not os.path.exists(os.path.join(path, ".git")):
        base["missing"] = True
        base["error"] = "不是有效 Git 仓库"
        return base

    rc, out, err = _run_git(path, ["status", "--porcelain=v2", "--branch"], timeout=8)
    if rc != 0:
        base["error"] = (err or "git status 失败")[:160]
        return base

    branch = ""
    head = ""
    ahead = 0
    behind = 0
    staged = 0
    unstaged = 0
    untracked = 0

    for line in out.splitlines():
        if line.startswith("# branch.head "):
            branch = line[len("# branch.head "):].strip()
        elif line.startswith("# branch.oid "):
            oid = line[len("# branch.oid "):].strip()
            head = "" if oid == "(initial)" else oid[:7]
        elif line.startswith("# branch.ab "):
            m = re.search(r"\+(\d+)\s+-(\d+)", line)
            if m:
                ahead = int(m.group(1))
                behind = int(m.group(2))
        elif line.startswith(("1 ", "2 ")):
            parts = line.split(" ", 3)
            xy = parts[1] if len(parts) > 1 else ".."
            if len(xy) >= 2:
                if xy[0] != ".":
                    staged += 1
                if xy[1] != ".":
                    unstaged += 1
        elif line.startswith("u "):
            unstaged += 1
        elif line.startswith("? "):
            untracked += 1

    base.update({
        "ok": True,
        "branch": branch or "HEAD",
        "head": head,
        "dirty": staged + unstaged + untracked,
        "staged": staged,
        "unstaged": unstaged,
        "untracked": untracked,
        "ahead": ahead,
        "behind": behind,
    })
    return base


def batch_repo_status(projects: list[dict]) -> dict[int, dict]:
    """并发读取多个仓库状态（上限 8 线程，避免逐个串行拖慢界面）。"""
    if not projects:
        return {}
    workers = min(8, max(1, len(projects)))
    results: dict[int, dict] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(repo_status, p.get("path") or ""): p["id"] for p in projects}
        for fut, pid in futs.items():
            try:
                results[pid] = fut.result(timeout=12)
            except Exception as e:
                log.warning("读取仓库 #%s 状态失败: %s", pid, e)
                results[pid] = {"ok": False, "missing": False, "error": str(e)[:120]}
    return results


# ---------- 提交详情 & Diff 解析 ----------

def _parse_numstat(text: str) -> list[dict]:
    files = []
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t", 2)
        if len(parts) < 3:
            continue
        ins_s, del_s, path = parts[0].strip(), parts[1].strip(), parts[2].strip()
        binary = ins_s == "-" or del_s == "-"
        files.append({
            "path": path,
            "added": 0 if binary else int(ins_s or 0),
            "deleted": 0 if binary else int(del_s or 0),
            "binary": binary,
            "patch": "",
        })
    return files


def _split_patches(diff_text: str) -> dict[str, str]:
    """把 unified diff 按 `diff --git a/... b/...` 拆成 {path: patch}。"""
    patches: dict[str, str] = {}
    chunks = re.split(r"(?m)^(?=diff --git )", diff_text)
    for chunk in chunks:
        if not chunk.startswith("diff --git "):
            continue
        first_line = chunk.splitlines()[0]
        m = re.match(r'^diff --git "?a/(.+?)"? "?b/(.+?)"?$', first_line)
        key = m.group(2) if m else first_line
        patches[key] = chunk.rstrip("\n")
    return patches


def commit_detail(path: str, ref: str) -> dict:
    """获取单条提交完整信息、文件变更统计与逐文件 Diff。"""
    ref = (ref or "").strip()
    if not ref or not re.fullmatch(r"[0-9a-fA-F]{4,64}", ref):
        return {"ok": False, "error": "无效的提交哈希"}
    if not path or not os.path.isdir(path) or not os.path.exists(os.path.join(path, ".git")):
        return {"ok": False, "missing": True, "error": "本地仓库目录不存在或已移动，仅可查看历史快照"}

    fmt = "%H%x1f%h%x1f%an%x1f%ae%x1f%cI%x1f%D%x1f%P%x1f%s%x1f%b"
    rc, meta_out, err = _run_git(
        path, ["show", "-s", f"--format={fmt}", ref], timeout=12)
    if rc != 0:
        return {"ok": False, "error": (err or "未在本地仓库找到该提交")[:200]}

    parts = meta_out.split("\x1f")
    while len(parts) < 9:
        parts.append("")
    full_ref, short_ref, author, email, committed_iso, refs_raw, parents_raw, subject, body = (
        p.strip() for p in parts[:9]
    )
    parents = [p for p in parents_raw.split() if p]
    refs = [r.strip() for r in refs_raw.split(",") if r.strip()]

    # 文件统计（--first-parent 兼容 merge 提交）
    rc_stat, stat_out, _ = _run_git(
        path, ["show", "--first-parent", "--numstat", "--format=", ref], timeout=15)
    files = _parse_numstat(stat_out) if rc_stat == 0 else []
    total_added = sum(f["added"] for f in files)
    total_deleted = sum(f["deleted"] for f in files)
    total_files = len(files)

    # 逐文件 diff（限制体积，避免巨型 lockfile 卡顿）
    rc_diff, diff_out, _ = _run_git(
        path, ["show", "--first-parent", "--format=", "--unified=3", "--no-color", ref],
        timeout=20)
    truncated = False
    if rc_diff == 0 and diff_out:
        if len(diff_out.encode("utf-8", "replace")) > _MAX_DIFF_BYTES:
            diff_out = diff_out[:_MAX_DIFF_BYTES]
            truncated = True
        patch_map = _split_patches(diff_out)
        for idx, f in enumerate(files):
            if idx >= _MAX_DIFF_FILES:
                truncated = True
                break
            p = f["path"]
            # 重命名格式 "a/{old => new}/b" 或 "old => new" 兼容尾部匹配
            if p in patch_map:
                f["patch"] = patch_map[p]
            else:
                norm = re.sub(r"\{[^}]*=>\s*([^}]*)\}", r"\1", p)
                if " => " in norm:
                    norm = norm.split(" => ", 1)[1].strip()
                norm = norm.replace("//", "/")
                if norm in patch_map:
                    f["patch"] = patch_map[norm]

    return {
        "ok": True,
        "ref": full_ref,
        "short_ref": short_ref or full_ref[:7],
        "author": author,
        "email": email,
        "committed_at": committed_iso,
        "refs": refs,
        "parents": parents,
        "is_merge": len(parents) > 1 or is_merge_subject(subject),
        "subject": subject,
        "body": body,
        "stats": {
            "files": total_files,
            "added": total_added,
            "deleted": total_deleted,
        },
        "files": files[:_MAX_DIFF_FILES],
        "truncated": truncated,
    }


# ---------- 批量扫描本地 Git 仓库 ----------

def _norm_path(p: str) -> str:
    try:
        return os.path.normcase(os.path.normpath(os.path.abspath(p)))
    except OSError:
        return (p or "").strip().lower()


def scan_repos(root_dir: str, existing_paths: list[str] | None = None,
               max_depth: int = 2) -> tuple[list[dict], str | None]:
    """扫描父目录下 max_depth 层内的本地 Git 仓库。"""
    root_dir = (root_dir or "").strip().strip('"')
    if not root_dir or not os.path.isdir(root_dir):
        return [], f"目录不存在：{root_dir or '（空）'}"
    max_depth = max(0, min(int(max_depth or 2), 4))
    existing = {_norm_path(p) for p in (existing_paths or []) if p}
    found_paths: list[str] = []

    def _walk(cur: str, depth: int):
        if len(found_paths) >= 120:
            return
        if os.path.exists(os.path.join(cur, ".git")):
            found_paths.append(cur)
            return  # 不再向已命中的仓库内部递归（避免子模块干扰）
        if depth >= max_depth:
            return
        try:
            entries = sorted(os.scandir(cur), key=lambda e: e.name.lower())
        except OSError as e:
            log.debug("扫描目录跳过 %s: %s", cur, e)
            return
        for ent in entries:
            if not ent.is_dir(follow_symlinks=False):
                continue
            if ent.name in _SKIP_SCAN_DIRS or ent.name.startswith("."):
                continue
            _walk(ent.path, depth + 1)

    _walk(root_dir, 0)

    def _probe(repo_path: str) -> dict:
        branch = ""
        last_commit_at = ""
        last_subject = ""
        rc, out, _ = _run_git(
            repo_path, ["log", "-1", "--format=%cI%x1f%s"], timeout=5)
        if rc == 0 and out.strip():
            pts = out.strip().split("\x1f", 1)
            last_commit_at = pts[0].strip()
            last_subject = pts[1].strip() if len(pts) > 1 else ""
        rc_b, b_out, _ = _run_git(
            repo_path, ["rev-parse", "--abbrev-ref", "HEAD"], timeout=5)
        if rc_b == 0:
            branch = b_out.strip()
        return {
            "path": repo_path,
            "name": os.path.basename(repo_path) or repo_path,
            "branch": branch,
            "last_commit_at": last_commit_at,
            "last_subject": last_subject[:120],
            "exists": _norm_path(repo_path) in existing,
        }

    if not found_paths:
        return [], None
    with ThreadPoolExecutor(max_workers=min(8, len(found_paths))) as pool:
        repos = list(pool.map(_probe, found_paths))
    repos.sort(key=lambda r: (r["exists"], r["last_commit_at"] == "", r["name"].lower()))
    return repos, None


# ---------- 快捷打开仓库（资源管理器 / 终端 / VS Code / Cursor） ----------

def _find_editor_exe(target: str) -> str | None:
    if target == "vscode":
        cand = shutil.which("code") or shutil.which("code.cmd")
        if cand:
            return cand
        if os.name == "nt":
            for p in (
                os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"),
                r"C:\Program Files\Microsoft VS Code\Code.exe",
            ):
                if os.path.isfile(p):
                    return p
    elif target == "cursor":
        cand = shutil.which("cursor") or shutil.which("cursor.cmd")
        if cand:
            return cand
        if os.name == "nt":
            for p in (
                os.path.expandvars(r"%LOCALAPPDATA%\Programs\cursor\Cursor.exe"),
                os.path.expandvars(r"%LOCALAPPDATA%\Programs\Cursor\Cursor.exe"),
            ):
                if os.path.isfile(p):
                    return p
    return None


def open_repo_target(path: str, target: str) -> tuple[bool, str]:
    """在本地打开仓库目录、终端或编辑器。"""
    path = (path or "").strip()
    target = (target or "explorer").strip().lower()
    if not path or not os.path.isdir(path):
        return False, f"目录不存在：{path or '（空）'}"

    try:
        if target == "explorer":
            if os.name == "nt":
                os.startfile(path)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
            return True, "已在资源管理器打开"

        if target == "terminal":
            if os.name == "nt":
                wt = shutil.which("wt") or shutil.which("wt.exe")
                if wt:
                    subprocess.Popen([wt, "-d", path])
                else:
                    subprocess.Popen(
                        ["powershell.exe", "-NoExit", "-Command", "Set-Location -LiteralPath $args[0]", path],
                        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                    )
                return True, "已在终端打开"
            return False, "当前系统暂不支持快捷打开外部终端"

        if target in ("vscode", "cursor"):
            exe = _find_editor_exe(target)
            if not exe:
                label = "VS Code" if target == "vscode" else "Cursor"
                return False, f"未检测到 {label}（请确认已安装或加入 PATH）"
            subprocess.Popen([exe, path], creationflags=_NO_WINDOW)
            return True, f"已用 {'VS Code' if target == 'vscode' else 'Cursor'} 打开"

        return False, f"不支持的打开方式：{target}"
    except Exception as e:
        log.warning("打开仓库失败 (%s, %s): %s", target, path, e)
        return False, f"打开失败：{e}"


# ---------- AI 提交总结提示词 ----------

SUMMARY_MODES = {
    "changelog": {
        "label": "版本变更说明（Changelog）",
        "system": (
            "你是资深研发工程师，请根据提供的 Git 提交记录生成清晰、专业的中文版本更新日志（Markdown）。\n"
            "要求：\n"
            "1. 按「✨ 新增功能 / 🐛 问题修复 / ⚡ 优化重构 / 📝 文档与工程」等实际涉及的分组归类，无内容的分组不要写；\n"
            "2. 合并同一主题的零散提交，用业务与用户可理解的语言表达，去除噪音与无意义字眼；\n"
            "3. 严格基于给定提交，绝不编造未出现的功能或数字。"
        ),
    },
    "standup": {
        "label": "站会 / 进度播报",
        "system": (
            "你是研发团队成员，请根据给定的 Git 提交记录整理一份简明扼要的中文站会 / 同步汇报（Markdown）。\n"
            "要求：\n"
            "1. 控制在 5~8 条重点条目内，按项目或模块聚合；\n"
            "2. 突出已完成的核心产出与关键修复，语言干练直接，适合直接发到工作群；\n"
            "3. 严格基于给定提交，不杜撰。"
        ),
    },
    "summary": {
        "label": "阶段工作总结",
        "system": (
            "你是研发负责人，请将给定 Git 提交记录提炼为结构化的中文阶段工作总结（Markdown）。\n"
            "要求：\n"
            "1. 先用 2~3 句话给出整体进展概览；\n"
            "2. 按项目/主题分节列出主要成果、技术改进与问题修复；\n"
            "3. 结尾给出简短的后续关注建议（基于提交中可见的趋势，不做凭空猜测）。"
        ),
    },
    "qa": {
        "label": "提测 / 回归检查清单",
        "system": (
            "你是资深测试与研发工程师，请根据给定 Git 提交记录生成一份可勾选的中文提测回归清单（Markdown `- [ ]` 列表）。\n"
            "要求：\n"
            "1. 聚焦本次改动直接影响的功能点、边界条件和已修复 Bug 的回归验证项；\n"
            "2. 按模块分组，每条具体可执行；\n"
            "3. 严格基于给定提交，不编造无关模块。"
        ),
    },
}


def build_summary_messages(commits: list[dict], mode: str = "changelog",
                           scope_label: str = "", system_extra: str = "",
                           extra_instruction: str = "") -> list[dict]:
    meta = SUMMARY_MODES.get(mode) or SUMMARY_MODES["changelog"]
    lines = []
    for c in commits[:150]:
        day = c.get("day") or ""
        repo = c.get("project_name") or c.get("title") or "Git"
        author = c.get("author") or ""
        ref = (c.get("ref") or "")[:7]
        msg = (c.get("content") or "").strip()
        if not msg:
            continue
        who = f" @{author}" if author else ""
        sha = f" [{ref}]" if ref else ""
        lines.append(f"- {day} [{repo}]{who}{sha} {msg}")

    system = meta["system"]
    if system_extra and system_extra.strip():
        system = f"{system}\n\n附加要求：\n{system_extra.strip()}"

    header = f"范围：{scope_label}\n共 {len(lines)} 条提交记录：\n\n" if scope_label else f"共 {len(lines)} 条提交记录：\n\n"
    user_text = header + "\n".join(lines)
    if extra_instruction and extra_instruction.strip():
        user_text += f"\n\n本次额外要求：{extra_instruction.strip()}"
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user_text},
    ]
