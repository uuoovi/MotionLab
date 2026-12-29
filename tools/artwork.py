"""Render both illustrations from the analytic 3D surface. Requires g++ and FFmpeg."""

from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
out = root / "src" / "art"
out.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root) as work:
    for style, flags in [("surface", []), ("mesh", ["-DKNOT_WIRE"])]:
        exe = Path(work) / "sculpture"
        subprocess.run(
            [
                "g++",
                "-O3",
                "-std=c++17",
                "-DKNOT_SCALE=6",
                *flags,
                str(root / "tests/media/knot.cpp"),
                "-o",
                str(exe),
            ],
            check=True,
        )
        raw = subprocess.check_output([str(exe), "112", "112"])
        subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "rawvideo",
                "-s",
                "2160x2016",
                "-pix_fmt",
                "rgba",
                "-i",
                "pipe:0",
                "-frames:v",
                "1",
                "-vf",
                "scale=1080:1008:flags=lanczos",
                "-c:v",
                "libwebp",
                "-quality",
                "96",
                "-compression_level",
                "6",
                str(out / (style + ".webp")),
            ],
            input=raw,
            check=True,
        )
