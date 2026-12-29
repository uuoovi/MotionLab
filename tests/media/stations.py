"""Recreate two page recordings with different scroll speeds for the realignment test.

This is a deterministic sequence of browser renders, not a performance trace.
Each video has its own actual scroll positions, time codes and frame labels.
"""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
COUNT = {"A": 150, "B": 162}
ANCHORS = {
    "A": [(0, 0), (40, 620), (100, 1240), (146, 1860)],
    "B": [(0, 0), (14, 0), (54, 620), (125, 1240), (154, 1860)],
}


def path(folder, role):
    return folder / f"三站夜航 {role}.mp4"


def scroll(side, n):
    return round(np.interp(n, *zip(*ANCHORS[side])))


def read_code(image):
    """The bottom right eight cells encode the displayed index, LSB first."""
    pixels = np.asarray(image)
    if image.size != (1366, 768):
        raise ValueError("底图尺寸与三站夜航不符。")
    return sum(
        (1 << i) if pixels[720:736, 972 + i * 40 : 988 + i * 40, :3].mean() > 127 else 0
        for i in range(8)
    )


def verify(folder):
    results = {}
    for side, length in COUNT.items():
        source = path(folder, side)
        cmd = [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_name,r_frame_rate,width,height,nb_frames,duration",
            "-of",
            "json",
            str(source),
        ]
        info = json.loads(subprocess.check_output(cmd))["streams"][0]
        if (
            info["codec_name"],
            info["r_frame_rate"],
            info["width"],
            info["height"],
            int(info["nb_frames"]),
        ) != ("h264", "25/1", 1366, 768, length):
            raise ValueError(f"{source.name} 编码、尺寸或帧数异常。")
        raw = subprocess.check_output(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(source),
                "-vf",
                "crop=320:40:960:708,format=gray",
                "-f",
                "rawvideo",
                "-",
            ]
        )
        arr = np.frombuffer(raw, dtype=np.uint8).reshape((-1, 40, 320))
        codes = [
            sum(
                (1 << i) if frame[10:30, i * 40 + 10 : i * 40 + 30].mean() > 127 else 0 for i in range(8)
            )
            for frame in arr
        ]
        if codes != list(range(length)):
            raise ValueError(f"{source.name} 画面编号与帧时间不一致。")
        info["frame_codes_verified"] = len(codes)
        info["sha256"] = sha256(source.read_bytes()).hexdigest()
        results[source.name] = info
    return results


def generate(out, executable):
    out.mkdir(parents=True, exist_ok=True)
    if any(path(out, k).exists() for k in COUNT):
        raise FileExistsError("请指定新的输出目录。")
    with tempfile.TemporaryDirectory(prefix="stations-", dir=out) as tmp, sync_playwright() as pw:
        folder = Path(tmp)
        browser = pw.chromium.launch(executable_path=executable, headless=True)
        print("Browser", browser.version, flush=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768}, offline=True)
        page.goto((HERE / "stations.html").as_uri())
        for side, length in COUNT.items():
            frames = []
            cmd = [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-threads",
                "2",
                "-framerate",
                "25",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "-i",
                "-",
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                "-threads",
                "4",
                "-g",
                "50",
                "-crf",
                "17",
                "-n",
                str(path(folder, side)),
            ]
            with subprocess.Popen(cmd, stdin=subprocess.PIPE) as ff:
                for n in range(length):
                    y = scroll(side, n)
                    actual = page.evaluate("([s,n,y])=>frame(s,n,y)", [side, n, y])
                    if actual != y:
                        raise ValueError("滚动位置不符。")
                    ff.stdin.write(page.screenshot(type="jpeg", quality=95))
                    frames.append({"frame": n, "time": n / 25, "y": actual})
            if ff.returncode:
                raise ValueError("FFmpeg 编码失败。")
            (folder / (side + ".json")).write_text(json.dumps(frames, indent=2), encoding="utf-8")
        browser.close()
        verified = verify(folder)
        for file in folder.iterdir():
            with file.open("rb") as source, (out / file.name).open("xb") as dest:
                shutil.copyfileobj(source, dest)
        return verified


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="生成到新的目录。省略则仅核验随包的两段视频。")
    parser.add_argument("--browser", default=os.environ.get("BROWSER_PATH") or shutil.which("chromium"))
    args = parser.parse_args()
    facts = (
        generate(args.out.resolve(), args.browser)
        if args.out
        else verify(HERE.parents[1] / "samples/三站夜航")
    )
    print(json.dumps(facts, ensure_ascii=False, indent=2))
