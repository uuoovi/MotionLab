"""Vertical H.264 test from the original portrait study. The files are not hardware captures."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from PIL import Image
from playwright.sync_api import expect, sync_playwright
from checks.ui import Workbench, bounds
from checks.measure import require, compare_stills, difference

SIZE = (1080, 1920)
RECT = (0.064, 0.254, 0.75, 0.126)
TEXT = ("竖屏两侧的 Forms 均完整可见。", "保持标题可见。", "保留左右边距。", "对齐后检查框内文字。")


def fixture(app, root, data):
    a, b = [root / f"手机 {label}.mp4" for label in ["参考", "开发"]]

    def encode(*params):
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-n", *params], check=True
        )

    encode(
        "-i",
        app / "samples/portrait.mp4",
        "-vf",
        "scale=1080:1920:flags=lanczos,fps=60000/1001",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "veryfast",
        "-threads",
        "3",
        "-crf",
        "16",
        "-g",
        "120",
        "-bf",
        "3",
        "-video_track_timescale",
        "60000",
        "-movflags",
        "+faststart",
        a,
    )
    encode(
        "-itsoffset",
        "0.5",
        "-i",
        a,
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=48000:cl=stereo:d=4",
        "-map",
        "0:v:0",
        "-map",
        "1:a",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        b,
    )
    for path, first in zip([a, b], [0, 0.5]):
        meta = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_name,pix_fmt,width,height,duration,start_time,time_base,nb_frames,avg_frame_rate,has_b_frames,color_space,color_range:format=duration",
                    "-of",
                    "json",
                    path,
                ]
            )
        )
        video = meta["streams"][0]
        require(
            tuple(video[k] for k in ["width", "height"]) == SIZE and video["codec_name"] == "h264",
            "竖屏尺寸或编码有误",
        )
        require(
            float(video["start_time"]) == first
            and video["avg_frame_rate"] == "60000/1001"
            and int(video["nb_frames"]) == 180,
            "时间轴或帧数有误",
        )
        require(video["has_b_frames"] > 0, "应包含重排序画面")
        meta["sha256"] = sha256(path.read_bytes()).hexdigest()
        data["inputs"][path.name] = meta
    return [a, b]


def run(app, out):
    out.mkdir(parents=True, exist_ok=True)
    data = {"passed": False, "inputs": {}, "evidence": [], "errors": [], "external": [], "seeks": []}
    with tempfile.TemporaryDirectory(prefix="ml-phone-") as temp, sync_playwright() as pw:
        sources = fixture(app, Path(temp), data)
        browser = pw.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH") or shutil.which("chromium")
        )
        data["browser"] = browser.version
        ctx = browser.new_context(
            offline=True, accept_downloads=True, viewport={"width": 1366, "height": 768}
        )
        ctx.set_default_timeout(15000)
        ctx.on("weberror", lambda e: data["errors"].append(str(e.error)))
        ctx.on(
            "request",
            lambda r: data["external"].append(r.url) if r.url.startswith(("http:", "https:")) else None,
        )
        page = ctx.new_page()
        ui = Workbench(page, app / "index.html", {}, out, data)
        node, click = ui.node, ui.click

        def verify(t):
            ui.clocks(t, round(t + 0.5, 3))
            pts = [
                node("video-" + k).evaluate(
                    "v=>{const f=new VideoFrame(v);try{return f.timestamp}finally{f.close()}}"
                )
                for k in "ab"
            ]
            n = round(t * 1000) * 60 // 1001
            needed = n * 1001 * 1000000 / 60000
            require(
                abs(pts[0] - needed) <= 2 and abs(pts[1] - needed - 500000) <= 2,
                f"帧起点不符 {pts} {needed}",
            )
            for k in "ab":
                bounds(node("frame-" + k), 9 / 16)
            data["seeks"].append(dict(a=t, b=round(t + 0.5, 3), pts_us=pts, index=n))

        try:
            page.goto(ui.app.as_uri())
            with page.expect_file_chooser() as chooser:
                click("choose")
            chooser.value.set_files(sources)
            ui.clocks(0, 0.5)
            ui.align(0, 0.5)
            for t in [0, 1.999, 2.013, 0.065, 2.957, 3.002, 0.861]:
                ui.set_time("a", t)
                verify(t)
            click("unlink")
            ui.set_time("a", 2.122)
            ui.set_time("b", 2.631)
            expect(node("align-starts")).to_contain_text("+0.500")
            click("align-starts")
            verify(2.119)
            original = ui.raw()
            compare_stills(*original, "同源竖屏运动画面")
            require(original[0].size == SIZE, "只截取了预览尺寸")
            # This untagged HD clip illustrates a decoder difference. Keep the
            # default conversion and also compare using the observed matrix.
            space = data["browser_color_space"] = node("video-a").evaluate(
                "v=>{const f=new VideoFrame(v);try{return f.colorSpace.toJSON()}finally{f.close()}}"
            )
            matrix = {
                "bt709": "bt709",
                "smpte170m": "bt601",
                "bt470bg": "bt601",
                "bt2020-ncl": "bt2020",
            }[space["matrix"]]
            in_range = "pc" if space["fullRange"] else "tv"

            def rgb_mae(extra):
                reference = subprocess.check_output(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-nostdin",
                        "-i",
                        sources[0],
                        "-vf",
                        "select=eq(n\\,127)" + extra,
                        "-frames:v",
                        "1",
                        "-pix_fmt",
                        "rgb24",
                        "-f",
                        "rawvideo",
                        "-",
                    ]
                )
                return float(difference(original[0], Image.frombytes("RGB", SIZE, reference)).mean())

            data["ffmpeg_default_mae"] = rgb_mae("")
            data["ffmpeg_mae"] = rgb_mae(
                f",scale=in_color_matrix={matrix}:in_range={in_range}:out_range=pc:flags=accurate_rnd+full_chroma_int"
            )
            require(data["ffmpeg_mae"] < 2, "与独立解码第 127 帧差异过大")
            click("heat")
            expect(node("mae")).to_have_text("0.000")
            expect(node("compare-size")).to_have_text("1080 × 1920")
            ui.snap("phone-heat")
            data["box"] = ui.annotate(TEXT, RECT, 9 / 16)
            node("kind").select_option("check")
            ui.save()
            page.set_viewport_size({"width": 1920, "height": 1080})
            data["box_large"] = ui.live_region(RECT, 9 / 16)
            ui.snap("phone-review")
            data["report"] = ui.report("phone", [(original, RECT, TEXT, (2.119, 2.619))])
            ui.set_time("b", 3.8, wait=False)
            for k in "ab":
                expect(node("missing-" + k)).to_be_visible()
                expect(node("picture-" + k)).not_to_be_visible()
            expect(node("mark")).to_be_disabled()
            expect(node("heat")).to_be_disabled()
            ui.snap("audio-only")
            ui.jump(1)
            verify(2.119)
            for pre, post in zip(original, ui.raw()):
                compare_stills(pre, post, "从音轨区域回看竖屏")
            require(not data["errors"] and not data["external"], str(data))
            data["passed"] = True
        except Exception:
            ui.snap("phone-failure")
            raise
        finally:
            browser.close()
            (out / "phone.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(
                "phone passed",
                data["passed"],
                "PTS samples",
                len(data["seeks"]),
                "MAE",
                data.get("ffmpeg_mae"),
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, default=Path("test-results/phone"))
    args = parser.parse_args()
    run(args.app.resolve(), args.out.resolve())
