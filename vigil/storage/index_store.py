"""文件索引独立库（file_index.db）：连接与建表 / 批量双写 / 扫描会话 / 查询。

为什么要独立库：索引本体（百万行、内容 FTS 数 GB）的维护成本不能压在主库的
全局锁上——2026-10-16 实测，每小时整盘增量扫描的收尾要连续持锁 53 秒，期间
截图入库、剪贴板、页面轮询全部排队（日志里 40-50s 的请求簇全对齐「文件索引
增量完成」）。索引是可重建的缓存数据，搬进自己的 SQLite 文件、自己的连接 +
自己的锁之后，主库与索引维护互不影响（与 Everything / Windows Search 的
「索引独立存储」同一架构方向）。

schema v3（2026-10 存储瘦身，对齐成熟工具的「最小字段集」原则）：
- 主表**不存 path 原文、不存 content 正文**：显示路径由 dir+name 合成
  （_path_expr，name 为空的盘根行直接是 dir），正文只进 FTS，主表留
  has_content 标记位供增量回填判定。同一路径曾存 4 份（path / path_key /
  dir / FTS 的 path_key 列），33.8 万行实测 279MB，瘦身后约 185MB；内容
  索引全开时省下的原文副本约 1GB（FTS contentless 再省一份，见下）。
- 两张 FTS 表**不带 path_key 列**：FTS 行以 rowid = file_index.id 关联
  （条件是 `fi.id IN (SELECT rowid …)`）。fts5 对 UNINDEXED 列没有索引，
  按 path_key 查/删是逐条全表线性扫描（实测 3 万行时 3.7ms/条）。
- FTS 按能力阶梯创建（_probe_fts_mode，缺能力即降级，主路径不挂）：
  2 = contentless（content='' + contentless_delete=1，SQLite≥3.43：只存
  倒排不存正文副本，中文语料实测 1.39× 原文 vs 存正文的 4.22×）；
  1 = 普通 FTS（照旧存正文，只少 path_key 列）；0 = 无 FTS5（名称回落
  主表 LIKE，内容检索显式不可用，由调用方在 parsed.errors 报出来）。
  contentless 表读列值只会拿到 None（不报错），所以本模块对 FTS 的读法
  只允许 rowid / MATCH——测试 test_fts_column_values_never_read 钉住。
- 正文分词（util.content_seg / _content_runs，两边同改）＝ **CJK 逐字 +
  字母数字整词/前缀**：内容检索因此是「词 + CJK 子串」语义、不是 ASCII
  子串——全逐字会把超热单字母（如 import 的 i）当短语位置锚，932MB 真库
  实测一次 MATCH 1.2 秒；名称分词保持全逐字（子串语义、且名字短不热）。
- user_version=3：版本不符的旧库**整库清空重建**（旧列没法原地改，索引是
  可重建缓存，绝不 ALTER 用户数据），重建后 VACUUM 让瘦身真正落盘（DROP
  只挂 freelist 不缩文件），并置 upgraded 标记——门面收到后把主库
  files_index_meta 置为 schema_upgraded，前端横幅提示「需重建」。

- 唯一写者仍是索引器（vigil/file_index.py 的 scan），一律走 Storage 门面的
  file_index_* 方法进来；本类不对 storage 之外直接暴露。
- 排序用的「最近打开」记录在主库（file_usage，≤500 行）：查询时由门面读出
  传进来，灌进本连接的 TEMP 镜像表参与 JOIN——独立库不反向依赖主库。
- 主库是 :memory:（测试）时索引库同样取 :memory:，每个 Storage 私有一份。
- 索引库不参与 backup_to：它是可重建缓存，备份主库即可。
"""
from __future__ import annotations

import logging
import os
import sqlite3
import threading
from contextlib import contextmanager

from .util import (_like_token, content_seg, fts_match, fts_seg_text,
                   is_hanzi)

log = logging.getLogger("vigil.storage")

# （收尾分块行数 FINISH_CHUNK 是 FileIndexStore 的类属性：测试要按实例收窄
# 强制走分块路径）

# 索引库结构版本。bump = 旧库清空重建（见模块 docstring），门面负责把
# upgraded 翻译成主库 meta 的「需重建」标记。
SCHEMA_VERSION = 3

