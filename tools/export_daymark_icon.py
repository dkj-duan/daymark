"""Export the Daymark calendar mascot for desktop and web icons.

Requires Pillow at asset-build time; the application does not depend on this script.
"""
from base64 import b64encode
from io import BytesIO
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent


def main():
    source = Image.open(ROOT / "assets/daymark-mascot-source.png").convert("RGBA")
    side = min(source.size)
    left = (source.width - side) // 2
    top = (source.height - side) // 2
    source = source.crop((left, top, left + side, top + side))
    source.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    master = Image.new("RGBA", (1024, 1024))
    master.alpha_composite(source, ((1024 - source.width) // 2, (1024 - source.height) // 2))
    for path in ("assets/daymark-icon.png", "vigil/static/daymark-icon.png", "frontend/public/daymark-icon.png"):
        master.save(ROOT / path)
    master.save(ROOT / "assets/vigil.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    favicon = master.resize((64, 64), Image.Resampling.LANCZOS)
    for path in ("vigil/static/favicon.png", "frontend/public/favicon.png"):
        favicon.save(ROOT / path)
    buffer = BytesIO()
    master.resize((256, 256), Image.Resampling.LANCZOS).save(buffer, format="PNG")
    encoded = b64encode(buffer.getvalue()).decode("ascii")
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><image width="256" height="256" href="data:image/png;base64,{encoded}"/></svg>\n'
    for path in ("assets/daymark-icon.svg", "vigil/static/favicon.svg", "frontend/public/favicon.svg"):
        (ROOT / path).write_text(svg, encoding="utf-8")


if __name__ == "__main__":
    main()
