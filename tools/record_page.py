"""Optional Playwright/Chromium scroll recording. No server, login profile or page audio."""

import argparse
import base64
from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent

# Execute coordinates, never code from the JSON. Preserve real browser animation time.
SCROLL = r"""points => new Promise((resolve,reject)=>{
  const scroll=(y)=>window.scrollTo({top:y,left:0,behavior:'instant'})
  const duration=points.at(-1)[0]
  const trace=[]
  const start=performance.now()
  let segment=0
  const watchdog=setTimeout(()=>reject(new Error('滚动过程超时')),duration+10000)
  function step(){
    const t=Math.min(duration,performance.now()-start)
    while(segment+2<points.length && t>=points[segment+1][0]) segment++
    const [t0,y0]=points[segment], [t1,y1]=points[segment+1]
    const y=Math.round(y0+(y1-y0)*(t-t0)/(t1-t0))
    scroll(y)
    trace.push([+t.toFixed(2),y,scrollY])
    if(t<duration) requestAnimationFrame(step)
    else requestAnimationFrame(()=>requestAnimationFrame(()=>{
      clearTimeout(watchdog)
      resolve({trace,start:performance.timeOrigin+start,
        viewport:[innerWidth,innerHeight], dpr:devicePixelRatio, end_y:scrollY})
    }))
  }
  step()
})"""


def check(ok, message):
    if not ok:
        raise ValueError(message)


def get_browser(explicit):
    if explicit:
        check(Path(explicit).is_file(), "找不到指定的浏览器程序。")
        return str(Path(explicit).resolve())
    guesses = []
    if sys.platform == "win32":
        for folder in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            if folder in os.environ:
                guesses.extend(
                    Path(os.environ[folder]) / partial
                    for partial in (
                        "Google/Chrome/Application/chrome.exe",
                        "Microsoft/Edge/Application/msedge.exe",
                    )
                )
    elif sys.platform == "darwin":
        guesses.extend(
            Path(x)
            for x in (
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            )
        )
    for path in guesses:
        if path.is_file():
            return str(path)
    return next(
        (
            exe
            for name in ("google-chrome", "microsoft-edge", "chromium", "chromium-browser")
            if (exe := shutil.which(name))
        ),
        None,
    )


def read_plan(path):
    obj = json.loads(path.read_text(encoding="utf-8-sig"))
    check(isinstance(obj, dict) and set(obj) == {"points"}, "脚本仅接受 points 数组。")
    plan = obj["points"]
    check(isinstance(plan, list) and 2 <= len(plan) <= 2000, "请提供 2 到 2000 个滚动点。")
    last = -1
    for pt in plan:
        check(
            isinstance(pt, list) and len(pt) == 2 and all(type(x) is int for x in pt),
            "每个点应写为 [毫秒, 纵向像素]，两项均为整数。",
        )
        t, y = pt
        check(last < t <= 120000 and 0 <= y <= 30000000, "时间须递增且不超过 120 秒，滚动坐标不能为负。")
        last = t
    check(plan[0][0] == 0 and last >= 500, "首个时间点应为 0，最后一个至少 500 毫秒。")
    return plan


def parse_target(target):
    part = urlsplit(target)
    if part.scheme.lower() in ("https", "http"):
        check(
            part.hostname and not part.username and not part.password,
            "请使用不含登录信息的完整网页地址。",
        )
        return target, False
    path = Path(target).expanduser()
    check(
        path.is_file() and path.suffix.lower() in (".htm", ".html"),
        "请指定已有的本地 HTML 路径，或 http / https 网页地址。",
    )
    return path.resolve().as_uri(), True


@dataclass
class Capture:
    # Timestamps in Chromium's clock domain. Page.screencastFrame metadata uses Unix seconds.
    ms: float
    path: Path


def jpeg_size(source):
    # Check the size of every CDP surface before encoding. A compositor at a
    # different display scale must never be silently resized by FFmpeg.
    data = source.read_bytes()
    i = 2
    while i + 9 < len(data) and data[i] == 255:
        marker = data[i + 1]
        if marker in (192, 193, 194):
            return int.from_bytes(data[i + 7 : i + 9], "big"), int.from_bytes(data[i + 5 : i + 7], "big")
        if marker == 218:
            break
        i += 2 + int.from_bytes(data[i + 2 : i + 4], "big")
    raise ValueError("无法读取浏览器画面尺寸。")


