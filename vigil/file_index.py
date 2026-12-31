"""文件索引：目录扫描 / 增量同步 / 查询语法解析（本地文件搜索的业务层）。

依赖方向：api/files.py、scheduler → file_index → storage（file_index_* Mixin
是唯一写路径）。可选依赖：pypinyin（拼音搜索；缺包自动降级为仅名称匹配，
不报错不挡扫描）。

单飞：try_begin_scan/end_scan 保证「首次建立 / 定时增量 / 手动刷新」同一
时刻只有一个扫描在跑；扫描是长任务，进度与停止由 api 层封装成 job
（本模块只暴露 on_progress / should_stop 回调）。

增量口径：同一走法全量遍历（os.scandir 只取元数据），与库中 (size, mtime)
比对后只写变化行——重复扫描不产生写放大；被删/移走的行由 seen 集合比对
清除（storage.file_index_scan_finish）。清除只在**完整走完一棵树**后做：
中断（should_stop）/异常时 seen 只有半棵树，拿它删行会把没走到的活文件
整批删出索引（见 _scan_root 收尾注释）。
"""
import logging
import os
import re
import threading
import time
from contextlib import closing

from . import pinyin_text
from .tools import file_manager as _fm

log = logging.getLogger("vigil.file_index")

BATCH_ROWS = 800          # 每批落库条数
BATCH_TOUCH = 400         # seen 集合写入批次
# 目录内也查停止：一个目录可能有十万级条目（缓存/资源目录），只在目录
# 边界查会让「停止」看起来完全没反应（2026-10 用户反馈重建时停不下来）
STOP_CHECK_EVERY = 200
MAX_ROOTS = 20
MAX_ERRORS = 50           # 扫描错误回执的条数上限（超出只计数）

# 目录名排除（任意层级命中即整棵跳过）：版本控制 / 依赖 / 缓存噪音。
# appdata / temp 是为「一键全盘」兜底的——整盘索引不收 Windows 与用户目录里的
# 缓存区，否则首扫慢一大截、结果里全是没用的中间文件（真要搜它们再手动加根）。
DEFAULT_EXCLUDES = frozenset((
    "$recycle.bin", "system volume information", "node_modules", ".git", ".svn",
    ".hg", "__pycache__", ".venv", "venv", ".idea", ".vscode", ".mypy_cache",
    ".pytest_cache", ".tox", "appdata", "temp",
    ".cache", ".cargo", ".npm", ".nuget", ".gradle", ".next", "site-packages",
))
# 盘根一级目录排除（扫 C:\ 时跳过系统区；用户把根描述直接选到里面则照扫）
ROOT_LEVEL_EXCLUDES = frozenset((
    "windows", "program files", "program files (x86)", "programdata", "recovery",
    "$windows.~bt", "$windows.~ws",
))

_scan_lock = threading.Lock()

# 内容索引可摄取的扩展名（不带点）：从 tools/file_manager 的预览注册表派生
_CONTENT_EXTS = _fm.content_exts()


def scan_active() -> bool:
    return _scan_lock.locked()


def try_begin_scan() -> bool:
    return _scan_lock.acquire(blocking=False)


def end_scan():
    try:
        _scan_lock.release()
    except RuntimeError:
        log.debug("索引单飞锁重复释放（调用方未持锁）")


def pinyin_available() -> bool:
    return pinyin_text.available()


def _has_hanzi(name: str) -> bool:
    return pinyin_text.has_hanzi(name)


def _pinyin_columns(name: str) -> tuple:
    """(首字母, 全拼)。全拼/首字母都取名字主名（去扩展名）；
    拼音实现本身就是唯一一份（pinyin_text），这里只做扩展名口径的薄包装。"""
    stem = os.path.splitext(str(name or ""))[0]
    return pinyin_text.pinyin_forms(stem)


def _ext_of(name: str) -> str:
    """索引里的扩展名不带点（与查询语法 ext:pdf 对齐；file_manager 的展示口径另算）。"""
    ext = os.path.splitext(str(name or ""))[1].lower()
    return ext[1:] if ext else ""


