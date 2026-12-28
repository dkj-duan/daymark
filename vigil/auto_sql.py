"""只读 SQL 查询：自动化任务的 AI 编排用它查本应用自己的库。

## 职责
把「读数据」这件事收成一个受控入口：AI 只能看到库里的业务数据，看不到凭据，
也不可能改坏用户的数据。工具面就三个——list_tables / describe_table / query。

## 依赖方向
只依赖标准库。上层（auto_engine）传库路径进来，本模块不反向引用 api/ 或 storage/。

## 为什么另开连接，而不是复用 Storage
Storage 是读写单连接。AI 生成的 SQL 一旦带上写语句（幻觉、或用户诱导），
走那条连接就会直接落库——用户库没有事务边界可回滚。这里另开只读连接，
**在 SQLite 层物理写不进去**，比任何语法校验都可靠。

## 安全边界（五道，缺一不可）
1. `mode=ro` URI 打开——SQLite 直接拒绝写；
2. 再叠 `PRAGMA query_only`——双保险，且能拦住只读连接上意外的临时表写；
3. 只放行单条 SELECT/WITH，写关键字与多语句一律拒绝（防拼接）；
4. **屏蔽敏感表**：settings / ssh_hosts / share_links 里存着 API Key、
   SSH 密码、分享 token（DPAPI 密文，但同用户进程可解，见 secrets.py）；
   auto_tasks / auto_runs 是自动化自己的表——
   deliver.headers 通常放鉴权 token（api/auto.py 的安全约定），graph 里
   http_fetch headers / shell_run 命令可内嵌凭据，node_outputs 存着各节点
   原始产出（含上面这些的解析结果）；sqlite_master 的 sql 列会吐出全部表
   DDL（凭据表的列名本身就是线索）。AI 查得到就会把它们塞进 prompt，等于
   把密钥发给了外部模型厂商。这是本模块最重要的一条——**整表拒**，
   不靠列名掩码（`SELECT deliver AS d` 这类取别名能绕过掩码，表名绕不开）。
5. 敏感列名在结果里再抹一遍（表屏蔽挡不住 JOIN 出来的别名）。
另外行数、字符数、执行时长三处限流，防一次查询把上下文或进程拖垮。
"""
import logging
import re
import sqlite3
import time
from pathlib import Path

log = logging.getLogger("vigil.auto_sql")

MAX_ROWS = 200          # 单次查询最多返回行数
MAX_CHARS = 20_000      # 单次查询结果字符上限（防撑爆 prompt 上下文）
TIMEOUT_S = 5.0         # 单条查询最长执行时间
_PROGRESS_EVERY = 10_000  # 每 N 条 VM 指令回调一次，用于超时判定

# 含凭据/敏感数据的表：AI 一律不可见（见模块 docstring 第 4 条）。
# 整表拒而不是按列拒：列名掩码会被 `SELECT deliver AS d` 这类取别名绕过，
# 表名出现在语句里则绕不开，并辅以 SQLite C 层 set_authorizer 强拦截。
DENY_TABLES = (
    "settings", "ssh_hosts", "share_links",
    # 自动化自己的表：deliver.headers 通常放鉴权 token，graph / node_outputs 可含凭据
    "auto_tasks", "auto_runs",
    # 密码库 / 局域网配对密钥 / 监控凭据与回调 / 抓包完整请求体与规则
    "password_vault", "password_entries",
    "lan_peers",
    "monitors",
    "proxy_sessions", "proxy_rules",
    # 系统目录表（含 SQLite 3.33+ 别名）：sql 列吐出全部表 DDL
    "sqlite_master", "sqlite_schema", "sqlite_temp_master", "sqlite_temp_schema",
)
_DENY_TABLES_SET = frozenset(DENY_TABLES)
# 结果列名命中即抹值（表屏蔽挡不住 `SELECT *` 或别名 JOIN 出来的敏感列）
_DENY_COL = re.compile(
    r"(api_key|apikey|password|passwd|token|secret|passphrase|private)", re.I)

_WRITE_WORDS = re.compile(
    r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|"
    r"pragma|vacuum|reindex|truncate|begin|commit|rollback|savepoint|"
    r"grant|revoke)\b", re.I)
_COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)
_STRING = re.compile(r"'(?:[^']|'')*'")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class SqlRejected(ValueError):
    """查询被安全策略拒绝。消息面向 AI 可读——它据此换一条合规的查询重试。"""


def _clean(sql: str) -> str:
    """去掉注释与字符串字面量，剩下的文本才用来做关键字判定。"""
    text = _COMMENT.sub(" ", sql or "")
    return _STRING.sub("''", text)


def validate_readonly(sql: str) -> str:
    """校验并规范化一条只读查询；不合法直接抛 SqlRejected。"""
    raw = (sql or "").strip()
    if not raw:
        raise SqlRejected("SQL 为空")
    body = _clean(raw)
    if ";" in body.rstrip(";"):
        raise SqlRejected("只允许单条语句，请不要用分号拼接多条 SQL")
    text = raw.rstrip(";").strip()
    head = body.strip().lstrip("(").lower()
    if not (head.startswith("select") or head.startswith("with")):
        raise SqlRejected("只读模式只允许 SELECT 查询")
    hit = _WRITE_WORDS.search(body)
    if hit:
        raise SqlRejected(f"只读模式禁止 {hit.group(0).upper()} 这类写操作")
    for table in DENY_TABLES:
        if re.search(rf"\b{table}\b", body, re.I):
            raise SqlRejected(
                f"表 {table} 含凭据或敏感数据，不可查询。"
                "可查业务数据表（日报/待办/笔记等）")
    if re.search(r"\bsqlite_[a-z0-9_]+\b", body, re.I):
        raise SqlRejected("SQLite 系统表不可查询。可查业务数据表（日报/待办/笔记等）")
    return text


