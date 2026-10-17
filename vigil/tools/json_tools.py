"""超大 JSON / JSONL 的流式格式化、压缩与校验。

浏览器侧只处理到 ~100MB；再大的文件交给这里逐块读、逐字符写，
内存占用与文件大小无关（不把整棵树读进来）。结构校验与美化共用同一个
状态机：先确认语法，再决定是否写盘；中途出错会删掉临时文件，不留半截稿。

输出采取「同目录临时文件 + os.replace」原子替换；自动生成的文件名永远
不覆盖已有文件（追加 (1)），用户显式另存为时才允许 overwrite。
"""
from __future__ import annotations

import codecs
import json
import os
import re
import tempfile
import time

NUMBER_RE = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?\Z")
CHUNK_BYTES = 1024 * 1024
OUT_FLUSH_CHARS = 1024 * 1024
MAX_LIST = 100


class JsonStreamError(ValueError):
    """带行列号的语法错误；API 层转成用户可读提示。"""

    def __init__(self, message: str, line: int = 1, column: int = 1):
        super().__init__(message)
        self.message = message
        self.line = line
        self.column = column


def _empty_stats() -> dict:
    return {
        "values": 0, "objects": 0, "arrays": 0, "strings": 0,
        "numbers": 0, "booleans": 0, "nulls": 0, "keys": 0,
        "max_depth": 0, "max_array": 0, "max_object": 0,
    }


def _merge_stats(target: dict, part: dict):
    for key, value in part.items():
        if key in ("max_depth", "max_array", "max_object"):
            target[key] = max(target.get(key, 0), value)
        else:
            target[key] = target.get(key, 0) + value


def _stats_of_value(value) -> dict:
    stats = _empty_stats()
    stack = [(value, 0)]
    while stack:
        cur, depth = stack.pop()
        stats["values"] += 1
        stats["max_depth"] = max(stats["max_depth"], depth)
        if cur is None:
            stats["nulls"] += 1
        elif isinstance(cur, list):
            stats["arrays"] += 1
            stats["max_array"] = max(stats["max_array"], len(cur))
            stack.extend((item, depth + 1) for item in cur)
        elif isinstance(cur, dict):
            stats["objects"] += 1
            stats["keys"] += len(cur)
            stats["max_object"] = max(stats["max_object"], len(cur))
            stack.extend((item, depth + 1) for item in cur.values())
        elif isinstance(cur, str):
            stats["strings"] += 1
        elif isinstance(cur, bool):
            stats["booleans"] += 1
        elif isinstance(cur, (int, float)):
            stats["numbers"] += 1
    return stats


class _Out:
    """分块输出，避免每写一个字符都走一次磁盘。"""

    def __init__(self, fp):
        self.fp = fp
        self.parts: list[str] = []
        self.size = 0

    def write(self, text: str):
        if not text:
            return
        self.parts.append(text)
        self.size += len(text)
        if self.size >= OUT_FLUSH_CHARS:
            self.flush()

    def flush(self):
        if self.parts:
            self.fp.write("".join(self.parts))
            self.parts.clear()
            self.size = 0


class _Frame:
    __slots__ = ("kind", "count", "keys", "key_overflow")

    def __init__(self, kind: str, detect_duplicates: bool):
        self.kind = kind
        self.count = 0
        self.keys = set() if detect_duplicates else None
        self.key_overflow = False