def _skip_dir(name: str, depth: int, excludes: frozenset) -> bool:
    key = str(name or "").lower()
    if key in excludes or key in DEFAULT_EXCLUDES:
        return True
    return depth == 1 and key in ROOT_LEVEL_EXCLUDES


# ---------- 扫描 ----------

def scan(storage, roots, custom_excludes=(), on_progress=None, should_stop=None,
         content_roots=(), content_budget_mb=0) -> dict:
    """全量遍历 roots 并增量落库。

    storage           Storage（file_index_* 唯一写路径）
    roots             索引根目录列表（绝对路径；不存在记错误跳过）
    content_roots     开启正文摄取的根（设置 files.content_roots 同形；空 =
                      只建名称索引）。按根判定，路径写法差异在内部 normcase 归一。
    content_budget_mb 正文索引全局预算（MB，0 = 不限）：到顶本轮停止摄取并置
                      stats["content_capped"]（明示，不静默）
    on_progress(scanned, current_dir)  节流回调（扫描线程里调用）
    should_stop() -> bool              返回 True 时在当前条目批次边界收尾
                                       （目录内最多再扫 STOP_CHECK_EVERY 条）；中断的
                                       这一轮跳过陈旧行清理并置 stats["aborted"]
                                       （语义见 _scan_root 收尾注释）
    """
    stats = {"scanned": 0, "updated": 0, "removed": 0, "errors": [],
             "sources": [], "stopped": False, "aborted": False,
             "content_capped": False}
    ctx = _content_ctx(storage, content_roots, content_budget_mb)
    excludes = frozenset(str(x).strip().lower() for x in (custom_excludes or []) if str(x).strip())
    for raw_root in roots:
        root = os.path.abspath(os.path.expanduser(str(raw_root or "")))
        if not os.path.isdir(root):
            stats["errors"].append(f"目录不存在：{root}")
            continue
        stats["sources"].append(root)
        _scan_root(storage, root, excludes, stats, on_progress, should_stop, ctx)
        if should_stop and should_stop():
            stats["stopped"] = True
            break
    stats["content_capped"] = ctx["capped"]
    if not stats["stopped"] and not stats["aborted"]:
        try:
            storage.file_index_optimize(vacuum=False)
        except Exception:
            log.debug("索引扫描收尾 optimize 失败（忽略）", exc_info=True)
    if on_progress:
        on_progress(stats["scanned"], "")
    return stats


def _norm_root_key(raw) -> str:
    """content_roots 条目 → 与 `_scan_root` 的 root_norm 同口径的键。

    顺序必须是「（裸盘符补分隔符）→ expanduser → abspath → rstrip → normcase」：
    先 rstrip 会把 `C:\` 削成裸 `C:`，而 `abspath('C:')` 是**盘符相对当前目录**
    的语义（cwd 在别的盘时键直接错位）——真机的索引根就是盘符根，键错位 =
    内容索引静默全不生效（2026-10 全面验收在真库副本上抓到，单测当时只用了
    普通临时目录没拦住）。`_scan_root` 侧已经是 abspath→rstrip→normcase 的
    顺序，两侧必须一直同口径。"""
    text = str(raw or "").strip().strip('"')
    if len(text) == 2 and text[1] == ":":
        text += os.sep          # 裸 'C:'：先补成绝对路径再交给 abspath
    text = os.path.abspath(os.path.expanduser(text))
    return os.path.normcase(text.rstrip("\\/"))