# 索引器构造元组的列序（vigil/file_index.py 的 scan / reindex_paths 按它对齐；
# 这是唯一真源，storage/files.py 门面只 re-export）。content 是**入参载体**：
# 读出来的正文经它进 FTS，主表只落 has_content 标记，不存原文。
FILE_ROW_COLS = ("path_key", "name", "dir", "ext", "size", "mtime",
                 "is_dir", "root", "py_init", "py_full", "content")

SCHEMA = """
-- 文件索引（文件管理页的本地搜索）：唯一写路径是索引器（file_index.scan），
-- path_key = normcase(绝对路径) 作 UPSERT 键（Windows 大小写不敏感）；
-- py_init/py_full 是拼音列（pypinyin 可选依赖，缺包为空串）。
-- v3：path 原文改由 dir+name 合成；content 原文删除，has_content 只是
-- 「正文已在 FTS」的标记（增量回填判定的信号源）；updated_at 只写不读，删。
CREATE TABLE IF NOT EXISTS file_index (
    id          INTEGER PRIMARY KEY,
    path_key    TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    dir         TEXT NOT NULL DEFAULT '',
    ext         TEXT NOT NULL DEFAULT '',
    size        INTEGER NOT NULL DEFAULT 0,
    mtime       INTEGER NOT NULL DEFAULT 0,
    is_dir      INTEGER NOT NULL DEFAULT 0,
    root        TEXT NOT NULL DEFAULT '',
    py_init     TEXT NOT NULL DEFAULT '',
    py_full     TEXT NOT NULL DEFAULT '',
    has_content INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_file_index_root ON file_index (root);
CREATE INDEX IF NOT EXISTS idx_file_index_ext ON file_index (ext);
CREATE INDEX IF NOT EXISTS idx_file_index_size ON file_index (size DESC) WHERE is_dir = 0;
CREATE INDEX IF NOT EXISTS idx_file_index_mtime ON file_index (mtime DESC);
-- v2 还有个 idx_file_index_name：排序用 COLLATE NOCASE、LIKE 是通配前缀，
-- 都用不上二进制序的 name 索引——纯死重（33.8 万行约 9.5MB），迁移时随
-- DROP TABLE 一起消失（CREATE INDEX IF NOT EXISTS 不会删存量索引，别加回来）。
"""

# FTS 表的列（文本都来自索引器）。path_key 列已删——FTS 行靠 rowid 关联主表 id。
_FTS_COLS = "name, py_init, py_full"
_CONTENT_COLS = "body"


def _fts_ddl(mode: int) -> str:
    """按能力模式生成 FTS 建表语句（mode 0 = 不建，走 LIKE 回落）。"""
    if mode <= 0:
        return ""
    # contentless（mode 2）：正文/拼音副本一概不存，只留倒排——省一半以上体积。
    extra = ", content='', contentless_delete=1" if mode == 2 else ""
    return (
        "CREATE VIRTUAL TABLE IF NOT EXISTS file_fts USING fts5("
        f"{_FTS_COLS}, tokenize='unicode61'{extra});"
        "CREATE VIRTUAL TABLE IF NOT EXISTS file_content_fts USING fts5("
        f"{_CONTENT_COLS}, tokenize='unicode61'{extra});"
    )


def _probe_fts_mode() -> int:
    """探测本机 SQLite 的 FTS5 能力：2=contentless / 1=普通 FTS5 / 0=没有。

    用独立内存连接探测，不污染索引库；contentless_delete 是 SQLite 3.43+ 的
    选项，打包版 Python 的 sqlite 版本可能更老——探测不到就降级到 1（照旧存
    正文），功能不缺只是体积收益少一档。"""
    con = sqlite3.connect(":memory:")
    try:
        try:
            con.execute("CREATE VIRTUAL TABLE p USING fts5"
                        "(x, content='', contentless_delete=1)")
            return 2
        except sqlite3.OperationalError:
            pass
        try:
            con.execute("CREATE VIRTUAL TABLE p USING fts5(x)")
            return 1
        except sqlite3.OperationalError:
            return 0
    finally:
        con.close()


