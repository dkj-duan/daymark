"""存储层纯函数工具：时间戳、脏标量归一 to_int、LIKE 搜索片段、作者过滤、重复规则、数据目录标记。"""
import logging
import os
import time

log = logging.getLogger("vigil.storage")

# to_int 认的日期时间格式：快照里真实出现过空格与 T 两种分隔（2026-10-15 事故
# 的 16 行里两种都有），分钟精度兜底、带秒常见；都按本地时区转毫秒。
_DT_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
               "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d")


def now_ms() -> int:
    return int(time.time() * 1000)


def to_int(value, default=0) -> int:
    """脏标量 → int 的唯一闸（时间字段还能吃日期字符串）。

    2026-10-15 真实事故：设备 rookie-f09505 的云端快照里 16 行 created_at 是
    '2026-10-14 23:52:36' 这类日期字符串，pull 侧 `int()` 抛 ValueError →
    此后每一轮拉取全灭，日志只剩 scheduler 一行「同步任务 pull 失败」。
    规则：数字照转；常见日期格式按本地时区转毫秒；都不行回落 default 并记
    warning——一行脏数据既不许拖垮整轮同步，也不许静默吞掉。
    调用点覆盖同步收端（apply_remote_* / merge_rows）与出端（snapshot_rows），
    别再出现第四种散装 int() 强转。"""
    if value is None:
        return default
    if isinstance(value, bool):        # bool 是 int 子类，脏 JSON true/false 单独走
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).strip()
    if not s:
        return default
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return int(float(s))           # "1791993181850.0" / 科学计数法
    except ValueError:
        pass
    base = s.split(".")[0]             # "…01:24:27.123" 丢掉毫秒尾巴再试
    for fmt in _DT_FORMATS:
        try:
            return int(time.mktime(time.strptime(base, fmt))) * 1000
        except ValueError:
            continue
    log.warning("同步字段无法按整数/日期解析，按 %s 处理：%r", default, s[:60])
    return default


def normalize_author_filter(value) -> str:
    """上传人过滤规范化：接受 str（逗号分隔）或 list，返回逗号连接串；空表示不过滤。"""
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        parts = [str(v).strip() for v in value]
    else:
        parts = [p.strip() for p in str(value).split(",")]
    seen, out = set(), []
    for p in parts:
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return ",".join(out)


def parse_author_filter(value) -> list:
    """author_filter 字符串 → 去重后的作者列表。"""
    s = normalize_author_filter(value)
    return s.split(",") if s else []


def bool_int(v) -> int:
    """布尔 → SQLite 整数列（0/1），白名单更新 _patch_row 的常用 transform。"""
    return 1 if v else 0


def _like_token(tok: str) -> str:
    """把搜索词里的 LIKE 通配符转义掉：搜 "100%" / "a_b" 要按字面匹配，
    否则会命中一堆不相关的条目，前端按原词高亮还什么都标不出来。"""
    return tok.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def like_all(cols: tuple, q: str) -> tuple:
    """多关键词模糊匹配的 SQL 片段：按空格拆词，词之间 AND、词内命中任意列即可。

    这样 "日志 搜索" 能命中「开发日志的搜索功能」，比整串 %q% 更符合
    随手输两三个词的搜法；SQLite 的 LIKE 对 ASCII 大小写不敏感，中文按字匹配。
    返回 ("(a LIKE ? ESCAPE '\\' OR b LIKE ? ESCAPE '\\') AND (...)", [参数...])，
    无关键词时返回 ("", [])。
    """
    tokens = [t for t in str(q or "").split() if t]
    if not tokens:
        return "", []
    one = "(" + " OR ".join(f"{c} LIKE ? ESCAPE '\\'" for c in cols) + ")"
    conds = " AND ".join([one] * len(tokens))
    args = [f"%{_like_token(t)}%" for t in tokens for _ in cols]
    return conds, args


# ---------- FTS5 全文索引（search_index） ----------

def fts_seg_text(text) -> str:
    """索引侧字符切分：逐字符插空格。unicode61 默认把整串中文当一个 token，
    拆成单字后查询侧用同款切分包成短语，才能得到与 LIKE 一致的子串匹配
    （"日志" 能命中 "开发日志"）。作为 SQLite 函数 fts_seg 注册在连接上，
    同步触发器与回填都走它，保证索引与查询两侧切分口径永远一致。
    （名称索引用这份；正文索引用 content_seg——全逐字会把热字母当短语位置
    锚，真库实测一次 1.2 秒，见 content_seg。）"""
    return " ".join(text or "")


def is_hanzi(ch: str) -> bool:
    """单字是否汉字。放 storage.util 是因为 domain（file_index 的拼音自愈）与
    storage（正文分词）两侧都要用，storage 不许反向 import domain。"""
    return "一" <= ch <= "鿿"