def _content_ctx(storage, content_roots, content_budget_mb) -> dict:
    """本轮正文摄取的共享上下文：按根开关 + 全局预算（跨根共享一份）。

    正文只进 FTS：FTS5 缺失时读了也没地方放，直接当全关——缺能力即降级，
    查询侧会把「内容检索不可用」报给用户。预算基线 = 已摄取正文的近似字节
    （file_index_content_bytes）。capped 置位后本轮既不摄取也不触发回填——
    否则 has_content=0 的行会每轮被回填判定打回重写，写放大。"""
    enabled = set()
    if content_roots and storage.file_index_content_available():
        enabled = {_norm_root_key(r) for r in content_roots if str(r).strip()}
    budget = max(0, int(content_budget_mb or 0)) * 1024 * 1024
    used = storage.file_index_content_bytes() if (enabled and budget) else 0
    return {"roots": enabled, "budget": budget, "used": used, "capped": False}


def _scan_root(storage, root, excludes, stats, on_progress, should_stop, ctx):
    root_norm = os.path.normcase(root.rstrip("\\/"))
    with storage.file_index_scan_session():
        _scan_root_entries(storage, root, root_norm, excludes, stats,
                           on_progress, should_stop, ctx)


def _scan_root_entries(storage, root, root_norm, excludes, stats,
                       on_progress, should_stop, ctx):
    root_on = root_norm in ctx["roots"]
    pinyin_ok = pinyin_available()                     # 装了 pypinyin：缺拼音的旧行本轮补上
    rows, batch = [], []

    def flush_batch():
        keys = [entry[0] for entry in batch]
        known = storage.file_index_stat_map(root_norm, keys)
        for key, path, name, size, mtime, is_dir in batch:
            known_row = known.get(key)
            # 预算到顶：先摘掉本轮后续行的内容口径（含回填触发，防写放大）
            content_on = root_on and not ctx["capped"]
            if content_on and ctx["budget"] and ctx["used"] >= ctx["budget"]:
                ctx["capped"] = True
                content_on = False
            # 内容口径关闭的根：库里已有的正文要清掉（一次性，清完不再触发）
            need_clear = (not root_on) and known_row is not None and known_row[3]
            if need_clear or _is_changed(known_row, size, mtime, is_dir,
                                         content_on,
                                         name if not is_dir else "",
                                         pinyin_ok=pinyin_ok):
                content = ""
                if content_on and not is_dir:
                    content = _fm.read_text_snippet(path)
                    # 按实际摄取的 utf8 字节记账（与 file_index_content_bytes
                    # 的字节基线同单位；用 len(chars) 会让中文语料差 3 倍，
                    # 跨重启一个数一个单位，预算闸就成了一笔糊涂账）
                    ctx["used"] += len(content.encode("utf-8", "ignore"))
                    if ctx["budget"] and ctx["used"] >= ctx["budget"]:
                        ctx["capped"] = True
                # 列序 = storage.index_store.FILE_ROW_COLS（唯一真源）；
                # path 不再入库——显示路径由 dir+name 合成。
                rows.append((key, name, os.path.dirname(path),
                             "" if is_dir else _ext_of(name),
                             size, mtime, 1 if is_dir else 0, root_norm,
                             *(_pinyin_columns(name)), content))
            stats["scanned"] += 1
            if len(rows) >= BATCH_ROWS:
                stats["updated"] += storage.file_index_upsert_batch(rows)
                rows.clear()
            if on_progress and stats["scanned"] % 400 == 0:
                on_progress(stats["scanned"], os.path.dirname(path))
        storage.file_index_scan_touch(keys)
        batch.clear()

    stack = [(root, 1)]
    aborted = False
    while stack:
        if should_stop and should_stop():
            aborted = True
            break
        current, depth = stack.pop()
        with closing(_directory_entries(current, stats)) as entries:
            for pos, entry in enumerate(entries):
                # 目录内分段查停止，避免大目录阻塞取消。
                if should_stop and pos and pos % STOP_CHECK_EVERY == 0 and should_stop():
                    aborted = True
                    break
                try:
                    st = entry.stat(follow_symlinks=False)
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue    # 单个条目 stat 失败（被占用/损坏）：跳过，下轮再遇
                if is_dir and _skip_dir(entry.name, depth, excludes):
                    continue
                path = entry.path
                if is_dir:
                    stack.append((path, depth + 1))
                batch.append((os.path.normcase(path), path, entry.name,
                              0 if is_dir else int(st.st_size),
                              int(st.st_mtime * 1000), is_dir))
                if len(batch) >= BATCH_TOUCH:
                    flush_batch()
        if aborted:
            break
    if batch:
        flush_batch()
    if rows:
        stats["updated"] += storage.file_index_upsert_batch(rows)
    if aborted:
        # 中断收尾只落已扫到的行，绝不做陈旧行清理：file_index_scan_finish 的
        # 语义是「本轮 seen 里没有 = 磁盘上已删除」，而中断时 seen 只有半棵树
        # ——拿它去 finish 会把没遍历到的、仍存在的文件整批删出索引（2026-10
        # 实测复现：33 个文件的目录停在第 3 次目录边界后 removed=20，用户点
        # 「停止扫描」搜索结果大面积消失，要等下一轮完整扫描才恢复）。未见行
        # 留给下一轮完整扫描清理。异常路径同理安全：异常直接抛出、走不到这里，
        # 同样不会拿不完整的 seen 去删行。
        stats["aborted"] = True
        log.warning("索引扫描被停止：%s 未走完（已扫 %d 项），本轮跳过陈旧行清理，"
                    "未遍历到的行留给下一轮完整扫描", root_norm, stats["scanned"])
        return
    stats["removed"] += storage.file_index_scan_finish(root_norm)


