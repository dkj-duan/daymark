"""网易云 NCM 解密与音频链接入（vigil/tools/ncm_tools.py）。

锁的是四件事：
1. 内置 AES-128（缺 cryptography 时的兜底）解得对——NIST 向量 + 与 cryptography 对拍；
2. 头部/密钥/meta 解析：NCM 的每一段偏移都是写死的，错了就是一堆噪声；
3. 音频起点定位靠魔数嗅探，且网易云换过的两套密钥流都能认出来；
4. 音频处理链放行 .ncm：校验、解密后转码、产物名仍用原始文件名。

真 FFmpeg 端到端用例在本机无 ffmpeg 时 skip（与视频/音频工具测试同口径）。
"""
import base64
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools import audio_tools as at  # noqa: E402
from vigil.tools import ncm_tools as nt  # noqa: E402
from vigil.tools.video_tools import VideoToolsError, find_ffmpeg  # noqa: E402

HAS_FFMPEG = find_ffmpeg() is not None


# ---------------------------------------------------------------- 测试侧 AES 加密

def _encrypt_block(block: bytes, w) -> bytes:
    """AES-128 加密单块（生产代码只解密，加密只在测试里用来造样本）。"""
    s = list(block)

    def add_round_key(rnd):
        for c in range(4):
            for r in range(4):
                s[c * 4 + r] ^= w[rnd * 4 + c][r]

    def shift_rows():
        for r in range(1, 4):
            row = [s[c * 4 + r] for c in range(4)]
            row = row[r:] + row[:r]
            for c in range(4):
                s[c * 4 + r] = row[c]

    add_round_key(0)
    for rnd in range(1, 10):
        for i in range(16):
            s[i] = nt._SBOX[s[i]]
        shift_rows()
        for c in range(4):
            a = s[c * 4:c * 4 + 4]
            s[c * 4 + 0] = nt._mul(a[0], 2) ^ nt._mul(a[1], 3) ^ a[2] ^ a[3]
            s[c * 4 + 1] = a[0] ^ nt._mul(a[1], 2) ^ nt._mul(a[2], 3) ^ a[3]
            s[c * 4 + 2] = a[0] ^ a[1] ^ nt._mul(a[2], 2) ^ nt._mul(a[3], 3)
            s[c * 4 + 3] = nt._mul(a[0], 3) ^ a[1] ^ a[2] ^ nt._mul(a[3], 2)
        add_round_key(rnd)
    shift_rows()
    for i in range(16):
        s[i] = nt._SBOX[s[i]]
    add_round_key(10)
    return bytes(s)


def _aes_ecb_encrypt(blob: bytes, key: bytes) -> bytes:
    w = nt._expand_key(key)
    return b"".join(_encrypt_block(blob[i:i + 16], w)
                    for i in range(0, len(blob), 16))


def _pkcs7(data: bytes) -> bytes:
    pad = 16 - len(data) % 16
    return data + bytes([pad]) * pad