def content_seg(text) -> str:
    """正文索引侧分词：**CJK 逐字、字母数字串整段**（词 + 前缀语义）。

    与名称索引的 fts_seg_text（全程逐字）刻意不同：正文若也全逐字，查询短语
    会把超热的单字母（如 import 的 i）当位置锚逐个扫——932MB 真库语料实测
    一次 MATCH 1.2 秒（2026-10 全面验收）。改成词级后 ASCII 走词/前缀
    （与 Lucene / Windows Search 的内容检索同口径；中段子串不再命中——
    `内容:mport` 不中 import），CJK 保持逐字（"预算" 短语 = 子串语义不变）。
    查询侧口径在 index_store._content_runs，两边必须一起改（有测试锁）。"""
    out, word = [], []
    for ch in str(text or ""):
        if is_hanzi(ch):
            if word:
                out.append("".join(word))
                word = []
            out.append(ch)
        elif ch.isalnum():
            word.append(ch)
        elif word:
            out.append("".join(word))
            word = []
    if word:
        out.append("".join(word))
    return " ".join(out)


def fts_match(q: str):
    """用户查询 → FTS5 MATCH 表达式；返回 None 表示这个查询交给 LIKE 更准。

    按空格拆词、词间 AND（与 like_all 同口径），每个词包成逐字短语
    `"记 录"`——纯字母数字的词才敢这么包：标点/下划线会被 unicode61 丢掉，
    短语会失真（搜 "a_b" 命中 "ab"），这类词整个查询回落 LIKE 走字面匹配。
    词内只可能有字母数字，不携带 FTS5 语法字符，无需转义。
    """
    tokens = str(q or "").split()
    if not tokens:
        return None
    parts = []
    for t in tokens:
        if not all(ch.isalnum() for ch in t):
            return None
        parts.append('"' + " ".join(t) + '"')
    return " ".join(parts)


# ---------- 数据目录标记（设置里更换数据文件夹后，重启时据此定位） ----------

def data_dir_marker() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "vigil", "data_location.txt")


def read_data_dir_marker():
    """标记文件里记录的自定义数据目录；不存在或目录无效返回 None。"""
    try:
        with open(data_dir_marker(), encoding="utf-8") as f:
            path = f.read().strip()
        return path if path and os.path.isdir(path) else None
    except OSError:
        return None


def write_data_dir_marker(path: str):
    import tempfile

    marker = data_dir_marker()
    directory = os.path.dirname(marker)
    os.makedirs(directory, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as f:
            temporary = f.name
            f.write(path)
        os.replace(temporary, marker)
        temporary = None
    finally:
        if temporary is not None:
            try:
                os.remove(temporary)
            except OSError:
                log.warning("清理未发布的数据目录标记失败", exc_info=True)



def next_repeat_due(repeat: str, base_ms: int, dom: int = 0) -> int:
    """重复任务的下一次截止时间。base 取原截止时刻（无截止由调用方传当前时刻）。

    dom：月度目标日（1-31）。1/31 滚到 2/28 后若只用 dt.day，会永远停在 28；
    带上原始 dom 才能在 3/31、5/31 等月份回到月末 31。
    """
    import calendar
    import datetime
    dt = datetime.datetime.fromtimestamp(base_ms / 1000)
    if repeat == "daily":
        dt += datetime.timedelta(days=1)
    elif repeat == "weekly":
        dt += datetime.timedelta(days=7)
    elif repeat == "weekdays":
        dt += datetime.timedelta(days=1)
        while dt.weekday() >= 5:  # 5=周六 6=周日
            dt += datetime.timedelta(days=1)
    elif repeat == "monthly":
        target = dom if dom and 1 <= dom <= 31 else dt.day
        y, m = (dt.year + 1, 1) if dt.month == 12 else (dt.year, dt.month + 1)
        dt = dt.replace(year=y, month=m,
                        day=min(target, calendar.monthrange(y, m)[1]))
    else:
        return base_ms
    return int(dt.timestamp() * 1000)


def advance_repeat(repeat: str, base_ms: int, not_before_ms: int, dom: int = 0) -> int:
    """把重复规则从 base_ms 一直滚到 **严格晚于** not_before_ms。

    逾期多日的任务若只加一档，完成后的「下一次」仍在过去，表现为永远逾期。
    不认识的规则原样返回 base_ms。为防死循环，最多滚 400 档（约 1 年日更）。
    """
    if not repeat:
        return base_ms
    t = base_ms
    for _ in range(400):
        nxt = next_repeat_due(repeat, t, dom=dom)
        if nxt <= t:          # 规则无效或不再前进
            return nxt if nxt > not_before_ms else base_ms
        t = nxt
        if t > not_before_ms:
            return t
    return t