# 读不了的目录（Public\My Videos 这类拒绝访问的 junction、不受信任的装入点）不会
# 自己变好：每轮增量都再撞一次，只是把同一条错误重报一遍。按路径记「下次允许再试
# 的时刻」，指数退避（10 分钟起、封顶 24 小时）；退避期内照旧把错误记进 stats，
# 前端「N 条目录读取失败」的提示口径不变，只是不再真的去 scandir。
_UNREADABLE: dict[str, tuple[float, int, str]] = {}   # normcase(路径) -> (下次尝试时刻, 连续失败次数, 上次错误)
_UNREADABLE_BASE_SEC = 600.0
_UNREADABLE_MAX_SEC = 24 * 3600.0


def _unreadable_cached(directory: str):
    """返回 (是否该跳过, 上次错误文案)。到期的目录会被放行重试。"""
    hit = _UNREADABLE.get(os.path.normcase(directory))
    if not hit:
        return False, ""
    return time.time() < hit[0], hit[2]


def _unreadable_failed(directory: str, message: str) -> None:
    key = os.path.normcase(directory)
    n = (_UNREADABLE.get(key) or (0.0, 0, ""))[1] + 1
    delay = min(_UNREADABLE_BASE_SEC * (2 ** (n - 1)), _UNREADABLE_MAX_SEC)
    _UNREADABLE[key] = (time.time() + delay, n, message)


def _directory_entries(directory, stats):
    skip, last_msg = _unreadable_cached(directory)
    if skip:
        _note_error(stats, last_msg)
        return
    try:
        with os.scandir(directory) as entries:
            yield from entries
    except OSError as e:
        message = f"无法读取：{directory}（{e}）"
        _unreadable_failed(directory, message)
        _note_error(stats, message)
    else:
        _UNREADABLE.pop(os.path.normcase(directory), None)


def _is_changed(known_row, size: int, mtime: int, is_dir: bool,
                index_content: bool = False, name: str = "",
                pinyin_ok: bool = False) -> bool:
    """增量比对：与库中 (size, mtime, is_dir, 有内容?, 有拼音?) 快照判断该行是否要重写。

    文件按毫秒精确比对；目录的 mtime 会被子项增删拨动，且 NTFS 目录元数据
    存在毫秒级懒写（stat 可能先读到旧值、稍后才落定）——给 2 秒容差，
    否则每次重扫都会为同一目录空转重写。真变化（≥2s）照常刷新。
    开启了内容索引时，「文本类文件但库里没有内容」也要补写一次（首扫/开关打开后）。
    拼音同理自愈：装了 pypinyin 后，「中文名但库里没有拼音」补写一次——
    否则旧索引（装包前建的）永远不会出现拼音命中，而增量扫描平时跳过未变行。
    """
    if known_row is None:
        return True
    k_size, k_mtime, k_dir, k_has_content, k_has_py = known_row
    if k_dir != (1 if is_dir else 0):
        return True
    if is_dir:
        return abs(k_mtime - mtime) > 2000
    if (k_size, k_mtime) != (size, mtime):
        return True
    if index_content and not k_has_content and _ext_of(name) in _CONTENT_EXTS:
        return True
    if pinyin_ok and not k_has_py and _has_hanzi(os.path.splitext(str(name or ""))[0]):
        return True
    return False