def _path_expr(alias: str = "") -> str:
    """显示路径的 SQL 合成式（主表已不存 path 列）：dir + 分隔符 + name。

    name 为空的行（盘根/极端 reindex）直接返回 dir——不能拼
    dir || sep || ''，那会多出一个反斜杠。别在别处各写一份这个表达式。"""
    a = f"{alias}." if alias else ""
    return (f"CASE WHEN {a}name = '' THEN {a}dir"
            f" ELSE {a}dir || '\\' || {a}name END")


def _content_runs(token: str) -> list:
    """把正文查询词切成 (kind, run)：'cjk'（逐字片段）/ 'word'（字母数字整词）。

    与 util.content_seg 的**正文索引侧分词**同口径，两边必须一起改：CJK 片段
    在查询里拼成逐字短语（= 子串语义），整词走前缀（边打边搜也能中）。
    替代了旧的 _alnum_runs（全文逐字切分 + 短语：热字母位置扫描 1.2s/查，
    2026-10 全面验收在 932MB 真库语料上实测）。"""
    runs = []
    cur_kind, cur = None, []

    def flush():
        nonlocal cur_kind, cur
        if cur:
            runs.append((cur_kind, "".join(cur)))
        cur_kind, cur = None, []

    for ch in str(token or ""):
        kind = "cjk" if is_hanzi(ch) else ("word" if ch.isalnum() else None)
        if kind is None:
            flush()
            continue
        if kind != cur_kind:
            flush()
            cur_kind = kind
        cur.append(ch)
    flush()
    return runs


def index_db_path(main_db_path: str) -> str:
    """独立索引库路径：与主库同目录（:memory: 测试库同样取 :memory:）。
    注意 Storage.__init__ 会把路径 abspath——":memory:" 变成「<cwd>\\:memory:」，
    所以按 basename 识别（Windows 文件名本就不允许含冒号）。"""
    text = str(main_db_path)
    if text == ":memory:" or os.path.basename(text) == ":memory:":
        return ":memory:"
    return os.path.join(os.path.dirname(os.path.abspath(text)),
                        "file_index.db")