class JsonStreamFormatter:
    """逐字符状态机：校验 + 输出。writer 为 None 时只校验。"""

    def __init__(self, writer: _Out | None, indent: int = 2,
                 minify: bool = False, detect_duplicates: bool = True):
        self.out = writer
        self.indent = max(0, int(indent))
        self.minify = bool(minify)
        self.detect_duplicates = bool(detect_duplicates)
        self.stack: list[_Frame] = []
        self.need = "value"          # value / key / key_or_end / value_or_end / colon / after_value
        self.root_done = False
        self.line = 1
        self.column = 1
        self.in_string = False
        self.string_is_key = False
        self.escape = False
        self.unicode_left = 0
        self.key_raw: list[str] | None = None
        self.key_overflow = False
        self.token_kind = ""
        self.token_chars: list[str] = []
        self.token_line = 1
        self.token_col = 1
        self.stats = _empty_stats()
        self.duplicates: list[dict] = []
        self.big_ints: list[dict] = []

    # ---------- 基础 ----------
    def _advance(self, ch: str):
        if ch == "\n":
            self.line += 1
            self.column = 1
        else:
            self.column += 1

    def _error(self, message: str, line: int | None = None, col: int | None = None):
        raise JsonStreamError(message, line or self.line, col or self.column)

    def _write(self, text: str):
        if self.out is not None:
            self.out.write(text)

    def _indent(self, depth: int) -> str:
        return " " * (self.indent * depth)

    def _before_token(self):
        if self.minify or self.out is None:
            return
        if self.stack and self.stack[-1].count == 0:
            self._write("\n" + self._indent(len(self.stack)))

    def _bump_value(self):
        self.stats["values"] += 1
        self.stats["max_depth"] = max(self.stats["max_depth"], len(self.stack))

    # ---------- 字符串 ----------
    def _begin_string(self):
        if self.need not in ("value", "value_or_end", "key", "key_or_end"):
            self._error("这里不能出现字符串")
        self.string_is_key = self.need in ("key", "key_or_end")
        self._before_token()
        if self.string_is_key:
            if not self.stack or self.stack[-1].kind != "object":
                self._error("对象键出现在错误的位置")
            self.stack[-1].count += 1
            self.key_raw = []
            self.key_overflow = False
        else:
            self._bump_value()
            self.stats["strings"] += 1
            if self.stack and self.stack[-1].kind == "array":
                self.stack[-1].count += 1
        self.in_string = True
        self.escape = False
        self.unicode_left = 0
        self._write('"')

    def _string_char(self, ch: str):
        if self.unicode_left:
            if ch not in "0123456789abcdefABCDEF":
                self._error("\\u 后面必须是 4 位十六进制")
            self.unicode_left -= 1
            self._append_key_char(ch)
            self._write(ch)
            return
        if self.escape:
            if ch == "u":
                self.unicode_left = 4
            elif ch not in '"\\/bfnrt':
                self._error(f"无效的转义「\\{ch}」")
            self.escape = False
            self._append_key_char("\\" + ch)
            self._write(ch)
            return
        if ch == "\\":
            self.escape = True
            self._append_key_char(ch)
            self._write(ch)
            return
        if ch == '"':
            self.in_string = False
            self._write('"')
            if self.string_is_key:
                self._finish_key()
            else:
                self.need = "after_value"
                if not self.stack:
                    self.root_done = True
            return
        if ord(ch) < 0x20:
            self._error("字符串里不能直接出现换行或控制字符")
        self._append_key_char(ch)
        self._write(ch)

    def _append_key_char(self, ch: str):
        if self.string_is_key and self.key_raw is not None and not self.key_overflow:
            if len(self.key_raw) < 8192:
                self.key_raw.append(ch)
            else:
                self.key_overflow = True
                self.key_raw = None

    def _finish_key(self):
        frame = self.stack[-1] if self.stack else None
        if frame is None:
            self._error("对象键缺少容器")
        if frame.keys is not None and not self.key_overflow and self.key_raw is not None:
            raw = "".join(self.key_raw)
            try:
                key = json.loads(f'"{raw}"')
            except json.JSONDecodeError:
                self._error("对象键的转义不合法")
            if key in frame.keys:
                if len(self.duplicates) < MAX_LIST:
                    self.duplicates.append({"key": key, "line": self.line})
            else:
                frame.keys.add(key)
        self.stats["keys"] += 1
        self.need = "colon"

    # ---------- 数字/字面量 ----------
    def _begin_token(self, kind: str, ch: str):
        if self.need not in ("value", "value_or_end"):
            self._error("这里不能出现值")
        self._before_token()
        if self.stack and self.stack[-1].kind == "array":
            self.stack[-1].count += 1
        self._bump_value()
        self.token_kind = kind
        self.token_chars = [ch]
        self.token_line = self.line
        self.token_col = self.column

    def _token_char(self, ch: str) -> bool:
        if self.token_kind == "number":
            return ch in "0123456789+-.eE"
        return ch.isalpha()

    def _finish_token(self):
        raw = "".join(self.token_chars)
        if self.token_kind == "number":
            if not NUMBER_RE.match(raw):
                self._error("数字格式不正确", self.token_line, self.token_col)
            self.stats["numbers"] += 1
            digits = raw.lstrip("-")
            if digits.isdigit() and len(digits) > 15 and len(self.big_ints) < MAX_LIST:
                self.big_ints.append({"raw": raw, "line": self.token_line})
        else:
            if raw not in ("true", "false", "null"):
                self._error(f"无法识别的字面量「{raw[:20]}」", self.token_line, self.token_col)
            self.stats["booleans" if raw != "null" else "nulls"] += 1
        self._write(raw)
        self.token_kind = ""
        self.token_chars = []
        self.need = "after_value"
        if not self.stack:
            self.root_done = True

    # ---------- 结构 ----------
    def _open(self, kind: str):
        if self.need not in ("value", "value_or_end"):
            self._error("这里不能出现对象或数组")
        self._before_token()
        if self.stack and self.stack[-1].kind == "array":
            self.stack[-1].count += 1
        self.stats["objects" if kind == "object" else "arrays"] += 1
        self.stats["max_depth"] = max(self.stats["max_depth"], len(self.stack))
        self._write("{" if kind == "object" else "[")
        self.stack.append(_Frame(kind, self.detect_duplicates))
        self.need = "key_or_end" if kind == "object" else "value_or_end"

    def _close(self, close: str):
        if not self.stack:
            self._error("多余的右括号")
        frame = self.stack[-1]
        want = "}" if frame.kind == "object" else "]"
        if close != want:
            self._error(f"括号不匹配：这里应该是 {want}")
        if self.need == "key_or_end" and frame.kind == "object":
            pass
        elif self.need == "value_or_end" and frame.kind == "array":
            pass
        elif self.need == "after_value":
            pass
        elif frame.kind == "array" and self.need == "value":
            self._error("数组末尾多了逗号（宽松模式可接受尾逗号）")
        elif frame.kind == "object" and self.need == "key":
            self._error("对象末尾多了逗号（宽松模式可接受尾逗号）")
        else:
            self._error("这里还不能结束这个容器")
        if frame.count > self.stats["max_object" if frame.kind == "object" else "max_array"]:
            self.stats["max_object" if frame.kind == "object" else "max_array"] = frame.count
        self.stack.pop()
        if not self.minify and self.out is not None and frame.count > 0:
            self._write("\n" + self._indent(len(self.stack)))
        self._write(close)
        self.need = "after_value"
        if not self.stack:
            self.root_done = True

    def _comma(self):
        if self.need != "after_value" or not self.stack:
            self._error("逗号出现在错误的位置")
        self._write(",")
        frame = self.stack[-1]
        if not self.minify and self.out is not None:
            self._write("\n" + self._indent(len(self.stack)))
        self.need = "key" if frame.kind == "object" else "value"

    def _colon(self):
        if self.need != "colon":
            self._error("冒号出现在错误的位置")
        self._write(":" if self.minify else ": ")
        self.need = "value"

    def _structural(self, ch: str):
        if self.need == "after_value" and not self.stack:
            if ch in " \t\r\n":
                return
            self._error("JSON 结束后还有多余内容")
        if ch == "{":
            self._open("object")
        elif ch == "[":
            self._open("array")
        elif ch == "}":
            self._close("}")
        elif ch == "]":
            self._close("]")
        elif ch == ",":
            self._comma()
        elif ch == ":":
            self._colon()
        else:
            self._error(f"无法识别的字符「{ch}」")

    # ---------- 入口 ----------
    def feed(self, chunk: str):
        i = 0
        n = len(chunk)
        while i < n:
            ch = chunk[i]
            if self.in_string:
                self._string_char(ch)
                self._advance(ch)
                i += 1
                continue
            if self.token_kind:
                if self._token_char(ch):
                    self.token_chars.append(ch)
                    self._advance(ch)
                    i += 1
                    continue
                self._finish_token()
                continue
            if ch in " \t\r\n":
                self._advance(ch)
                i += 1
                continue
            if ch == '"':
                self._begin_string()
                self._advance(ch)
                i += 1
                continue
            if ch == "-" or ch.isdigit():
                self._begin_token("number", ch)
                self._advance(ch)
                i += 1
                continue
            if ch in "tfn":
                self._begin_token("literal", ch)
                self._advance(ch)
                i += 1
                continue
            self._structural(ch)
            self._advance(ch)
            i += 1

    def finish(self) -> dict:
        if self.in_string:
            self._error("字符串没有闭合")
        if self.token_kind:
            self._finish_token()
        if not self.root_done or self.stack:
            self._error("JSON 不完整：缺少结束括号或值")
        if self.out is not None:
            self.out.flush()
        return {
            "stats": self.stats,
            "duplicates": self.duplicates,
            "big_ints": self.big_ints,
        }