def record(args, work, plan, width, height, scale):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ValueError("可选录制工具需要 Python 的 playwright 包，请参阅 docs/录制网页.md。") from exc
    address, local = parse_target(args.target)
    frames = []
    with sync_playwright() as w:
        browser = w.chromium.launch(
            executable_path=get_browser(args.browser),
            headless=True,
            args=[f"--force-device-scale-factor={scale}"],
        )
        try:
            context = browser.new_context(
                viewport={"width": width, "height": height},
                device_scale_factor=scale,
                offline=local or args.offline,
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
                accept_downloads=False,
                service_workers="block",
                permissions=[],
            )
            page = context.new_page()
            page.set_default_timeout(30000)
            reply = page.goto(address, wait_until="load")
            check(reply is None or reply.ok, "网页返回错误，请检查访问权限与地址。")
            page.evaluate('y=>scrollTo({top:y,left:0,behavior:"instant"})', plan[0][1])
            page.evaluate(
                "()=>Promise.race([document.fonts.ready.then(()=>true),new Promise(r=>setTimeout(r,5000))])"
            )
            if args.settle_ms:
                page.wait_for_timeout(args.settle_ms)
            client = context.new_cdp_session(page)

            def save(frame):
                client.send("Page.screencastFrameAck", {"sessionId": frame["sessionId"]})
                stamp = frame["metadata"].get("timestamp")
                if stamp is None:
                    return
                f = work / f"image-{len(frames):06d}.jpg"
                f.write_bytes(base64.b64decode(frame["data"]))
                frames.append(Capture(stamp * 1000, f))

            client.on("Page.screencastFrame", save)
            client.send("Page.startScreencast", {"format": "jpeg", "quality": 96, "everyNthFrame": 1})
            try:
                # A newly attached stream may wait for a repaint on a still page.
                first = work / "first.jpg"
                page.screenshot(path=first, type="jpeg", quality=96, scale="device")
                info = page.evaluate(SCROLL, plan)
            finally:
                client.send("Page.stopScreencast")
            check(
                info["viewport"] == [width, height] and info["dpr"] == scale,
                "浏览器实际视口与请求不一致。",
            )
            check(len(frames) > 0, "未收到浏览器画面。请使用近期 Chrome 或 Edge。")
            start = info.pop("start")
            for f in frames:
                f.ms -= start
            frames.sort(key=lambda f: f.ms)
            check(min(abs(f.ms) for f in frames) < plan[-1][0] + 2000, "无法确认录制时间戳。")
            frames.insert(0, Capture(min(-1, frames[0].ms - 1), first))
            info.update(
                browser=browser.version,
                source="本地 HTML" if local else "网页",
                offline=local or args.offline,
                recorded_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            )
            return frames, info
        finally:
            browser.close()


def encode(work, frames, seconds, fps, dimensions):
    scratch = work / "capture.mp4"
    times = [f.ms for f in frames]
    total = math.ceil(seconds * fps - 1e-9)
    sequence = [max(0, bisect_right(times, i * 1000 / fps) - 1) for i in range(total)]
    sizes = sorted({jpeg_size(frames[i].path) for i in set(sequence)})
    check(sizes == [tuple(dimensions)], f"浏览器采集尺寸 {sizes} 与目标 {dimensions} 不符，已停止。")
    with (work / "ffmpeg.log").open("wb") as log:
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-n",
            "-f",
            "image2pipe",
            "-c:v",
            "mjpeg",
            "-framerate",
            str(fps),
            "-i",
            "pipe:0",
            "-an",
            "-c:v",
            "libx264",
            "-threads",
            "4",
            "-crf",
            "15",
            "-preset",
            "veryfast",
            # CDP JPEG uses full-range YCbCr. Explicit conversion avoids crushed blacks and
            # clipped whites in decoders that expect limited-range H.264.
            "-vf",
            "scale=in_range=pc:out_range=tv:in_color_matrix=bt601:out_color_matrix=bt601,format=yuv420p",
            "-color_range",
            "tv",
            "-colorspace",
            "smpte170m",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(scratch),
        ]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=log) as process:
            try:
                previous = -1
                for i in sequence:
                    if previous != i:
                        jpg = frames[i].path.read_bytes()
                    process.stdin.write(jpg)
                    previous = i
            except BrokenPipeError:
                pass
            finally:
                try:
                    process.stdin.close()
                except BrokenPipeError:
                    pass
            result = process.wait()
    check(
        result == 0,
        "FFmpeg 编码失败，请确认支持 libx264。\n"
        + (work / "ffmpeg.log").read_text(encoding="utf-8", errors="replace")[:1200],
    )
    raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name,width,height,nb_frames,duration,color_range,color_space,pix_fmt",
            "-of",
            "json",
            str(scratch),
        ]
    )
    streams = json.loads(raw)["streams"]
    check(len(streams) == 1, "预期只有视频轨。")
    video = streams[0]
    check(
        video["codec_name"] == "h264"
        and int(video["nb_frames"]) == total
        and [video["width"], video["height"]] == dimensions,
        f"视频编码或尺寸与请求不符。实际结果 {video}",
    )
    stream_info = {
        "video": video,
        "fps": fps,
        "browser_frames": len(frames) - 1,
        "capture_sizes": sizes,
        "frames_used": len(set(sequence)),
        "source_times_ms": [round(times[i], 2) for i in sequence],
    }
    return scratch, stream_info