def _mask_columns(row: sqlite3.Row) -> dict:
    out = {}
    for key in row.keys():
        value = row[key]
        out[key] = "***" if _DENY_COL.search(str(key)) else value
    return out


def connect_readonly(db_path: str) -> sqlite3.Connection:
    """开一条物理只读连接。WAL 库在某些情况下 ro 打不开，回落 query_only。"""
    uri = f"file:{Path(db_path).as_posix()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    except sqlite3.Error as exc:
        # WAL 未 checkpoint 时只读连接可能被拒；退回普通连接 + query_only。
        # 此时写保护只剩 PRAGMA 一层，但仍拦得住 AI 的写语句（见 validate）。
        log.warning("只读连接打开失败，回落 query_only 模式：%s", exc)
        conn = sqlite3.connect(db_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def _install_authorizer(conn: sqlite3.Connection) -> None:
    """在 SQLite C 层注册强只读 + 敏感表拦截器，免疫引号/视图/别名/系统表绕过。"""
    allowed_actions = {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
    }
    if hasattr(sqlite3, "SQLITE_RECURSIVE"):
        allowed_actions.add(sqlite3.SQLITE_RECURSIVE)

    def _auth(action, arg1, arg2, dbname, source):
        if action not in allowed_actions:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ:
            tbl = str(arg1 or "").lower()
            if tbl in _DENY_TABLES_SET or tbl.startswith("sqlite_"):
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    conn.set_authorizer(_auth)


def _run(db_path: str, sql: str, args=(), max_rows: int = MAX_ROWS,
         *, enforce_authorizer: bool = True) -> dict:
    """内部执行器：调用方已确保 sql 合法（要么过了 validate，要么是本模块写死的）。"""
    conn = connect_readonly(db_path)
    try:
        if enforce_authorizer:
            _install_authorizer(conn)
        deadline = time.monotonic() + TIMEOUT_S
        conn.set_progress_handler(
            lambda: 1 if time.monotonic() > deadline else 0, _PROGRESS_EVERY)
        cur = conn.execute(sql, args)
        columns = [d[0] for d in (cur.description or [])]
        fetched = cur.fetchmany(max_rows + 1)
        truncated = len(fetched) > max_rows
        rows, chars, cut = [], 0, False
        for item in fetched[:max_rows]:
            record = _mask_columns(item)
            size = len(str(record))
            if chars + size > MAX_CHARS:
                cut = True
                break
            rows.append(record)
            chars += size
        return {"columns": columns, "rows": rows, "row_count": len(rows),
                "truncated": truncated or cut}
    except (sqlite3.OperationalError, sqlite3.DatabaseError) as exc:
        msg = str(exc)
        if "interrupt" in msg.lower():
            raise SqlRejected(f"查询超过 {TIMEOUT_S:g} 秒被中断，请缩小范围"
                              "（加 WHERE 条件或 LIMIT）") from exc
        if "not authorized" in msg.lower():
            raise SqlRejected("查询触及受保护的表或操作，已被安全策略拒绝") from exc
        raise SqlRejected(f"SQL 执行失败：{exc}") from exc
    finally:
        conn.close()


def query(db_path: str, sql: str, max_rows: int = MAX_ROWS) -> dict:
    """执行一条只读查询。返回 {columns, rows, row_count, truncated}。"""
    text = validate_readonly(sql)
    limit = max(1, min(int(max_rows or MAX_ROWS), 1000))
    return _run(db_path, text, max_rows=limit, enforce_authorizer=True)


def list_tables(db_path: str) -> list:
    """列出可查的业务表（敏感表已剔除，AI 看不到它们的存在）。"""
    result = _run(db_path,
                  "SELECT name FROM sqlite_master WHERE type = 'table'"
                  " AND name NOT LIKE 'sqlite_%' ORDER BY name",
                  max_rows=500,
                  enforce_authorizer=False)
    return [r["name"] for r in result["rows"]
            if r["name"] not in _DENY_TABLES_SET]


def describe_table(db_path: str, table: str) -> dict:
    """列出某张表的列名与类型；表名走白名单校验（防标识符注入）。"""
    name = str(table or "").strip()
    if not _IDENT.match(name):
        raise SqlRejected(f"表名不合法：{name!r}")
    if name.lower() in _DENY_TABLES_SET or name.lower().startswith("sqlite_"):
        raise SqlRejected(f"表 {name} 含凭据或敏感数据，不可查询")
    conn = connect_readonly(db_path)
    try:
        rows = conn.execute(f"PRAGMA table_info({name})").fetchall()
    finally:
        conn.close()
    if not rows:
        raise SqlRejected(f"表不存在：{name}")
    return {"table": name,
            "columns": [{"name": r["name"], "type": r["type"] or "TEXT"}
                        for r in rows]}