def _note_error(stats, message):
    if len(stats["errors"]) < MAX_ERRORS:
        stats["errors"].append(message)
    elif len(stats["errors"]) == MAX_ERRORS:
        stats["errors"].append("（更多错误已省略）")


def reindex_paths(storage, roots, paths, content_roots=(), content_budget_mb=0):
    """对少量已知路径做即席统计并落库（文件页操作后让搜索立即跟上）。

    root 归属必须按 roots 前缀反查——root='' 的行不属于任何扫描根，
    删改之后永远清不掉，会变成幽灵结果。不在任何根下的路径直接跳过
    （它们本来就不该出现在索引里）。目录不递归（下一轮全量扫描收敛）。
    内容口径与 scan 完全同源（content_roots 按根 + 预算；此前无条件读正文，
    设置关着也照读，两套口径）；FTS5 缺失 / 预算到顶 / 根未开正文都只写空串
    ——顺带把已索引正文清掉，与增量扫描的关闸语义一致。
    """
    ctx = _content_ctx(storage, content_roots, content_budget_mb)
    roots_norm = []
    for raw in roots or []:
        full = os.path.abspath(os.path.expanduser(str(raw or "")))
        roots_norm.append((os.path.normcase(full.rstrip("\\/")), full))
    rows = []
    budget_logged = False
    for raw in paths:
        path = os.path.abspath(os.path.expanduser(str(raw or "")))
        key = os.path.normcase(path)
        root_norm = next((kn for kn, _ in roots_norm
                          if key == kn or key.startswith(kn + os.sep)), None)
        if root_norm is None:
            continue
        try:
            st = os.stat(path)
        except OSError:
            continue
        is_dir = os.path.isdir(path)
        content = ""
        want = (not is_dir and root_norm in ctx["roots"]
                and not ctx["capped"]
                and (not ctx["budget"] or ctx["used"] < ctx["budget"]))
        if want:
            content = _fm.read_text_snippet(path)
            ctx["used"] += len(content.encode("utf-8", "ignore"))   # 字节口径，同 scan
            if ctx["budget"] and ctx["used"] >= ctx["budget"]:
                ctx["capped"] = True
                if not budget_logged:
                    budget_logged = True
                    log.info("内容索引预算已满（%dMB），后续热更新不再摄取正文",
                             content_budget_mb)
        rows.append((key, os.path.basename(path), os.path.dirname(path),
                     "" if is_dir else _ext_of(path),
                     0 if is_dir else int(st.st_size), int(st.st_mtime * 1000),
                     1 if is_dir else 0, root_norm,
                     *(_pinyin_columns(os.path.basename(path))), content))
    return storage.file_index_upsert_batch(rows)


def drop_paths(storage, paths):
    """索引里直接删掉这些路径的行（删除/改名/移动的源路径；成败由下一轮扫描兜底）。"""
    keys = [os.path.normcase(os.path.abspath(os.path.expanduser(str(p)))) for p in paths or []]
    return storage.file_index_delete_paths(keys)


# ---------- 查询语法 ----------

# 语法关键词注册表：加一个前缀 = 改这一处 + parse_query 的分支 + 提示文案
_KEYWORDS = ("ext", "size", "mtime", "path", "内容", "content")

