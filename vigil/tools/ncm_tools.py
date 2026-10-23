"""网易云 NCM 容器解密：把 .ncm 解成本地普通音频（mp3/flac…），供音频处理链继续用。

NCM 是网易云的加密容器，ffmpeg 解不了，本模块自己解。字节布局（对着真机文件核对过）：

    头    b"CTENFDAM" + 2 字节 + uint32 密钥长度 + 密钥块（每字节 XOR 0x64）
    密钥  AES-128-ECB 解密（固定密钥）→ 去 PKCS7 填充 → 去掉 17 字节
          "neteasecloudmusic" 前缀，剩下的就是音频密钥
    meta  uint32 长度 + 密文（每字节 XOR 0x63）→ 前 22 字节是
          "163 key(Don't modify):" → 剩下是 base64 → AES-128-ECB 解密 → 去填充
          → 前 6 字节 "music:" → JSON（曲名/艺术家/格式/时长）
    音频  meta 之后是封面块（crc32 + 标志 + 长度 + JPEG 数据），再往后是音频流，
          逐字节与一段 256 字节的密钥流异或

音频密钥流网易云换过算法，公开实现里有两套（见 _pad_rc4_std / _pad_mbox）。
两套都算一遍，用解密后文件头的魔数（ID3/fLaC/OggS…）判定用哪套——选错一套
解出来全是噪声，界面上看不出所以然。

依赖方向：只依赖同目录的 video_tools（取错误类型）；可选依赖 cryptography
（更快），缺包时走内置的纯 Python AES-128（只用于解几十字节的头部，够快），
主路径不因缺包挂掉。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re

from .video_tools import VideoToolsError

NCM_EXT = ".ncm"

NCM_MAGIC = b"CTENFDAM"
CORE_KEY = b"hzHRAmso5kInbaxW"          # 密钥块 AES 密钥
META_KEY = b"#14ljk_!\\]&0U<'("          # meta AES 密钥
KEY_PREFIX = b"neteasecloudmusic"       # 密钥块明文前缀（17 字节）
META_TEXT_PREFIX = b"163 key(Don't modify):"
META_JSON_PREFIX = b"music:"

_CHUNK = 4 * 1024 * 1024

# 文件头魔数 → 容器格式（用于判定音频起点与密钥流实现是否选对）
_MAGICS = (
    (b"ID3", "mp3"),
    (b"fLaC", "flac"),
    (b"OggS", "ogg"),
    (b"RIFF", "wav"),
    (b"\x1a\x45\xdf\xa3", "mka"),
)
_EXT_BY_FMT = {"mp3": ".mp3", "flac": ".flac", "ogg": ".ogg",
               "wav": ".wav", "mka": ".mka"}


# ---------------------------------------------------------------- AES-128

def _build_sbox() -> tuple[bytes, bytes]:
    """按 GF(2^8) 生成 AES S 盒与逆 S 盒（标准算法，NIST 向量在测试里钉住）。"""
    sbox = [0] * 256
    p = q = 1
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        q ^= (q << 1) & 0xFF
        q ^= (q << 2) & 0xFF
        q ^= (q << 4) & 0xFF
        if q & 0x80:
            q ^= 0x09
        rot = q ^ ((q << 1) | (q >> 7)) ^ ((q << 2) | (q >> 6)) \
            ^ ((q << 3) | (q >> 5)) ^ ((q << 4) | (q >> 4))
        sbox[p] = (rot ^ 0x63) & 0xFF
        if p == 1:
            break
    sbox[0] = 0x63
    inv = [0] * 256
    for i, v in enumerate(sbox):
        inv[v] = i
    return bytes(sbox), bytes(inv)


_SBOX, _INV_SBOX = _build_sbox()


def _xtime(a: int) -> int:
    a <<= 1
    return (a ^ 0x1B) & 0xFF if a & 0x100 else a


def _mul(a: int, b: int) -> int:
    out = 0
    for _ in range(8):
        if b & 1:
            out ^= a
        b >>= 1
        a = _xtime(a)
    return out & 0xFF


def _expand_key(key: bytes) -> list[list[int]]:
    """AES-128 密钥扩展：44 个字（每字 4 字节）。"""
    if len(key) != 16:
        raise ValueError("AES-128 密钥必须是 16 字节")
    w = [list(key[i * 4:i * 4 + 4]) for i in range(4)]
    rcon = 1
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = t[1:] + t[:1]
            t = [_SBOX[b] for b in t]
            t[0] ^= rcon
            rcon = _xtime(rcon)
        w.append([w[i - 4][j] ^ t[j] for j in range(4)])
    return w


def _decrypt_block(block: bytes, w: list[list[int]]) -> bytes:
    s = list(block)

    def add_round_key(rnd: int):
        for c in range(4):
            for r in range(4):
                s[c * 4 + r] ^= w[rnd * 4 + c][r]

    def inv_shift_rows():
        # 逆行移位 = 每行向右循环移 r 位（ShiftRows 是向左）
        for r in range(1, 4):
            row = [s[c * 4 + r] for c in range(4)]
            row = row[-r:] + row[:-r]
            for c in range(4):
                s[c * 4 + r] = row[c]

    add_round_key(10)
    for rnd in range(9, 0, -1):
        inv_shift_rows()
        for i in range(16):
            s[i] = _INV_SBOX[s[i]]
        add_round_key(rnd)
        for c in range(4):
            a = s[c * 4:c * 4 + 4]
            s[c * 4 + 0] = _mul(a[0], 14) ^ _mul(a[1], 11) ^ _mul(a[2], 13) ^ _mul(a[3], 9)
            s[c * 4 + 1] = _mul(a[0], 9) ^ _mul(a[1], 14) ^ _mul(a[2], 11) ^ _mul(a[3], 13)
            s[c * 4 + 2] = _mul(a[0], 13) ^ _mul(a[1], 9) ^ _mul(a[2], 14) ^ _mul(a[3], 11)
            s[c * 4 + 3] = _mul(a[0], 11) ^ _mul(a[1], 13) ^ _mul(a[2], 9) ^ _mul(a[3], 14)
    inv_shift_rows()
    for i in range(16):
        s[i] = _INV_SBOX[s[i]]
    add_round_key(0)
    return bytes(s)


def _aes_ecb_decrypt_py(blob: bytes, key: bytes) -> bytes:
    """内置 AES-128-ECB 解密（缺 cryptography 时的兜底，只解头部那几十字节）。"""
    if len(blob) % 16:
        raise ValueError("AES 密文长度必须是 16 的倍数")
    w = _expand_key(key)
    return b"".join(_decrypt_block(blob[i:i + 16], w)
                    for i in range(0, len(blob), 16))


def aes_ecb_decrypt(blob: bytes, key: bytes) -> bytes:
    """AES-128-ECB 解密：有 cryptography 用它，没有走内置实现。"""
    try:
        from cryptography.hazmat.primitives.ciphers import (  # noqa: PLC0415
            Cipher, algorithms, modes)
    except ImportError:
        return _aes_ecb_decrypt_py(blob, key)
    dec = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    return dec.update(blob) + dec.finalize()


def _unpad(data: bytes) -> bytes:
    """去 PKCS7 填充；填充字节不合规时原样返回（别把数据吃掉）。"""
    if not data:
        return data
    pad = data[-1]
    if 1 <= pad <= 16 and len(data) >= pad:
        tail = data[-pad:]
        if all(b == pad for b in tail):
            return data[:-pad]
    return data


# ------------------------------------------------------------ 音频密钥流

def _pad_rc4_std(key: bytes) -> bytes:
    """一套公开实现：KSA 是标准 RC4，PRGA 不再交换 S 盒。

    因此密钥流以 256 字节为周期——整段音频就是和一个固定 256 字节的
    掩码异或，定位到音频起点后按字节对齐即可。
    """
    s = list(range(256))
    j = 0
    klen = len(key)
    for i in range(256):
        j = (j + s[i] + key[i % klen]) & 0xFF
        s[i], s[j] = s[j], s[i]
    pad = bytearray(256)
    i = j = 0
    for n in range(256):
        i = (i + 1) & 0xFF
        j = (i + s[i]) & 0xFF
        pad[n] = s[(s[i] + s[j]) & 0xFF]
    return bytes(pad)


def _pad_mbox(key: bytes) -> bytes:
    """另一套公开实现：KSA 用 last_byte 累加、PRGA 用静态 S 盒（同样 256 周期）。"""
    s = bytearray(range(256))
    c = 0
    last = 0
    ko = 0
    klen = len(key)
    for i in range(256):
        swap = s[i]
        c = (swap + last + key[ko]) & 0xFF
        ko += 1
        if ko >= klen:
            ko = 0
        s[i] = s[c]
        s[c] = swap
        last = c
    pad = bytearray(256)
    for n in range(256):
        j = n & 0xFF
        pad[n] = s[(s[j] + s[(s[j] + j) & 0xFF]) & 0xFF]
    return bytes(pad)


def _xor(data: bytes, pad: bytes, phase: int = 0) -> bytes:
    """按 256 字节周期掩码异或（大块用大整数异或，C 层速度，别逐字节循环）。"""
    if not data:
        return b""
    aligned = pad[phase:] + pad[:phase] if phase else pad
    n = len(data)
    rep = (aligned * (n // 256 + 1))[:n]
    return (int.from_bytes(data, "big") ^ int.from_bytes(rep, "big")).to_bytes(n, "big")


# ------------------------------------------------------------ 文件解析

def _u32(data: bytes, off: int) -> int:
    return int.from_bytes(data[off:off + 4], "little")


def _parse_header(data: bytes) -> tuple[bytes, bytes, int]:
    """解析头部 → (音频密钥, meta 密文, meta 结束偏移)。"""
    if len(data) < 16 or data[:8] != NCM_MAGIC:
        raise VideoToolsError(400, "不是有效的 NCM 文件（缺少 CTENFDAM 文件头）")
    off = 10
    key_len = _u32(data, off)
    off += 4
    if not 0 < key_len <= 4096 or off + key_len > len(data):
        raise VideoToolsError(400, "NCM 文件头损坏：密钥长度不合法")
    blob = bytes(b ^ 0x64 for b in data[off:off + key_len])
    off += key_len
    try:
        plain = _unpad(aes_ecb_decrypt(blob, CORE_KEY))
    except ValueError as e:
        raise VideoToolsError(400, f"NCM 文件头无法解密：{e}") from e
    if not plain.startswith(KEY_PREFIX):
        raise VideoToolsError(400, "NCM 文件头无法解密：密钥内容不符合预期")
    audio_key = plain[len(KEY_PREFIX):]
    if not audio_key:
        raise VideoToolsError(400, "NCM 文件头无法解密：音频密钥为空")

    if off + 4 > len(data):
        raise VideoToolsError(400, "NCM 文件损坏：缺少 meta 段")
    meta_len = _u32(data, off)
    off += 4
    if meta_len > len(data) or off + meta_len > len(data):
        raise VideoToolsError(400, "NCM 文件损坏：meta 段长度不合法")
    meta_blob = data[off:off + meta_len]
    return audio_key, meta_blob, off + meta_len


def _parse_meta(meta_blob: bytes) -> dict:
    """尽力解析 meta（曲名/格式/时长）。解析失败不算致命——音频照样能解。"""
    try:
        blob = bytes(b ^ 0x63 for b in meta_blob)
        if blob.startswith(META_TEXT_PREFIX):
            blob = blob[len(META_TEXT_PREFIX):]
        raw = base64.b64decode(blob + b"=" * (-len(blob) % 4))
        plain = _unpad(aes_ecb_decrypt(raw, META_KEY))
        if plain.startswith(META_JSON_PREFIX):
            plain = plain[len(META_JSON_PREFIX):]
        text = plain.decode("utf-8", "ignore")
        start = text.find("{")
        if start < 0:
            return {}
        meta = json.loads(text[start:])
        return meta if isinstance(meta, dict) else {}
    except Exception:
        # meta 只是锦上添花（曲名/格式），解不开不该让整个音频处理失败
        return {}


def _sniff(data: bytes, off: int, pad: bytes) -> str | None:
    """按给定密钥流解密 off 处的字节，判定是不是音频容器头。"""
    if off < 0 or off + 4 > len(data):
        return None
    head = bytes(b ^ pad[i] for i, b in enumerate(data[off:off + 16]))
    for magic, fmt in _MAGICS:
        if head.startswith(magic):
            if fmt == "mp3" and not (head[3] in (2, 3, 4) and head[4] == 0):
                continue        # ID3 版本号不合法，当噪声
            return fmt
    # 无 ID3 的裸 MP3：帧同步 0xFF Ex，且层号不为 0、版本号不为保留值
    if head[0] == 0xFF and (head[1] & 0xE0) == 0xE0:
        if (head[1] >> 1) & 0x03 and (head[1] >> 3) & 0x03 != 1:
            return "mp3"
    return None


def _candidate_offsets(data: bytes, meta_end: int) -> list[int]:
    """按已知布局列出音频起点的候选位置（封面块长度各处实现不一，全试一遍）。"""
    cands = [meta_end, meta_end + 4]
    base = meta_end
    if len(data) >= base + 13:
        flag = data[base + 4]
        a = _u32(data, base + 5)
        b = _u32(data, base + 9)
        for size in (a, b):
            if 0 < size < len(data):
                cands.append(base + 13 + size)
                cands.append(base + 9 + size)
                cands.append(base + 5 + size)
        if flag == 0:
            cands.extend([base + 5, base + 9, base + 13])
    return cands


def _sweep(data: bytes, start: int, pad: bytes) -> tuple[int, str] | None:
    """兜底：全文件找音频起点。

    音频起点的密钥流下标必为 0，所以「解密后首字节 == 魔数」等价于
    「原始字节 == 魔数 ^ pad[0:L]」——一次 find 就能定位，不必逐字节试。
    """
    for magic, fmt in _MAGICS:
        pattern = bytes(pad[i] ^ magic[i] for i in range(len(magic)))
        pos = data.find(pattern, start)
        while pos >= 0:
            if _sniff(data, pos, pad) == fmt:
                return pos, fmt
            pos = data.find(pattern, pos + 1)
    return None


def _locate_audio(data: bytes, meta_end: int,
                  pads: tuple[bytes, ...]) -> tuple[int, bytes, str] | None:
    """定位音频数据起点 + 该用哪套密钥流。返回 (起点, 密钥流, 容器格式)。"""
    for off in _candidate_offsets(data, meta_end):
        for pad in pads:
            fmt = _sniff(data, off, pad)
            if fmt:
                return off, pad, fmt
    for pad in pads:
        hit = _sweep(data, meta_end, pad)
        if hit:
            return hit[0], pad, hit[1]
    return None


def _safe_stem(name: str) -> str:
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name or "")).strip(" .")
    return stem[:80] or "audio"


def is_ncm(path: str) -> bool:
    """只看扩展名——调用方已按扩展名分派，这里不再读文件。"""
    return os.path.splitext(str(path or ""))[1].lower() == NCM_EXT


def decode(src: str, work_dir: str) -> dict:
    """解密 .ncm → 普通音频文件，落 work_dir。

    返回 {"path","name","format","size","duration"(秒),"meta"}；
    文件已解过且源文件没变则复用，不重复解密。
    """
    src = os.path.abspath(os.path.expanduser(str(src or "")))
    if not os.path.isfile(src):
        raise VideoToolsError(400, f"文件不存在：{src}")
    try:
        with open(src, "rb") as f:
            data = f.read()
    except OSError as e:
        raise VideoToolsError(400, f"无法读取 NCM 文件：{e}") from e

    audio_key, meta_blob, meta_end = _parse_header(data)
    pads = (_pad_rc4_std(audio_key), _pad_mbox(audio_key))
    found = _locate_audio(data, meta_end, pads)
    if not found:
        raise VideoToolsError(
            400, "无法定位音频数据：这个 NCM 文件的加密格式暂不支持")
    off, pad, fmt = found
    meta = _parse_meta(meta_blob)

    stem = _safe_stem(meta.get("musicName") or os.path.splitext(os.path.basename(src))[0])
    tag = hashlib.sha1(f"{src}|{len(data)}".encode("utf-8")).hexdigest()[:8]
    ext = _EXT_BY_FMT.get(fmt, ".mp3")
    out_path = os.path.join(work_dir, f"{stem}-{tag}{ext}")

    if not (os.path.isfile(out_path)
            and os.path.getmtime(out_path) >= os.path.getmtime(src)):
        os.makedirs(work_dir, exist_ok=True)
        try:
            with open(out_path, "wb") as f:
                for pos in range(off, len(data), _CHUNK):
                    chunk = data[pos:pos + _CHUNK]
                    f.write(_xor(chunk, pad, (pos - off) & 0xFF))
        except OSError as e:
            raise VideoToolsError(500, f"无法写出解密文件：{e}") from e

    duration = 0.0
    try:
        duration = float(meta.get("duration") or 0) / 1000.0
    except (TypeError, ValueError):
        duration = 0.0
    return {
        "path": out_path,
        "name": os.path.basename(out_path),
        "format": fmt,
        "size": os.path.getsize(out_path),
        "duration": duration,
        "meta": meta,
    }
