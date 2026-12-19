"""从采集进程的第二路输出读取低帧率 JPEG。只在内存中保留最新一张。"""
import base64
import threading
import time


def output_args(src):
    filters = ["fps=2"]
    if src["kind"] == "ddagrab":
        filters.extend(["hwdownload", "format=bgra"])
    filters.append("scale=480:270:force_original_aspect_ratio=decrease:force_divisible_by=2")
    return ["-map", "0:v:0", "-vf", ",".join(filters), "-c:v", "mjpeg",
            "-threads", "1", "-q:v", "6", "-f", "image2pipe", "pipe:1"]


class LivePreview:
    def __init__(self):
        self.latest = None

    def start(self, stream):
        threading.Thread(target=self.read, args=(stream,), daemon=True,
                         name="vigil-record-preview").start()

    def read(self, stream):
        buf = bytearray()
        with stream:
            while chunk := stream.read1(32768):
                buf.extend(chunk)
                while (end := buf.find(b"\xff\xd9")) >= 0:
                    start = buf.find(b"\xff\xd8")
                    if 0 <= start < end:
                        self.latest = (time.monotonic(), bytes(buf[start:end+2]))
                    del buf[:end+2]
                if len(buf) > 1024 * 1024:
                    buf.clear()

    def image(self):
        frame = self.latest
        if not frame or time.monotonic() - frame[0] > 3:
            return None
        return base64.b64encode(frame[1]).decode("ascii")