def main(args):
    match = re.fullmatch(r"(\d+)[xX×](\d+)", args.viewport)
    check(match, "视口格式应为 宽x高，如 1366x768。")
    width, height = map(int, match.groups())
    scale = 2 if width % 2 or height % 2 else 1
    check(
        min(width, height) >= 100
        and max(width, height) * scale <= 4096
        and width * height * scale * scale <= 8388608,
        "视口超出范围。最短边至少 100 CSS 像素，编码长边不超过 4096 像素。",
    )
    check(
        1 <= args.fps <= 60 and 0 <= args.settle_ms <= 30000,
        "帧率应为 1 至 60，预等待应为 0 至 30000 毫秒。",
    )
    plan = read_plan(args.script)
    dst = args.output.resolve()
    check(dst.suffix.lower() == ".mp4", "输出文件名应以 .mp4 结尾。")
    notes = dst.with_suffix(".scroll.json")
    check(not dst.exists() and not notes.exists(), "目标视频或同名滚动记录已存在，请另取文件名。")
    check(
        shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "需要 PATH 中的 FFmpeg 和 FFprobe，详见 docs/录制网页.md。",
    )
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ml-cast-", dir=dst.parent) as stage:
        work = Path(stage)
        frames, info = record(args, work, plan, width, height, scale)
        info.update(points=plan, settle_ms=args.settle_ms)
        errors = [abs(y - actual) for t, y, actual in info["trace"]]
        info["max_scroll_error_px"] = max(errors)
        warnings = info["warnings"] = []
        if max(errors) > 2:
            warnings.append("页面未到达部分指定位置，可能滚动越界、自动吸附或使用了内部滚动容器。")
        if len({p[2] for p in info["trace"]}) > 1:
            check(len(frames) > 1, "页面已经滚动，但只收到一幅画面。请更换浏览器再试。")
        raw, video = encode(work, frames, plan[-1][0] / 1000, args.fps, [width * scale, height * scale])
        info.update(video)
        if info["frames_used"] < 2:
            warnings.append("成片只用到一幅画面，请检查网页内容和滚动范围。")
        with dst.open("xb") as f, raw.open("rb") as source:
            shutil.copyfileobj(source, f)
        with notes.open("x", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, indent=2)
        print(
            f"已保存 {dst.name} 和 {notes.name}。编码帧数 {video['video']['nb_frames']}，实际使用 {video['frames_used']} 幅浏览器画面。"
        )
        for message in warnings:
            print("提示　" + message, file=sys.stderr)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(
        description="按固定视口与页面滚动时间表，用全新浏览器会话将可访问网页录成无声 H.264 MP4。"
    )
    ap.add_argument("target", help="本地 HTML 文件路径或已获准录制的 http(s) 地址")
    ap.add_argument(
        "--output", type=Path, required=True, help="新 MP4 文件路径，同目录生成 .scroll.json"
    )
    ap.add_argument("--viewport", default="1366x768", help="CSS 视口，默认为 1366x768")
    ap.add_argument(
        "--script", type=Path, default=HERE / "scroll.json", help="含 points 的本地 JSON 文件"
    )
    ap.add_argument("--fps", type=int, default=24, help="输出帧率，默认 24")
    ap.add_argument("--settle-ms", type=int, default=600, help="加载结束后预等待毫秒数")
    ap.add_argument(
        "--browser", default=os.environ.get("BROWSER_PATH"), help="Chrome 或 Edge 可执行文件路径"
    )
    ap.add_argument("--offline", action="store_true", help="阻止浏览器联网，本地 HTML 强制开启")
    try:
        main(ap.parse_args())
    except KeyboardInterrupt:
        sys.exit("已停止录制。")
    except Exception as e:
        sys.exit("录制未完成。" + str(e))
