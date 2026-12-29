"""Optional six-minute, high-DPI project round trip. Allow 600 MiB temporary space.

Each clip uses 45 concatenated encodes of the same original 8-second motion.
Check absolute timestamps as well as the repeated printed region. The source
files include a long GOP, B-pictures and a 0.500 s video track start offset.
"""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from playwright.sync_api import sync_playwright, expect

from checks.measure import require, compare_stills, decode_png, PATCH
from checks.ui import Workbench, clock
from media.read_frame import read_frame


def fixture(app, root):
    def encode(*args):
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-n", *map(str, args)], check=True)

    clip = root / "循环源.mp4"
    a, b = [root / f"{k} 6 分钟.mp4" for k in ["参考", "开发"]]
    encode(
        "-i",
        app / "samples/A.mp4",
        "-vf",
        "scale=1920:1080:flags=lanczos",
        "-c:v",
        "libx264",
        "-crf",
        17,
        "-preset",
        "veryfast",
        "-x264-params",
        "scenecut=0:keyint=192:min-keyint=192:bframes=3",
        "-pix_fmt",
        "yuv420p",
        "-threads",
        3,
        "-video_track_timescale",
        24000,
        clip,
    )
    common = "-map 0:v -c copy -movflags +faststart -video_track_timescale 24000".split()
    encode("-stream_loop", 44, "-i", clip, *common, a)
    encode("-itsoffset", "0.500", "-i", a, *common, b)
    return a, b


def file_info(path, start):
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "stream=codec_name,r_frame_rate,width,height,duration,nb_frames,start_time,has_b_frames",
        "-of",
        "json",
        str(path),
    ]
    result = json.loads(subprocess.check_output(cmd))["streams"][0]
    require(
        (
            result["codec_name"],
            result["r_frame_rate"],
            result["width"],
            result["height"],
            int(result["nb_frames"]),
        )
        == ("h264", "24/1", 1920, 1080, 8640),
        "长片编码信息有误",
    )
    require(
        float(result["start_time"]) == start and float(result["duration"]) == 360, "起点或长度不正确"
    )
    result["bytes"] = path.stat().st_size
    require(result["bytes"] > 50 * 1024 * 1024, "没有覆盖大文件分块处理")
    return result


