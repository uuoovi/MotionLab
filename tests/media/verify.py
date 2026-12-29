"""Independently check all decoded frames of the three Soft Forms test videos."""

import argparse
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from PIL import Image, ImageChops, ImageStat
from read_frame import read_frame

HERE = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise ValueError(message)


def probe(path, width, height, count):
    output = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)]
    )
    streams = json.loads(output)["streams"]
    require(len(streams) == 1, f"{path.name}: expected only a video stream")
    stream = streams[0]
    require(
        stream["codec_name"] == "h264" and stream["pix_fmt"] == "yuv420p",
        f"{path.name}: unexpected codec or pixel format",
    )
    require((stream["width"], stream["height"]) == (width, height), f"{path.name}: wrong dimensions")
    require(
        Fraction(stream["avg_frame_rate"]) == 24
        and Fraction(stream["duration"]) == Fraction(count, 24)
        and int(stream["nb_frames"]) == count,
        f"{path.name}: timing mismatch",
    )
    return {
        "sha256": sha256(path.read_bytes()).hexdigest(),
        "codec": "H.264 " + stream["profile"],
        "pixel_format": stream["pix_fmt"],
        "size": [width, height],
        "frames": count,
        "duration": float(stream["duration"]),
        "fps": 24,
    }


def frames(path, width, height, count):
    with subprocess.Popen(
        [
            "ffmpeg",
            "-v",
            "error",
            "-threads",
            "2",
            "-i",
            str(path),
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "pipe:1",
        ],
        stdout=subprocess.PIPE,
    ) as child:
        size = width * height * 3
        for i in range(count):
            data = child.stdout.read(size)
            require(len(data) == size, f"{path.name}: short frame {i}")
            yield Image.frombytes("RGB", (width, height), data)
        require(child.stdout.read(1) == b"", f"{path.name}: extra frames")
    require(child.returncode == 0, f"{path.name}: decoder exited with {child.returncode}")


def compare(samples, sheet):
    answer = json.loads((HERE / "ground_truth.json").read_text(encoding="utf-8"))
    require(
        (answer["fps"], answer["offset"], answer["interval"]) == (24, 0.5, [4, 5]),
        "Fixture recipe has incorrect timing",
    )
    x, y, w, h = answer["rect"]
    rect = (x, y, x + w, y + h)
    result = {
        "files": {
            "A.mp4": probe(samples / "A.mp4", 640, 360, 192),
            "B.mp4": probe(samples / "B.mp4", 640, 360, 204),
            "portrait.mp4": probe(samples / "portrait.mp4", 360, 640, 72),
        }
    }
    n_portrait = 0
    for n_portrait, _ in enumerate(frames(samples / "portrait.mp4", 360, 640, 72), 1):
        pass
    require(n_portrait == 72, "Portrait video is incomplete")
    a_stream = frames(samples / "A.mp4", 640, 360, 192)
    b_stream = frames(samples / "B.mp4", 640, 360, 204)
    for i in range(-12, 0):
        require(read_frame(next(b_stream)) == i, f"B lead-in {i}: incorrect visible code")
    rows = (0, 84, 108, 120)
    contact = Image.new("RGB", (1288, 1464), "#202024") if sheet else None
    inside, outside, changed = [], [], []
    motion = []
    last = None
    for i, (a, b) in enumerate(zip(a_stream, b_stream, strict=True)):
        require(read_frame(a) == read_frame(b) == i, f"Unaligned frame codes at A[{i}]")
        # Test real movement in the sculpture, excluding the progress bar and frame counter.
        current = a.crop((310, 20, 620, 312))
        if last is not None:
            motion.append(sum(ImageStat.Stat(ImageChops.difference(last, current)).mean) / 3)
        last = current
        delta = ImageChops.difference(a, b)
        if delta.getbbox():
            changed.append(i)
        total = sum(ImageStat.Stat(delta).sum)
        local = sum(ImageStat.Stat(delta.crop(rect)).sum)
        inside.append(local / (w * h * 3))
        outside.append((total - local) / ((640 * 360 - w * h) * 3))
        if contact is not None and i in rows:
            y0 = rows.index(i) * 368
            contact.paste(a, (0, y0))
            contact.paste(b, (648, y0))
    require(len(inside) == 192, "Missing A/B frame pairs")
    require(changed == list(range(96, 120)), "Changed interval differs from [96, 120)")
    require(min(motion) > 0, "The sculpture froze between successive frames")
    require(min(inside[96:120]) > max(outside), "Mask does not stand out from background")
    require(inside[108] > inside[84], "Mask does not respond to the prescribed event")
    result["alignment"] = {
        "verified_frame_codes": 396,
        "b_minus_a_frames": 12,
        "b_minus_a_seconds": 0.5,
        "identical_decoded_pairs": 192 - len(changed),
        "changed_a_frames_inclusive": [min(changed), max(changed)],
        "min_sculpture_motion_mae_between_adjacent_frames": round(min(motion), 6),
    }
    result["rgb_mae_0_to_255"] = {
        "rect_xywh": answer["rect"],
        "inside_at_a_4.5_b_5.0": round(inside[108], 6),
        "outside_at_a_4.5_b_5.0": round(outside[108], 6),
        "inside_at_a_3.5_b_4.0": round(inside[84], 6),
        "max_outside_all_pairs": round(max(outside), 6),
    }
    if sheet:
        contact.save(sheet)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=Path, default=HERE.parents[1] / "samples")
    parser.add_argument("--sheet", type=Path, help="Optional contact sheet PNG")
    parser.add_argument("--json", type=Path, help="Optional JSON result")
    args = parser.parse_args()
    text = json.dumps(compare(args.samples, args.sheet), indent=2)
    print(text)
    if args.json:
        args.json.write_text(text + "\n", encoding="utf-8")