def _reject_constant(name: str):
    raise ValueError(f"JSON 不允许 {name}")


def _detect_encoding(path: str) -> str:
    with open(path, "rb") as fp:
        head = fp.read(4)
    if head.startswith(codecs.BOM_UTF32_LE) or head.startswith(codecs.BOM_UTF32_BE):
        raise JsonStreamError("暂不支持 UTF-32 文件，请先另存为 UTF-8")
    if head.startswith(codecs.BOM_UTF16_LE) or head.startswith(codecs.BOM_UTF16_BE):
        raise JsonStreamError("暂不支持 UTF-16 文件，请先另存为 UTF-8")
    return "utf-8-sig"


def _unique_output(path: str) -> str:
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    for n in range(1, 1000):
        candidate = f"{stem} ({n}){ext}"
        if not os.path.exists(candidate):
            return candidate
    raise OSError("同名文件太多，无法生成输出路径")


def _default_output(path: str, action: str, jsonl: bool) -> str:
    folder = os.path.dirname(path) or "."
    stem, _ = os.path.splitext(os.path.basename(path))
    ext = ".jsonl" if jsonl else ".json"
    tag = "formatted" if action == "format" else "min"
    return os.path.join(folder, f"{stem}.{tag}{ext}")


def _check_output(input_path: str, output_path: str, explicit: bool, overwrite: bool) -> str:
    inp = os.path.normcase(os.path.abspath(input_path))
    out = os.path.normcase(os.path.abspath(output_path))
    if inp == out:
        raise JsonStreamError("输出文件不能和输入文件相同")
    if os.path.exists(out):
        if explicit and overwrite:
            return output_path
        raise JsonStreamError("目标文件已存在，请换一个文件名或允许覆盖")
    return output_path


