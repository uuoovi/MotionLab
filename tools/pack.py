"""Local, deterministic ZIP packaging. Only source and handoff files are shipped."""

from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import argparse
from hashlib import sha256
import json
import base64

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ["src", "samples", "tools", "docs", "tests"]
FILES = ["index.html", "README.md", "启动说明.txt", "PROGRESS.md", "TEST_REPORT.md", "LICENSE.txt"]


def contents():
    embedded = json.loads(
        (ROOT / "samples/embedded.js")
        .read_text(encoding="utf-8")
        .split("window.motionSamples = ")[1]
        .strip()
        .removesuffix(";")
    )
    if len(embedded) != 2:
        raise ValueError("Expected exactly two embedded videos")
    for k, data in zip("AB", embedded):
        if base64.b64decode(data, validate=True) != (ROOT / "samples" / f"{k}.mp4").read_bytes():
            raise ValueError("Regenerate samples/embedded.js via python tools/bundle.py")
    sources = [ROOT / name for name in FILES if (ROOT / name).is_file()]
    for folder in FOLDERS:
        for path in sorted((ROOT / folder).rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            if any(
                p.startswith(".") or p in ("__pycache__", "generated", "node_modules", "test-results")
                for p in path.relative_to(ROOT).parts
            ):
                continue
            if path.name != "mediabunny-1.66.8-source.zip" and path.suffix not in {
                ".js",
                ".css",
                ".svg",
                ".mp4",
                ".jpg",
                ".webp",
                ".png",
                ".py",
                ".cpp",
                ".md",
                ".txt",
                ".html",
                ".json",
                ".ico",
            }:
                continue
            sources.append(path)
    return sources


def build(dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(dest, "w", compression=ZIP_DEFLATED, compresslevel=7) as z:
        for path in contents():
            name = "MotionLab/" + path.relative_to(ROOT).as_posix()
            info = ZipInfo(name, date_time=(2026, 12, 27, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            z.writestr(info, path.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=7)
    with ZipFile(dest) as z:
        if z.testzip():
            raise ValueError("Archive verification failed")
        print(
            dest,
            len(z.namelist()),
            "files",
            dest.stat().st_size,
            "bytes",
            sha256(dest.read_bytes()).hexdigest(),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.output.resolve())
