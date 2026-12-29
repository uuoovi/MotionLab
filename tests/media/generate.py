"""Rebuild the original Soft Forms study and the two test variants."""

import argparse
from functools import lru_cache
import json
from pathlib import Path
import subprocess
import tempfile
from math import cos, sin, pi
from PIL import Image, ImageDraw, ImageFont, ImageFilter

HERE = Path(__file__).resolve().parent
RECIPE = json.loads((HERE / "ground_truth.json").read_text(encoding="utf8"))
BG = "#f6f3ec"
DARK = "#171612"
ORANGE = "#ff4315"
S = 2
BOLD = "/usr/share/fonts/opentype/urw-base35/NimbusSans-Bold.otf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
SHAPE_SIZE = (360 * S, 336 * S)


@lru_cache(maxsize=64)
def font(path, size):
    return ImageFont.truetype(path, round(size * S))


def words(draw, x, y, text, size, spacing=0, face=BOLD, color=DARK):
    f = font(face, size)
    x *= S
    for ch in text:
        draw.text((round(x), y * S), ch, font=f, anchor="ls", fill=color)
        x += f.getlength(ch) + spacing * S


def emblem(draw, x, y, angle):
    for i in range(6):
        a = angle + i * pi / 6
        c, s = cos(a), sin(a)
        draw.polygon(
            [
                ((x + u * c - v * s) * S, (y + u * s + v * c) * S)
                for u, v in [(-13, -1.8), (13, -1.8), (13, 1.8), (-13, 1.8)]
            ],
            fill=ORANGE,
        )


def layout(n, knot, portrait=False):
    w, h = (360, 640) if portrait else (640, 360)
    canvas = Image.new("RGB", (w * S, h * S), BG)
    draw = ImageDraw.Draw(canvas)
    emblem(draw, 40, 31, n * 0.033)
    words(draw, 60, 37, "Orbit Studio", 17, -0.8)
    words(draw, 196, 35, "OBJECT  /  01", 10.5, 0.5, MONO)

    x, y = (0, 239) if portrait else (282, 11)
    shadow = Image.new("L", canvas.size)
    sy = y + 292 - 5 * sin(n * 0.041)
    ImageDraw.Draw(shadow).ellipse(((x + 75) * S, (sy - 8) * S, (x + 284) * S, (sy + 8) * S), fill=58)
    canvas.paste("#663d2e", (0, 0, w * S, h * S), shadow.filter(ImageFilter.GaussianBlur(10 * S)))
    canvas.paste(knot, (x * S, y * S), knot)
    words(draw, 24, 156, "Soft", 97, -6.5)
    words(draw, 22, 238, "Forms", 97, -6.5)

    y = h - 31
    words(draw, 28, y + 5, "FRAME", 11, 0.6, MONO)
    words(draw, 70, y + 7, f"{n:04d}" if n < 0 else f" {n:03d}", 21, -0.5, MONO)
    # Duplicate visible number as 8 bits, MSB at left.
    for i in range(8):
        x = 128 + i * 6
        color = DARK if ((n & 255) >> (7 - i)) & 1 else "#d2cdc2"
        draw.rectangle((x * S, (y - 7) * S, (x + 4) * S - 1, (y + 7) * S - 1), fill=color)
    x0, x1 = 198, w - 28
    u = max(0, min(1, n / (RECIPE["frames"] - 1)))
    draw.line((x0 * S, y * S, x1 * S, y * S), fill="#d4cfc6", width=2 * S)
    draw.line((x0 * S, y * S, round((x0 + (x1 - x0) * u) * S), y * S), fill=ORANGE, width=2 * S)
    x = round(x0 + (x1 - x0) * u)
    draw.ellipse(((x - 4) * S, (y - 4) * S, (x + 4) * S, (y + 4) * S), fill=ORANGE)
    return canvas.resize((w, h), Image.Resampling.LANCZOS)


def cover(img):
    img = img.copy()
    x, y, w, h = RECIPE["rect"]
    img.paste(tuple(RECIPE["mask_rgb"]), (x, y, x + w, y + h))
    return img


def encoder(path, w, h):
    return subprocess.Popen(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{w}x{h}",
            "-r",
            str(RECIPE["fps"]),
            "-i",
            "pipe:0",
            "-an",
            "-vcodec",
            "libx264",
            "-threads",
            "2",
            "-preset",
            "medium",
            "-pix_fmt",
            "yuv420p",
            "-profile:v",
            "high",
            "-qp",
            "14",
            "-g",
            "12",
            "-bf",
            "0",
            "-sc_threshold",
            "0",
            "-x264-params",
            "open-gop=0:rc-lookahead=0",
            "-movflags",
            "+faststart",
            str(path),
        ],
        stdin=subprocess.PIPE,
    )


def generate(out):
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        tmp = Path(tmp)
        exe = tmp / "knot"
        subprocess.run(["g++", "-O3", "-std=c++17", str(HERE / "knot.cpp"), "-o", str(exe)], check=True)
        fps = RECIPE["fps"]
        start, end = [int(s * fps) for s in RECIPE["interval"]]
        intro = int(RECIPE["offset"] * fps)
        portrait = RECIPE["portrait"]
        with (
            encoder(tmp / "A.mp4", 640, 360) as a,
            encoder(tmp / "B.mp4", 640, 360) as b,
            encoder(tmp / "portrait.mp4", portrait["width"], portrait["height"]) as p,
            subprocess.Popen(
                [str(exe), str(-intro), str(RECIPE["frames"] - 1)], stdout=subprocess.PIPE
            ) as render,
        ):
            for n in range(-intro, RECIPE["frames"]):
                raw = render.stdout.read(SHAPE_SIZE[0] * SHAPE_SIZE[1] * 4)
                knot = Image.frombytes("RGBA", SHAPE_SIZE, raw)
                img = layout(n, knot)
                if n >= 0:
                    a.stdin.write(img.tobytes())
                b.stdin.write((cover(img) if start <= n < end else img).tobytes())
                if 0 <= n < portrait["frames"]:
                    p.stdin.write(layout(n, knot, True).tobytes())
        for child in (a, b, p, render):
            if child.returncode:
                raise RuntimeError(f"{child.args[0]} exited with {child.returncode}")
        for name in ("A.mp4", "B.mp4", "portrait.mp4"):
            (tmp / name).replace(out / name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE / "generated")
    generate(parser.parse_args().out)