def _process_jsonl(path: str, action: str, out_path: str | None) -> dict:
    stats = _empty_stats()
    lines = 0
    out_fp = None
    tmp_path = ""
    try:
        if out_path:
            folder = os.path.dirname(out_path) or "."
            fd, tmp_path = tempfile.mkstemp(prefix=".vigil-json-", suffix=".tmp", dir=folder)
            out_fp = os.fdopen(fd, "w", encoding="utf-8", newline="\n")
        with open(path, "r", encoding=_detect_encoding(path), newline="") as fp:
            for line_no, line in enumerate(fp, 1):
                if not line.strip():
                    continue
                lines += 1
                try:
                    value = json.loads(line, parse_constant=_reject_constant)
                except json.JSONDecodeError as e:
                    raise JsonStreamError(
                        f"第 {line_no} 行：{e.msg}", line_no, e.colno) from e
                except ValueError as e:
                    raise JsonStreamError(
                        f"第 {line_no} 行：{e}", line_no, 1) from e
                _merge_stats(stats, _stats_of_value(value))
                if out_fp is not None:
                    out_fp.write(json.dumps(value, ensure_ascii=False, separators=(",", ":")))
                    out_fp.write("\n")
        if out_fp is not None:
            out_fp.close()
            out_fp = None
            os.replace(tmp_path, out_path)
            tmp_path = ""
        return {
            "lines": lines,
            "stats": stats,
            "duplicates": [],
            "duplicates_checked": False,
            "big_ints": [],
        }
    finally:
        if out_fp is not None:
            out_fp.close()
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _process_json(path: str, action: str, indent: int, out_path: str | None,
                  overwrite: bool) -> dict:
    encoding = _detect_encoding(path)
    size = os.path.getsize(path)
    detect_duplicates = size <= 20 * 1024 * 1024
    out_fp = None
    tmp_path = ""
    buf = None
    try:
        if out_path:
            folder = os.path.dirname(out_path) or "."
            fd, tmp_path = tempfile.mkstemp(prefix=".vigil-json-", suffix=".tmp", dir=folder)
            out_fp = os.fdopen(fd, "w", encoding="utf-8", newline="\n")
            buf = _Out(out_fp)
        writer = buf if action != "validate" else None
        parser = JsonStreamFormatter(
            writer, indent=indent, minify=(action == "minify"),
            detect_duplicates=detect_duplicates,
        )
        decoder = codecs.getincrementaldecoder(encoding)(errors="strict")
        with open(path, "rb") as fp:
            while True:
                chunk = fp.read(CHUNK_BYTES)
                if not chunk:
                    break
                try:
                    text = decoder.decode(chunk)
                except UnicodeDecodeError as e:
                    raise JsonStreamError("文件不是 UTF-8 文本，请先转换编码") from e
                if text:
                    parser.feed(text)
        try:
            tail = decoder.decode(b"", final=True)
        except UnicodeDecodeError as e:
            raise JsonStreamError("文件不是完整的 UTF-8 文本，结尾可能有截断") from e
        if tail:
            parser.feed(tail)
        result = parser.finish()
        if out_fp is not None:
            if buf is not None:
                buf.flush()
            out_fp.close()
            out_fp = None
            os.replace(tmp_path, out_path)
            tmp_path = ""
        result["size"] = size
        result["duplicates_checked"] = detect_duplicates
        return result
    finally:
        if buf is not None:
            try:
                buf.flush()
            except OSError:
                pass
        if out_fp is not None:
            out_fp.close()
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def process_file(path: str, action: str = "format", indent: int = 2,
                 output_path: str = "", jsonl: bool = False,
                 overwrite: bool = False) -> dict:
    """处理单个本地文件；返回处理结果（不抛 OSError 以外的业务细节）。

    action: format / minify / validate
    """
    full = os.path.abspath(os.path.expanduser(str(path or "").strip().strip('"')))
    if not os.path.isfile(full):
        raise FileNotFoundError(f"文件不存在：{full}")
    action = str(action or "format").strip().lower()
    if action not in ("format", "minify", "validate"):
        raise JsonStreamError("不支持的处理方式", 1, 1)
    jsonl = bool(jsonl) or os.path.splitext(full)[1].lower() in (".jsonl", ".ndjson")
    explicit = bool(str(output_path or "").strip())
    out_path = ""
    if action != "validate":
        if explicit:
            out_path = _check_output(
                full, str(output_path).strip().strip('"'), True, overwrite)
        else:
            out_path = _unique_output(_default_output(full, action, jsonl))
            _check_output(full, out_path, False, False)
    started = time.time()
    if jsonl:
        result = _process_jsonl(full, action, out_path or None)
    else:
        result = _process_json(full, action, max(0, min(8, int(indent or 2))),
                               out_path or None, overwrite)
    result.update({
        "action": action,
        "input": full,
        "input_size": os.path.getsize(full),
        "output": out_path or None,
        "output_size": os.path.getsize(out_path) if out_path else None,
        "jsonl": jsonl,
        "elapsed_ms": round((time.time() - started) * 1000),
    })
    return result