def run(app, out, root):
    a, b = fixture(app, root)
    data = {
        "browser": None,
        "passed": False,
        "requests": [],
        "errors": [],
        "evidence": [],
        "files": [file_info(a, 0), file_info(b, 0.5)],
        "checks": [],
        "issues": [],
    }
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("BROWSER_PATH") or shutil.which("chromium")
        )
        data["browser"] = browser.version
        ctx = browser.new_context(
            offline=True,
            viewport={"width": 1366, "height": 768},
            device_scale_factor=1.25,
            accept_downloads=True,
        )
        ctx.set_default_timeout(40000)
        ctx.on("weberror", lambda e: data["errors"].append(str(e.error)))
        ctx.on(
            "request",
            lambda r: data["requests"].append(r.url) if r.url.startswith(("http:", "https:")) else None,
        )
        ui = Workbench(ctx.new_page(), app / "index.html", {}, out, data)
        node, click = ui.node, ui.click

        def load(button, source):
            with ui.page.expect_file_chooser() as f:
                click(button)
            f.value.set_files(source)

        def check(t):
            ui.clocks(t, t + 0.5)
            index = int(round(t * 1000) * 24 // 1000)
            stamps = []
            for k, shift in zip("ab", (0, 0.5)):
                stamp = node("video-" + k).evaluate("""video=>{
                    const f=new VideoFrame(video);
                    try{return f.timestamp}finally{f.close()}
                }""")
                require(abs(stamp - (index / 24 + shift) * 1e6) < 2, f"{t} 的 {k} 时间戳有误 {stamp}")
                stamps.append(stamp)
            pair = ui.raw()
            compare_stills(*pair, "长 GOP 校准后")
            number = read_frame(pair[0].resize((640, 360)))
            require(number == index % 192, "实际画面编号和时间不符")
            data["checks"].append(
                {"time_a": t, "pts_us": stamps, "absolute_index": index, "visible_number": number}
            )
            return pair

        def download(button, dest):
            with ui.page.expect_download() as d:
                click(button)
            d.value.save_as(dest)
            return dest.stat().st_size

        try:
            ui.page.goto(ui.app.as_uri())
            start = time.perf_counter()
            load("choose", [a, b])
            ui.clocks(0, 0.5)
            data["loaded_s"] = round(time.perf_counter() - start, 3)
            click("align")
            check(0)
            ui.snap("imported")
            for value in ["05:59.999", "1:02.001", "0:03:59.957", "15.750", "05:59.960"]:
                t = clock(value) if ":" in value else float(value)
                ui.set_time("a", value, wait=False)
                check(round(t, 3))
            click("curve")
            expect(node("curve-status")).to_contain_text("已采样", timeout=180000)
            data["curve"] = node("curve-status").inner_text()
            require(data["curve"] == "已采样 81 点", data["curve"])
            expect(node("curve-peak")).to_be_disabled()
            ui.snap("curve-81")
            node("curve-graph").press("Home")
            check(0)
            click("curve-close")
            moments = [
                0.375,
                59.875,
                60.001,
                107.250,
                120.5,
                150.875,
                179.999,
                218.625,
                277.5,
                300.25,
                350.875,
                359.999,
            ]
            for i, t in enumerate(moments):
                if i in (3, 9):
                    ui.page.set_viewport_size(
                        {"width": 1920, "height": 1080} if i == 3 else {"width": 1093, "height": 615}
                    )
                ui.set_time("a", t)
                pair = check(t)
                click("heat")
                expect(node("mae")).to_be_visible()
                require(float(node("mae").inner_text()) == 0, "同片时间偏移后出现伪差异")
                text = (
                    f"长片对照记录 {i + 1}，标题 Forms 两侧一致。",
                    "保持标题完整。",
                    "保留标题位置。",
                    f"检查 A {t:.3f} 秒与 B {t + 0.5:.3f} 秒。",
                )
                ui.annotate(text)
                node("kind").select_option("check")
                ui.save()
                data["issues"].append({"time": t, "pixels": sha256(pair[0].tobytes()).hexdigest()})
            ui.page.set_viewport_size({"width": 1366, "height": 768})
            expect(node("count")).to_have_text(str(len(moments)))
            ui.jump(1)
            check(moments[0])
            ui.live_region()
            ui.snap("twelve-records")
            saved = root / "12 项对照.motionlab.json"
            start = time.perf_counter()
            data["project_size"] = download("save-project", saved)
            data["saved_s"] = round(time.perf_counter() - start, 3)
            project = json.loads(saved.read_text(encoding="utf-8"))
            for issue, expected in zip(project["issues"], data["issues"], strict=True):
                for side in "ab":
                    require(
                        sha256(decode_png(issue[side]["image"]).tobytes()).hexdigest()
                        == expected["pixels"],
                        "项目图片和工作台不一致",
                    )
            ui.page.close()
            ui.page = ctx.new_page()
            ui.page.goto(ui.app.as_uri())
            start = time.perf_counter()
            load("open-project", saved)
            expect(node("bind-panel")).to_be_visible()
            load("bind-videos", [b.rename(root / "开发 另存.mp4"), a.rename(root / "参考 另存.mp4")])
            click("project-resume")
            expect(node("project-dialog")).not_to_be_visible()
            ui.ready()
            data["rebound_s"] = round(time.perf_counter() - start, 3)
            ui.snap("rebound")
            for issue in [12, 8, 4, 1]:
                ui.jump(issue)
                current = check(moments[issue - 1])
                require(
                    sha256(current[1].tobytes()).hexdigest() == data["issues"][issue - 1]["pixels"],
                    "重绑后画面不一致",
                )
                ui.live_region(PATCH)
            click("export")
            report = root / "十二项离线.html"
            data["report_size"] = download("download", report)
            ui.page.close()
            review = browser.new_page(
                offline=True, java_script_enabled=False, viewport={"width": 1366, "height": 768}
            )
            review.goto(report.as_uri())
            expect(review.locator("article")).to_have_count(12)
            for i, item in enumerate(data["issues"], 1):
                entry = review.locator(f'article[data-id="{i}"]')
                expect(entry.locator(".region")).to_be_visible()
                expect(entry.locator("img")).to_have_count(2)
                expect(entry).to_contain_text(f"长片对照记录 {i}，")
                for img in entry.locator("img").all():
                    require(
                        sha256(decode_png(img.get_attribute("src")).tobytes()).hexdigest()
                        == item["pixels"],
                        "离线报告图像有误",
                    )
            review.locator('article[data-id="12"]').scroll_into_view_if_needed()
            ui.page = review
            ui.snap("offline-last")
            require(not data["requests"] and not data["errors"], "应用外发请求或浏览器异常")
            data["passed"] = True
        except Exception:
            if not ui.page.is_closed():
                ui.snap("failure")
            raise
        finally:
            browser.close()
            (out / "session.json").write_text(
                json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
            )
    print("Six-minute session passed.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="长录屏 ", dir=out) as tmp:
        run(args.app.resolve(), out, Path(tmp))
