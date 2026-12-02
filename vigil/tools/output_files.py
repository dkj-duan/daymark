"""Copy generated files to a configured output directory without overwriting files."""
import logging
from pathlib import Path
import re
import shutil

log = logging.getLogger("vigil.output_files")


def save_output_file(source: Path, directory: str, name: str) -> Path:
    folder = Path(directory).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).rstrip(" .") or source.name
    target = folder / clean
    if target == source.resolve():
        return target
    with source.open("rb") as reader:
        for number in range(10_000):
            destination = target if number == 0 else target.with_stem(f"{target.stem}-{number}")
            try:
                stream = destination.open("xb")
            except FileExistsError:
                continue
            try:
                with stream:
                    shutil.copyfileobj(reader, stream, 1024 * 1024)
            except OSError:
                try:
                    destination.unlink(missing_ok=True)
                except OSError:
                    log.warning("无法清理未写完的文件 %s", destination, exc_info=True)
                raise
            return destination
    raise FileExistsError(f"无法为 {target.name} 分配可用文件名")