class FileIndexStore:
    """file_index.db 的存取：独立连接 + 独立锁，方法与原 FilesStorageMixin 同名。"""

    # 收尾分块行数：每块一个独立事务，块间释放锁（老实现反连接全表扫一次锁几十秒）
    FINISH_CHUNK = 2000

    def __init__(self, path: str):
        self.path = os.path.abspath(path) if path != ":memory:" else path
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._apply_pragmas()
        self._usage_sig = None                            # 缓存已同步进 usage_mirror 的签名，避免每次搜索重写临时表
        # upgraded：本次打开把旧版结构清空重建了。门面（storage/files.py）负责
        # 把它翻译成主库 meta 的 schema_upgraded 标记——index_store 不碰主库。
        self.upgraded = False
        self._fts_mode = _probe_fts_mode()
        self._init_schema()

    def _apply_pragmas(self) -> None:
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        # 读性能 PRAGMA：针对百万行 / 数 GB 索引库大幅减少系统调用与磁盘抖动
        # 扫描的已见路径可达数十万条，临时页写磁盘并限制其缓存。
        self._db.execute("PRAGMA temp_store=FILE")
        self._db.execute("PRAGMA temp.cache_size=-8192")
        self._db.execute("PRAGMA cache_size=-64000")      # 64MB 页缓存（默认仅 2MB）
        self._db.execute("PRAGMA mmap_size=268435456")    # 256MB 内存映射读
        self._db.execute("PRAGMA busy_timeout=5000")

    def _reopen_fresh(self) -> bool:
        """关掉连接、删掉库文件（含 -wal / -shm）、重新打开。索引库是纯缓存。"""
        try:
            self._db.close()
        except sqlite3.Error:
            pass
        if self.path != ":memory:":
            for suffix in ("", "-wal", "-shm"):
                try:
                    os.remove(self.path + suffix)
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    log.warning("旧索引库文件删不掉（%s%s）：%s", self.path, suffix, exc)
                    self._db = sqlite3.connect(self.path, check_same_thread=False)
                    self._db.row_factory = sqlite3.Row
                    self._apply_pragmas()
                    return False
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._apply_pragmas()
        return True

    def _fts_incompatible(self) -> bool:
        """存量库的 FTS 形态是否超出本机 SQLite 能力（contentless_delete 需 3.43+）。

        _probe_fts_mode 只测运行时能不能建 contentless 表；老 SQLite 打开由新版
        建好的库时，建表语句要到第一次访问才被解析，照样抛 unrecognized option:
        contentless_delete——每轮增量都失败、30 分钟后重试，无限循环（旧安装包
        读新库的实测现象）。只读 sqlite_master 不会触发解析，可以安全探测。
        """
        if self._fts_mode >= 2:
            return False
        try:
            row = self._db.execute(
                "SELECT sql FROM sqlite_master WHERE name = 'file_fts'").fetchone()
        except sqlite3.Error:
            return False
        sql = str(row[0]) if row else ""
        return bool(sql) and "contentless_delete" in sql

    def _init_schema(self):
        """按 user_version 决定「建新 / 清旧重建」，并落 FTS 能力模式。

        迁移只清索引行、绝不碰用户的文件；清旧后显式 VACUUM（否则 DROP 出来
        的页只挂 freelist，磁盘上一点不瘦，用户看不到任何收益）。首开旧库的
        这几秒 VACUUM 会让同一次的 status/搜索请求排队——一次性代价，可接受。"""
        ver = int(self._db.execute("PRAGMA user_version").fetchone()[0])
        had_tables = self._db.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'file_index'"
        ).fetchone() is not None
        # 存量库的 FTS 形态本机 SQLite 解析不了：老运行时连 DROP 都做不到（删虚拟表
        # 要先连上它，连接时就报错），只能整库重建——同 schema 升级一个口径
        forced = False
        if ver == SCHEMA_VERSION and self._fts_incompatible():
            log.warning(
                "索引库的全文索引形态（contentless）需要 SQLite 3.43+，本机是 %s；"
                "索引库是缓存，清空后由调度器自动重新扫描", sqlite3.sqlite_version)
            forced = self._reopen_fresh()
            if forced:
                ver = 0
                had_tables = False
        if ver != SCHEMA_VERSION:
            # 老结构（v1/v2 或无版本标记的老库）：列没了、FTS 形态换了，原地
            # 改等于手改用户库——整库重建才是缓存库的正确姿势。
            self._db.executescript(
                "DROP TABLE IF EXISTS file_fts;"
                "DROP TABLE IF EXISTS file_content_fts;"
                "DROP TABLE IF EXISTS file_index;")
            self._db.commit()
            if had_tables:
                self._db.execute("VACUUM")    # 瘦身要真正缩文件
            self.upgraded = had_tables or forced
        self._db.executescript(SCHEMA)
        self._fts_ok = self._create_fts_schema(self._fts_mode)
        self._db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self._db.commit()
        if had_tables and self.upgraded:
            # 清旧后主文件还带着旧尾部（page_count 已是新值、getsize 却是旧
            # 字节），checkpoint(TRUNCATE) 才把它截断——放在建表之后，把 VACUUM
            # 与新 schema 的页一并落定，否则本次会话 status 的 db_size 读到的
            # 是失真值（真库副本实测读到过 4KB）。schema 升级只付这一次。
            self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def _create_fts_schema(self, mode: int) -> bool:
        if mode <= 0:
            log.warning("SQLite 不支持 FTS5，文件搜索回落 LIKE、内容检索不可用")
            return False
        try:
            self._db.executescript(_fts_ddl(mode))
            return True
        except sqlite3.OperationalError:
            # 半途失败可能留下缺胳膊少腿的表：清掉再回落，宁可没有也别半残
            log.warning("FTS 建表失败，文件搜索回落 LIKE、内容检索不可用",
                        exc_info=True)
            for table in ("file_fts", "file_content_fts"):
                try:
                    self._db.execute(f"DROP TABLE IF EXISTS {table}")
                except sqlite3.OperationalError:
                    log.warning("残留 FTS 表 %s 清除失败", table, exc_info=True)
            return False

    def close(self):
        with self._lock:
            self._db.close()

    def _commit(self):
        self._db.commit()

    def _file_ids_map(self, path_keys) -> dict:
        """path_key → file_index.id。FTS 行一律以 rowid = id 关联：
        fts5 对 UNINDEXED 列没有索引，按 path_key 删 FTS 行是**逐条全表线性扫描**
        （实测 3 万行时 3.7ms/条）；rowid 删除是 0.001ms/条。
        分块查询避开 SQLite 的绑定变量数上限。"""
        out = {}
        keys = list(path_keys)
        for i in range(0, len(keys), 200):
            part = keys[i:i + 200]
            marks = ",".join("?" * len(part))
            for row in self._db.execute(
                    f"SELECT id, path_key FROM file_index WHERE path_key IN ({marks})",
                    part):
                out[row["path_key"]] = row["id"]
        return out

    # ---------- 索引读写（索引器唯一写路径） ----------

    def file_index_upsert_batch(self, rows) -> int:
        """批量 upsert；主表 + 名称 FTS + 内容 FTS 同事务（FTS 按 rowid 双写）。
        rows = FILE_ROW_COLS 顺序的元组列表（content 可空串；正文只进 FTS，
        主表落 has_content 标记——contentless 模式下连正文副本都不存）。"""
        if not rows:
            return 0
        dedup = {}
        for row in rows:
            dedup[row[0]] = row          # 批内同 path_key 去重（重复 rowid 插入会约束报错）
        rows = list(dedup.values())
        with self._lock, self._db:
            self._db.executemany(
                "INSERT INTO file_index (path_key, name, dir, ext, size, mtime,"
                " is_dir, root, py_init, py_full, has_content)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(path_key) DO UPDATE SET"
                " name=excluded.name, dir=excluded.dir, ext=excluded.ext,"
                " size=excluded.size, mtime=excluded.mtime, is_dir=excluded.is_dir,"
                " root=excluded.root, py_init=excluded.py_init,"
                " py_full=excluded.py_full, has_content=excluded.has_content",
                [(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9],
                  1 if (r[10] and self._fts_ok) else 0) for r in rows])
            if self._fts_ok:
                id_map = self._file_ids_map([row[0] for row in rows])
                old_ids = [(id_map[row[0]],) for row in rows if row[0] in id_map]
                self._db.executemany("DELETE FROM file_fts WHERE rowid = ?", old_ids)
                self._db.executemany("DELETE FROM file_content_fts WHERE rowid = ?",
                                     old_ids)
                self._db.executemany(
                    "INSERT INTO file_fts (rowid, name, py_init, py_full)"
                    " VALUES (?,?,?,?)",
                    [(id_map[row[0]], fts_seg_text(row[1]),
                      fts_seg_text(row[8]), fts_seg_text(row[9]))
                     for row in rows if row[0] in id_map])
                content_rows = [(id_map[row[0]], content_seg(row[10]))
                                for row in rows if row[0] in id_map and row[10]]
                if content_rows:
                    self._db.executemany(
                        "INSERT INTO file_content_fts (rowid, body)"
                        " VALUES (?,?)", content_rows)
        return len(rows)

    def file_index_delete_paths(self, path_keys) -> int:
        keys = [str(k) for k in path_keys if k]
        if not keys:
            return 0
        with self._lock:
            ids = list(self._file_ids_map(keys).values())   # 先取 id，删主行前
            self._db.executemany("DELETE FROM file_index WHERE path_key = ?",
                                 [(k,) for k in keys])
            if self._fts_ok and ids:
                id_rows = [(i,) for i in ids]
                self._db.executemany("DELETE FROM file_fts WHERE rowid = ?", id_rows)
                self._db.executemany("DELETE FROM file_content_fts WHERE rowid = ?",
                                     id_rows)
            self._commit()
        return len(keys)

    def file_index_stat_map(self, root: str, path_keys) -> dict:
        """按扫描批次读取增量比对字段。路径索引全局唯一，根仍参与比对。"""
        marks = ",".join("?" * len(path_keys))
        with self._lock:
            rows = self._db.execute(
                "SELECT path_key, size, mtime, is_dir, has_content,"
                f" (py_init != '') FROM file_index WHERE path_key IN ({marks}) AND root = ?",
                (*path_keys, root))
            return {row[0]: tuple(row)[1:] for row in rows}

    def file_index_clear(self):
        with self._lock:
            self._db.execute("DELETE FROM file_index")
            if self._fts_ok:
                self._db.execute("DELETE FROM file_fts")
                self._db.execute("DELETE FROM file_content_fts")
            self._commit()

    def file_index_vacuum(self):
        """压缩索引库文件：DELETE 大量行后文件不自动缩小，显式 VACUUM 回收磁盘。
        只在独立库连接上执行（VACUUM 不能在事务内跑，先收口未决事务），
        期间只占索引库自己的锁——文件搜索短暂不可用，主库与应用不受影响。"""
        with self._lock:
            self._db.commit()
            self._db.execute("VACUUM")

    def file_index_optimize(self, vacuum: bool = True, on_step=None) -> dict:
        """FTS5 段合并 + PRAGMA optimize + 可选 VACUUM 回收碎片空间。
        on_step(percent, label) 用于后台任务实时回报阶段进度。"""
        before = self.file_index_db_size()
        steps = []
        if self._fts_ok:
            steps.append((20, "第 1/4 步：合并名称倒排索引…", "INSERT INTO file_fts(file_fts) VALUES('optimize')"))
            steps.append((50, "第 2/4 步：合并正文倒排索引…", "INSERT INTO file_content_fts(file_content_fts) VALUES('optimize')"))
        steps.append((68, "第 3/4 步：更新查询统计信息…", "PRAGMA optimize"))
        with self._lock:
            for pct, label, sql in steps:
                if on_step:
                    on_step(pct, label)
                self._db.execute(sql)
            self._db.commit()
            if vacuum:
                if on_step:
                    on_step(82, "第 4/4 步：压缩文件并回收碎片（VACUUM）…")
                self._db.execute("VACUUM")
                self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        after = self.file_index_db_size()
        if on_step:
            on_step(100, "优化完成")
        return {"before": before, "after": after, "saved": max(0, before - after)}

    def file_index_db_size(self) -> int:
        """索引库文件字节数（回执/日志展示用；文件不存在返回 0）。"""
        try:
            return os.path.getsize(self.path)
        except OSError:
            return 0

    def file_index_count(self) -> int:
        with self._lock:
            row = self._db.execute("SELECT COUNT(*) AS n FROM file_index").fetchone()
        return int(row["n"]) if row else 0

    def file_index_content_available(self) -> bool:
        """内容检索（「内容:词」）当前是否可用：依赖 FTS5（正文只进 FTS）。
        不可用时调用方必须把原因报进 parsed.errors，不许静默吞掉查询词。"""
        return self._fts_ok

    def file_index_content_bytes(self) -> int:
        """已摄取正文的近似字节（预算记账用）：has_content 行按摄取截断上限
        求和。contentless FTS 读不回原文长度，这是唯一便宜的口径——上限必须
        与 file_manager.CONTENT_SNIPPET_CHARS（64KB）一致，否则账永远偏小。"""
        cap = 64 * 1024
        with self._lock:
            row = self._db.execute(
                "SELECT COALESCE(SUM(CASE WHEN size > ? THEN ? ELSE size END), 0)"
                " FROM file_index WHERE has_content = 1", (cap, cap)).fetchone()
        return int(row[0]) if row else 0

    def file_index_roots_stats(self) -> list:
        with self._lock:
            rows = self._db.execute(
                "SELECT root, COUNT(*) AS n, SUM(size) AS bytes FROM file_index"
                " GROUP BY root ORDER BY n DESC").fetchall()
        return [dict(r) for r in rows]

    # ---------- 扫描会话（seen 集合 → 删陈旧行） ----------

    @contextmanager
    def file_index_scan_session(self):
        """单个索引根的临时已见集合，扫描成功、中断或失败时都销毁。"""
        with self._lock:
            self._db.execute("CREATE TEMP TABLE file_scan_seen"
                             " (path_key TEXT PRIMARY KEY) WITHOUT ROWID")
        try:
            yield
        finally:
            with self._lock:
                self._db.execute("DROP TABLE temp.file_scan_seen")

    def file_index_scan_touch(self, path_keys):
        with self._lock, self._db:
            self._db.executemany("INSERT OR IGNORE INTO file_scan_seen (path_key)"
                                 " VALUES (?)", ((key,) for key in path_keys))

    def file_index_scan_finish(self, root: str) -> int:
        """删掉本根下这轮没见到的行，主表与两 FTS 行按 id 精确同删。

        老实现是三条「NOT IN (seen) 反连接」DELETE 全表扫——101 万行索引 +
        4.87GB 内容 FTS 实测 53 秒连续持锁，且哪怕一个文件都没删也要扫完全表
        （2026-10-16 真库实测，正是「截图这些有时候很慢」的元凶）。改为分块
        推进：每块取本根一段主表行、与 seen 集合比对后精确删除；每块独立
        事务、块间释放锁，其它请求随时插空，没有几十秒级的整体停顿。
        """
        removed = 0
        last_id = 0
        while True:
            rows, stale = [], []
            with self._lock, self._db:
                rows = self._db.execute(
                    "SELECT id, path_key FROM file_index"
                    " WHERE root = ? AND id > ? ORDER BY id LIMIT ?",
                    (root, last_id, self.FINISH_CHUNK)).fetchall()
                if rows:
                    last_id = rows[-1]["id"]
                    keys = [r["path_key"] for r in rows]
                    marks = ",".join("?" * len(keys))
                    seen = {r["path_key"] for r in self._db.execute(
                        f"SELECT path_key FROM file_scan_seen"
                        f" WHERE path_key IN ({marks})", keys)}
                    stale = [(r["id"],) for r in rows if r["path_key"] not in seen]
                    if stale:
                        self._db.executemany("DELETE FROM file_index WHERE id = ?", stale)
                        if self._fts_ok:
                            self._db.executemany(
                                "DELETE FROM file_fts WHERE rowid = ?", stale)
                            self._db.executemany(
                                "DELETE FROM file_content_fts WHERE rowid = ?", stale)
            if not rows:
                return removed
            removed += len(stale)

    # ---------- 查询 ----------

    def file_index_name_cond(self, tokens) -> tuple:
        """名称 / 拼音匹配条件 → (sql, args)。FTS 可用且词形干净走 MATCH
        （短语对逐字切分索引 = 子串匹配，且覆盖 py_init / py_full 两列）；
        否则回落主表 LIKE（同样带上拼音列）。列名带 fi. 前缀：查询会 LEFT JOIN
        usage_mirror（列名会撞）。FTS 子查询按 rowid 关联（FTS 表没有 path_key 列）。"""
        tokens = [str(t) for t in (tokens or []) if str(t).strip()]
        if not tokens:
            return "", []
        if self._fts_ok:
            match = fts_match(" ".join(tokens))
            if match:
                return ("fi.id IN (SELECT rowid FROM file_fts"
                        " WHERE file_fts MATCH ?)", [match])
        sql, args = [], []
        for token in tokens:
            like = f"%{_like_token(token)}%"
            # 转义与 ESCAPE 必须成对：只转义不写 ESCAPE 时 `\%` 变成「字面反斜杠
            # + 通配符」，搜 "100%" 反而命不中 "100%.txt"（2026-10 踩过）。
            sql.append("(fi.name LIKE ? ESCAPE '\\'"
                       " OR fi.py_init LIKE ? ESCAPE '\\'"
                       " OR fi.py_full LIKE ? ESCAPE '\\')")
            args += [like, like, like]
        return "(" + " AND ".join(sql) + ")", args

    def file_index_content_cond(self, tokens) -> tuple:
        """正文匹配条件（语法「内容:词」）→ (sql, args)。

        v3 起主表不存正文原文，内容检索**只存在于 FTS5**：不可用时返回
        (None, None)，调用方（file_index.search）要把「内容检索不可用」报进
        parsed.errors——绝不能把条件丢掉返回全量结果（静默错比报错糟得多）。
        查询口径与 util.content_seg 的正文分词同改：CJK 片段 = 逐字短语
        （子串语义），字母数字整词 = 前缀（≥2 字）/精确（单字母）——
        **ASCII 中段子串不再命中**（`内容:mport` 不中 import），与
        Lucene / Windows Search 的内容检索同为词/前缀语义；这是把热字母
        从短语位置锚上摘下来的关键（逐字短语在 932MB 真库上 1.2s/查）。"""
        tokens = [str(t) for t in (tokens or []) if str(t).strip()]
        if not tokens:
            return "", []
        if not self._fts_ok:
            return None, None
        parts = []
        for t in tokens:
            for kind, run in _content_runs(t):
                if kind == "cjk":
                    parts.append('"' + " ".join(run) + '"')
                else:
                    parts.append('"' + run + '"*' if len(run) >= 2
                                 else '"' + run + '"')
        if not parts:
            return None, None
        return ("fi.id IN (SELECT rowid FROM file_content_fts"
                " WHERE file_content_fts MATCH ?)", [" ".join(parts)])

    def file_index_query(self, where_sql: str, args, limit: int = 200,
                         order_sql: str = "", order_args=(), usage_rows=()) -> list:
        """带使用记录的查询：LEFT JOIN usage_mirror（主库 file_usage 的镜像）
        供排序加权与「最近打开」。

        order_sql 由领域层给（相关度排序需要它同时算 rank 参数）；不给就用
        默认口径：目录在前 → 打开过的最多 → 最近修改 → 名称。
        """
        with self._lock:
            sig = tuple((r["path_key"], r["hits"]) for r in (usage_rows or ()))
            if self._usage_sig is None or sig != self._usage_sig:
                self._db.execute("CREATE TEMP TABLE IF NOT EXISTS usage_mirror"
                                 " (path_key TEXT PRIMARY KEY, hits INTEGER)")
                self._db.execute("DELETE FROM usage_mirror")
                if sig:
                    self._db.executemany(
                        "INSERT OR REPLACE INTO usage_mirror (path_key, hits) VALUES (?,?)",
                        sig)
                self._db.commit()
                self._usage_sig = sig
            sql = (f"SELECT {_path_expr('fi')} AS path, fi.name, fi.dir, fi.ext,"
                   " fi.size, fi.mtime, fi.is_dir, fi.py_init, fi.py_full"
                   " FROM file_index fi"
                   " LEFT JOIN usage_mirror u ON u.path_key = fi.path_key")
            if where_sql:
                sql += f" WHERE {where_sql}"
            sql += " ORDER BY " + (order_sql or (
                "fi.is_dir DESC, COALESCE(u.hits, 0) DESC, fi.mtime DESC,"
                " fi.name COLLATE NOCASE ASC"))
            sql += " LIMIT ?"
            rows = self._db.execute(sql, [*(args or []), *(order_args or []),
                                          int(limit)]).fetchall()
        return [dict(r) for r in rows]

    def file_index_count_where(self, where_sql: str, args, cap: int = 0) -> int:
        """同条件总数（可选 cap 截断计数，大词搜索避免扫满几十万匹配行）。"""
        if cap and cap > 0:
            inner = "SELECT 1 FROM file_index fi"
            if where_sql:
                inner += f" WHERE {where_sql}"
            sql = f"SELECT COUNT(*) AS n FROM ({inner} LIMIT ?)"
            params = [*(args or []), int(cap)]
        else:
            sql = "SELECT COUNT(*) AS n FROM file_index fi"
            if where_sql:
                sql += f" WHERE {where_sql}"
            params = args or []
        with self._lock:
            row = self._db.execute(sql, params).fetchone()
        return int(row["n"]) if row else 0

    def file_index_top_files(self, limit: int = 100) -> list:
        """大文件榜（索引是唯一数据源；未建索引时前端会先引导建立）。"""
        with self._lock:
            rows = self._db.execute(
                f"SELECT {_path_expr()} AS path, name, dir, ext, size, mtime"
                " FROM file_index"
                " WHERE is_dir = 0 AND size > 0 ORDER BY size DESC LIMIT ?",
                (int(limit),)).fetchall()
        return [dict(r) for r in rows]

    def file_index_subtree_rows(self, directory: str) -> list:
        """某目录下的全部索引行 (path, size, is_dir)；path_key 范围查询走唯一索引。"""
        base = os.path.normcase(os.path.abspath(directory).rstrip("\\/"))
        lo = base + os.sep
        with self._lock:
            rows = self._db.execute(
                f"SELECT {_path_expr()} AS path, size, is_dir FROM file_index"
                " WHERE path_key >= ? AND path_key < ?",
                (lo, lo + "\uffff")).fetchall()
        return [tuple(r) for r in rows]
