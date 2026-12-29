"""Independent calculations on pixels read from the UI, never on product internals."""

import base64
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image

from media.read_frame import read_frame

TRUTH = json.loads(
    (Path(__file__).resolve().parents[1] / "media" / "ground_truth.json").read_text(encoding="utf-8")
)
SIZE = TRUTH["width"], TRUTH["height"]
SHIFT = TRUTH["offset"]
FPS = TRUTH["fps"]
X, Y, W, H = TRUTH["rect"]
PATCH = X / SIZE[0], Y / SIZE[1], W / SIZE[0], H / SIZE[1]


def require(ok, message):
    """Do not let python -O hide failed checks."""
    if not ok:
        raise AssertionError(message)


def decode_png(uri):
    prefix = "data:image/png;base64,"
    require(uri.startswith(prefix), "截图必须是内嵌的 PNG")
    image = Image.open(io.BytesIO(base64.b64decode(uri[len(prefix) :], validate=True)))
    require(image.format == "PNG", "截图实际内容不是 PNG")
    return image.convert("RGB")


def difference(left, right):
    require(left.size == right.size, f"图片尺寸不等 {left.size}、{right.size}")
    # Convert before subtracting to avoid uint8 underflow.
    pixels = np.abs(np.asarray(left, dtype=np.int16) - np.asarray(right, dtype=np.int16))
    return pixels.mean(axis=2)


def regional_means(delta):
    require(delta.shape == SIZE[::-1], f"测试图尺寸异常 {delta.shape}")
    roi = np.zeros(delta.shape, dtype=bool)
    roi[Y : Y + H, X : X + W] = True
    return {"inside": float(delta[roi].mean()), "outside": float(delta[~roi].mean())}


def number(image, seconds, source):
    """Read the code next to FRAME. The decoding result is independent of the clock."""
    stamp = read_frame(image)
    expected = round((seconds - (SHIFT if source == "B" else 0)) * FPS)
    require(abs(stamp - expected) <= 1, f"{source} @ {seconds}s 读出帧 {stamp}，应在 {expected} ±1")
    return stamp


def compare_stills(original, current, label):
    require(original.size == current.size, f"{label} 截图尺寸变化")
    require(original.tobytes() == current.tobytes(), f"{label} 像素不一致")


def region_relative(frame, box, expected):
    """Check all four edges, allowing pointer rounding and a thin outline."""
    actual = (
        (box["x"] - frame["x"]) / frame["width"],
        (box["y"] - frame["y"]) / frame["height"],
        box["width"] / frame["width"],
        box["height"] / frame["height"],
    )
    x, y, w, h = actual
    ex, ey, ew, eh = expected
    errors = (abs(x - ex), abs(y - ey), abs(x + w - ex - ew), abs(y + h - ey - eh))
    # The smaller drawing area in the editor limits pointer precision.
    require(max(errors) < 0.015, f"标记偏移，期望 {expected}，实际 {actual}")
    return [round(value, 6) for value in actual]