_SIZE_RE = re.compile(r"^(>=|<=|>|<)?(\d+(?:\.\d+)?)\s*([kmgt]?)b?$", re.IGNORECASE)
_MDATE_RE = re.compile(r"^(>=|<=|>|<)?(\d{4})-(\d{1,2})-(\d{1,2})$")
_SIZE_UNITS = {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3, "t": 1024 ** 4}


def parse_query(text: str) -> dict:
    """查询文本 → 结构化条件。

    语法：`ext:pdf,doc`、`size:>10M` / `size:<500K`、`mtime:>2026-01-01`、
    `path:报告`、`内容:预算`（正文检索，先索引过的文本/代码类）；不带前缀的
    词按名称（含拼音）匹配，多词 AND。无法理解的表达式记进 errors
    （前端提示），不静默当普通词。
    """
    out = {"tokens": [], "exts": [], "size_min": None, "size_max": None,
           "mtime_min": None, "mtime_max": None, "path_like": "",
           "content_tokens": [], "errors": []}
    for raw in str(text or "").split():
        token = raw.strip()
        if not token:
            continue
        key, sep, value = token.partition(":")
        key_l = key.lower()
        if sep and key_l in _KEYWORDS and value:
            if key_l == "ext":
                out["exts"] += [e.strip().lstrip(".").lower()
                                for e in value.split(",") if e.strip()]
            elif key_l == "size":
                m = _SIZE_RE.match(value)
                if not m:
                    out["errors"].append(f"无法理解的大小条件：{token}")
                    continue
                num = int(float(m.group(2)) * _SIZE_UNITS[m.group(3).lower()])
                if (m.group(1) or ">") in (">", ">="):
                    out["size_min"] = num
                else:
                    out["size_max"] = num
            elif key_l == "mtime":
                m = _MDATE_RE.match(value)
                if not m:
                    out["errors"].append(f"无法理解的日期条件：{token}（示例 mtime:>2026-01-01）")
                    continue
                try:
                    ts = int(time.mktime((int(m.group(2)), int(m.group(3)),
                                          int(m.group(4)), 0, 0, 0, 0, 0, -1)) * 1000)
                except (ValueError, OverflowError):
                    out["errors"].append(f"无效日期：{token}")
                    continue
                if (m.group(1) or ">") in (">", ">="):
                    out["mtime_min"] = ts
                else:
                    out["mtime_max"] = ts + 86_400_000 - 1   # <日期 含当天整天
            elif key_l in ("内容", "content"):
                out["content_tokens"].append(value)
            else:   # path
                out["path_like"] = value
        else:
            out["tokens"].append(token)   # 未知前缀 / 裸词都按名称匹配
    return out


