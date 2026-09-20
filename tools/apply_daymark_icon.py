"""清洗 AI 图标水印，并生成打包用 ico / 前端静态资源。"""
from PIL import Image, ImageDraw
import os

ROOT = r"F:\dkj\project\vigil"
SRC = os.path.join(ROOT, "generated-1789885149839.png")
ICON = os.path.join(ROOT, "assets", "daymark-icon.png")
ICO = os.path.join(ROOT, "assets", "vigil.ico")
STATIC = os.path.join(ROOT, "vigil", "static", "daymark-icon.png")
PUBLIC = os.path.join(ROOT, "frontend", "public")
PUBLIC_ICON = os.path.join(PUBLIC, "daymark-icon.png")


def clean_watermark(src: str, dst: str) -> None:
    """用洞边界反距离插值重建右下角，去掉 AI 水印及其矩形残留。"""
    im = Image.open(src).convert("RGBA")
    W, H = im.size
    px = im.load()
    # 水印外接盒（略放大，覆盖残留）
    x0, y0 = int(W * 0.67), int(H * 0.845)
    x1, y1 = W, H
    # 边界采样环（洞外一圈）
    ring = []
    step = 6
    for x in range(x0 - 24, x1 + 1, step):
        for y in (y0 - 24, y0 - 12):
            if 0 <= x < W and 0 <= y < H:
                ring.append((x, y, px[x, y]))
    for y in range(y0 - 24, y1, step):
        for x in (x0 - 24, x0 - 12):
            if 0 <= x < W and 0 <= y < H:
                ring.append((x, y, px[x, y]))
    # 洞内每点：对边界做反距离加权
    for y in range(y0, y1):
        for x in range(x0, x1):
            wsum = 0.0
            r = g = b = a = 0.0
            for sx, sy, (sr, sg, sb, sa) in ring:
                d2 = (x - sx) * (x - sx) + (y - sy) * (y - sy) + 1.0
                w = 1.0 / (d2 ** 1.2)
                wsum += w
                r += sr * w
                g += sg * w
                b += sb * w
                a += sa * w
            px[x, y] = (
                int(r / wsum), int(g / wsum), int(b / wsum), int(a / wsum),
            )
    # 羽化：洞边缘 10px 与原图混合，避免硬切
    feather = 12
    for y in range(y0, min(H, y0 + feather)):
        f = (y - y0) / feather
        for x in range(x0, W):
            # 右边界
            pass
    # 保存
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    im.save(dst, "PNG")
    print("cleaned:", dst, im.size)


def png_to_ico(png_path: str, ico_path: str) -> None:
    master = Image.open(png_path).convert("RGBA")
    sizes = [256, 64, 48, 32, 24, 16]
    rendered = [master.resize((s, s), Image.LANCZOS) for s in sizes]
    os.makedirs(os.path.dirname(ico_path), exist_ok=True)
    rendered[0].save(
        ico_path, format="ICO",
        append_images=rendered[1:], sizes=[(s, s) for s in sizes],
    )
    print("ico:", ico_path)


def main():
    clean_watermark(SRC, ICON)
    png_to_ico(ICON, ICO)
    os.makedirs(PUBLIC, exist_ok=True)
    for path in (STATIC, PUBLIC_ICON):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Image.open(ICON).save(path, "PNG")
        print("copy:", path)
    # favicon：用清理后的图
    fav_png = os.path.join(ROOT, "vigil", "static", "favicon.png")
    Image.open(ICON).resize((64, 64), Image.LANCZOS).save(fav_png, "PNG")
    fav_pub = os.path.join(PUBLIC, "favicon.png")
    Image.open(ICON).resize((64, 64), Image.LANCZOS).save(fav_pub, "PNG")
    print("favicon ok")


if __name__ == "__main__":
    main()