def _xor(data: bytes, pad: bytes) -> bytes:
    rep = (pad * (len(data) // 256 + 1))[:len(data)]
    return bytes(a ^ b for a, b in zip(data, rep))


def _build_ncm(payload: bytes, *, key: bytes = b"test-audio-key-0123456789",
               variant: str = "std", cover: bytes = b"\xff\xd8\xff\xe0fake-jpeg",
               meta: dict | None = None, lie_cover_size: bool = False) -> bytes:
    """按真实布局造一个 NCM 样本（variant 决定用哪套音频密钥流）。

    lie_cover_size=True 时封面长度字段写错值——用来逼解码器走「魔数扫描」
    这条兜底路径（真实文件里封面块长度各家实现不一致）。
    """
    key_blob = bytes(b ^ 0x64 for b in _aes_ecb_encrypt(
        _pkcs7(nt.KEY_PREFIX + key), nt.CORE_KEY))

    meta_obj = meta if meta is not None else {
        "musicName": "测试曲目", "artist": [["歌手", "1"]], "format": "mp3",
        "duration": 1000,
    }
    text = nt.META_JSON_PREFIX + json.dumps(meta_obj, ensure_ascii=False).encode("utf-8")
    meta_blob = nt.META_TEXT_PREFIX + base64.b64encode(
        _aes_ecb_encrypt(_pkcs7(text), nt.META_KEY))
    meta_blob = bytes(b ^ 0x63 for b in meta_blob)

    pad_fn = nt._pad_rc4_std if variant == "std" else nt._pad_mbox
    audio = _xor(payload, pad_fn(key))

    size = 999999 if lie_cover_size else len(cover)
    out = bytearray(nt.NCM_MAGIC)
    out += b"\x01\x70"
    out += struct.pack("<I", len(key_blob)) + key_blob
    out += struct.pack("<I", len(meta_blob)) + meta_blob
    out += struct.pack("<I", 0x12345678)      # crc32
    out += b"\x01"                            # 有封面
    out += struct.pack("<I", size)
    out += struct.pack("<I", size)
    out += cover
    out += audio
    return bytes(out)


def _make_mp3(path: str, seconds: float = 1.0) -> bytes:
    """用 ffmpeg 生成真 mp3（样本必须是真码流，ffmpeg 才认）。"""
    import subprocess
    ffmpeg = find_ffmpeg()
    subprocess.run(
        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
         "-ac", "2", "-ar", "44100", "-b:a", "128k", path],
        check=True, capture_output=True)
    with open(path, "rb") as f:
        return f.read()


MP3_PAYLOAD = b"ID3\x03\x00\x00\x00\x00\x0aTIT2" + b"\x00" * 200
FLAC_PAYLOAD = b"fLaC\x00\x00\x00\x22" + b"\x00" * 100


# ---------------------------------------------------------------- AES

class AesTest(unittest.TestCase):

    def test_nist_known_answer(self):
        """NIST SP 800-38A F.1.1：AES-128 ECB 的已知答案对。"""
        key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
        cipher = bytes.fromhex("3925841d02dc09fbdc118597196a0b32")
        plain = bytes.fromhex("3243f6a8885a308d313198a2e0370734")
        self.assertEqual(nt._aes_ecb_decrypt_py(cipher, key), plain)

    def test_matches_cryptography(self):
        try:
            from cryptography.hazmat.primitives.ciphers import (  # noqa: PLC0415
                Cipher, algorithms, modes)
        except ImportError:
            self.skipTest("本机没装 cryptography")
        key = bytes(range(16))
        blob = bytes(range(256)) * 3
        enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
        cipher = enc.update(blob) + enc.finalize()
        self.assertEqual(nt._aes_ecb_decrypt_py(cipher, key), blob)
        self.assertEqual(nt.aes_ecb_decrypt(cipher, key), blob)
        # 测试侧的加密实现也要跟 cryptography 一致（否则样本本身不可信）
        self.assertEqual(_aes_ecb_encrypt(blob, key), cipher)

    def test_unpad_keeps_garbage(self):
        self.assertEqual(nt._unpad(b"abc" + bytes([3, 3, 3])), b"abc")
        # 填充字节不合规时别把数据吃掉
        self.assertEqual(nt._unpad(b"abcd\x05"), b"abcd\x05")


# ---------------------------------------------------------------- 解密

class DecodeTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = os.path.join(self.tmp.name, "work")

    def _write(self, name: str, blob: bytes) -> str:
        path = os.path.join(self.tmp.name, name)
        with open(path, "wb") as f:
            f.write(blob)
        return path

    def test_round_trip_std_keystream(self):
        src = self._write("a.ncm", _build_ncm(MP3_PAYLOAD, variant="std"))
        info = nt.decode(src, self.work)
        self.assertEqual(info["format"], "mp3")
        self.assertTrue(info["path"].endswith(".mp3"))
        with open(info["path"], "rb") as f:
            self.assertEqual(f.read(), MP3_PAYLOAD)

    def test_round_trip_mbox_keystream(self):
        """另一套公开实现的密钥流也得认出来（网易云换过算法）。"""
        src = self._write("b.ncm", _build_ncm(MP3_PAYLOAD, variant="mbox"))
        info = nt.decode(src, self.work)
        with open(info["path"], "rb") as f:
            self.assertEqual(f.read(), MP3_PAYLOAD)

    def test_flac_payload(self):
        src = self._write("c.ncm", _build_ncm(FLAC_PAYLOAD, variant="std"))
        info = nt.decode(src, self.work)
        self.assertEqual(info["format"], "flac")
        self.assertTrue(info["path"].endswith(".flac"))

    def test_meta_parsed(self):
        src = self._write("d.ncm", _build_ncm(MP3_PAYLOAD, meta={
            "musicName": "宝船", "format": "mp3", "duration": 232500}))
        info = nt.decode(src, self.work)
        self.assertEqual(info["meta"].get("musicName"), "宝船")
        self.assertAlmostEqual(info["duration"], 232.5, places=3)
        self.assertIn("宝船", info["name"])

    def test_audio_start_found_without_cover_layout(self):
        """封面长度字段不可信时，靠魔数扫描照样找得到音频起点。"""
        src = self._write("e.ncm", _build_ncm(MP3_PAYLOAD, lie_cover_size=True))
        info = nt.decode(src, self.work)
        with open(info["path"], "rb") as f:
            self.assertEqual(f.read(), MP3_PAYLOAD)

    def test_reuses_decoded_file(self):
        src = self._write("f.ncm", _build_ncm(MP3_PAYLOAD))
        first = nt.decode(src, self.work)
        mtime = os.path.getmtime(first["path"])
        second = nt.decode(src, self.work)
        self.assertEqual(first["path"], second["path"])
        self.assertEqual(os.path.getmtime(second["path"]), mtime)

    def test_not_ncm_file(self):
        src = self._write("g.mp3", b"ID3 not a ncm file")
        with self.assertRaises(VideoToolsError) as cm:
            nt.decode(src, self.work)
        self.assertIn("NCM", cm.exception.message)

    def test_truncated_file(self):
        src = self._write("h.ncm", nt.NCM_MAGIC + b"\x00" * 8)
        with self.assertRaises(VideoToolsError) as cm:
            nt.decode(src, self.work)
        self.assertTrue(cm.exception.message)

    def test_missing_file(self):
        with self.assertRaises(VideoToolsError):
            nt.decode(os.path.join(self.tmp.name, "nope.ncm"), self.work)


# ---------------------------------------------------------------- 音频处理链接入

class ChainTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = os.path.join(self.tmp.name, "歌曲.ncm")
        with open(self.src, "wb") as f:
            f.write(_build_ncm(MP3_PAYLOAD))

    def test_validate_srcs_accepts_ncm(self):
        self.assertEqual(at.validate_srcs([self.src]), [self.src])

    def test_prepare_sources_decrypts_ncm(self):
        work = os.path.join(self.tmp.name, "work")
        items = at._prepare_sources([self.src], work)
        self.assertEqual(len(items), 1)
        eff, origin = items[0]
        self.assertEqual(origin, self.src)
        self.assertNotEqual(eff, self.src)
        with open(eff, "rb") as f:
            self.assertEqual(f.read(), MP3_PAYLOAD)

    @unittest.skipUnless(HAS_FFMPEG, "本机没有 ffmpeg")
    def test_convert_output_named_after_source(self):
        """解密产物的文件名带哈希，输出名必须用原始文件名。"""
        payload = _make_mp3(os.path.join(self.tmp.name, "raw.mp3"))
        src = os.path.join(self.tmp.name, "歌曲.ncm")
        with open(src, "wb") as f:
            f.write(_build_ncm(payload))
        out = os.path.join(self.tmp.name, "out")
        os.makedirs(out, exist_ok=True)
        work = os.path.join(self.tmp.name, "work")
        res = at.run("convert", {"format": "mp3", "bitrate": "128k"},
                     [src], out, ctx={"work_dir": work})
        self.assertEqual(len(res["results"]), 1)
        name = res["results"][0]["name"]
        self.assertTrue(name.startswith("歌曲-"), name)
        self.assertTrue(name.endswith(".mp3"), name)
        self.assertGreater(os.path.getsize(res["results"][0]["path"]), 0)


class FrontendContractTest(unittest.TestCase):
    """前端契约：.ncm 必须出现在选择框与提示里（改前端别把这条改了）。"""

    def _page(self) -> str:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(root, "frontend", "src", "pages", "AudioPage.jsx")
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    def test_accept_list_includes_ncm(self):
        self.assertIn(".ncm", self._page())

    def test_empty_hint_mentions_ncm(self):
        self.assertIn("NCM", self._page())


if __name__ == "__main__":
    unittest.main()