def search(storage, text: str, limit: int = 200) -> dict:
    """执行查询：语法解析 → 条件拼 SQL（全部参数化）→ 行结果。

    排序 = 命中质量（前缀 > 子串 > 其余）→ 目录在前 → 打开过的最多
    （file_usage）→ 最近修改 → 名称。找得快不止靠索引，排序同样关键：
    字典序会把真正想要的埋在 100 条上限之外。
    """
    from .storage import _like_token
    parsed = parse_query(text)
    # 内容检索依赖 FTS5（v3 起正文只进 FTS）：不可用必须报出来并返回空——
    # 把条件丢掉返回全量结果是静默错，比报错糟得多。
    if parsed["content_tokens"] and not storage.file_index_content_available():
        parsed["errors"].append(
            "内容检索不可用：当前 SQLite 缺少 FTS5，正文未建立索引")
        return {"parsed": parsed, "results": [], "total": 0, "accounted": 0}
    conds, args = [], []
    name_sql, name_args = storage.file_index_name_cond(parsed["tokens"])
    if name_sql:
        conds.append(name_sql)
        args += name_args
    content_sql, content_args = storage.file_index_content_cond(parsed["content_tokens"])
    if content_sql is None:     # FTS 不可用 / 词里没有可检索片段（上面已兜 FTS 缺失）
        parsed["errors"].append("无法用于内容检索的词（只有标点/符号）")
        return {"parsed": parsed, "results": [], "total": 0, "accounted": 0}
    if content_sql:
        conds.append(content_sql)
        args += content_args
    if parsed["exts"]:
        marks = ",".join("?" * len(parsed["exts"]))
        conds.append(f"fi.ext IN ({marks})")
        args += parsed["exts"]
    if parsed["size_min"] is not None:
        conds.append("fi.size >= ?")
        args.append(parsed["size_min"])
    if parsed["size_max"] is not None:
        conds.append("fi.size <= ?")
        args.append(parsed["size_max"])
    if parsed["mtime_min"] is not None:
        conds.append("fi.mtime >= ?")
        args.append(parsed["mtime_min"])
    if parsed["mtime_max"] is not None:
        conds.append("fi.mtime <= ?")
        args.append(parsed["mtime_max"])
    if parsed["path_like"]:
        # v3 主表不存 path 原文，过滤走 path_key（normcase 的小写全路径）：
        # SQLite LIKE 对 ASCII 大小写不敏感，语义与旧 fi.path LIKE 等价；
        # 仅「非 ASCII 字符大小写不同」这一种命中差异（normcase 会 lower 整串）。
        # ESCAPE 必须与 _like_token 的 \ 转义成对出现，否则 \% 会被当成
        # 「字面反斜杠 + 通配符」，搜 100% / a_b 一条也命不中（与 like_all 同口径）
        conds.append("fi.path_key LIKE ? ESCAPE '\\'")
        args.append(f"%{_like_token(parsed['path_like'])}%")
    where = " AND ".join(conds)
    # 相关度：每个词各算一档（前缀 0 / 子串 1 / 其余 2），多词求和（越小越靠前）
    rank_parts, order_args = [], []
    for token in parsed["tokens"]:
        token_like = _like_token(token)
        rank_parts.append(
            "CASE WHEN fi.name LIKE ? ESCAPE '\\' THEN 0"
            " WHEN fi.name LIKE ? ESCAPE '\\' THEN 1 ELSE 2 END")
        order_args += [f"{token_like}%", f"%{token_like}%"]
    order_sql = ""
    if rank_parts:
        order_sql = (f"({'+'.join(rank_parts)}), fi.is_dir DESC,"
                     " COALESCE(u.hits, 0) DESC, fi.mtime DESC,"
                     " fi.name COLLATE NOCASE ASC")
    rows = storage.file_index_query(where, args, limit,
                                    order_sql=order_sql, order_args=order_args)
    # 命中未达 limit 时无需再跑第二次查询；满页时用 cap=1000 截断计数，避免宽词全表扫描
    if len(rows) < limit:
        total = len(rows)
    else:
        total = storage.file_index_count_where(where, args, cap=1000)
    return {"parsed": parsed, "results": rows, "total": total,
            "accounted": len(rows)}


def dir_size_breakdown(rows, directory) -> dict:
    """目录占用一级汇总：索引行的 path 前缀聚合（递归大小并入第一段）。

    rows 来自 storage.file_index_subtree_rows（目录前缀下的全部索引行）。
    返回 {items: [{name, is_dir, size, files}], total}——目录大小是
    「已索引文件」的和，未建索引的目录不在其中（前端会提示先建立索引）。
    """
    base = os.path.abspath(str(directory or "")).rstrip("\\/")
    base_len = len(base) + 1
    agg = {}
    total = 0
    for path, size, is_dir in rows or []:
        text = str(path)
        rest = text[base_len:]
        if not rest:
            continue
        seg = rest.split(os.sep, 1)[0]
        item = agg.setdefault(seg, {"name": seg, "is_dir": False,
                                    "size": 0, "files": 0})
        if rest == seg and is_dir:
            item["is_dir"] = True
        if not is_dir:
            item["size"] += int(size or 0)
            item["files"] += 1
            total += int(size or 0)
    items = sorted(agg.values(), key=lambda x: -x["size"])
    return {"items": items[:300], "total": total, "count": len(items)}
