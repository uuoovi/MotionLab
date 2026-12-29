"""Test time ranges against independent FFprobe timestamps and FFmpeg picture codes.

The main test makes seven derivatives in a fresh temporary directory. An optional
MediaRecorder check uses actual browser captureStream and the same reader.
"""

import argparse
import base64
from bisect import bisect_right
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np
from playwright.sync_api import expect, sync_playwright

from checks.ui import Workbench
from checks.measure import compare_stills, decode_png, require
from media.stations import path, read_code

TIMES = [
    0,
    0.005,
    0.030,
    0.100,
    0.145,
    0.175,
    0.300,
    0.369,
    0.370,
    0.401,
    0.425,
    0.530,
    0.857,
    0.950,
    1.613,
    1.937,
    2.025,
    2.150,
    2.675,
    2.960,
    3.123,
    3.331,
    3.901,
    4.01,
    4.304,
    4.927,
    5.225,
    5.998,
    6.112,
    6.369,
]
CAPTURE_TIMES = [0.110, 1.60, 2.16, 3.5, 4.5, 5.75]


def generate(a, dest):
    source = ["-i", str(a)]
    copy = ["-c", "copy"]
    trim = ["-ss", "0.370"]
    until = ["-t", "4.3"]
    vfr = ["-vf", "select='if(lte(t,0.16),1,if(lte(t,3.32),not(mod(n,28)),1))'", "-fps_mode", "vfr"]
    mp4 = "-c:v libx264 -pix_fmt yuv420p -preset veryfast -bf 3 -threads 2 -crf 18".split()
    webm = "-c:v libvpx-vp9 -speed 8 -deadline realtime -threads 2 -crf 17 -b:v 0 -f webm".split()
    delayed = ["-itsoffset", "0.370", *source]
    sound = "-f lavfi -i anullsrc=cl=mono:r=48000:d=8 -map 0:v -map 1:a -c:v copy -c:a aac".split()
    files = {
        "trim-early.mp4": trim + source + until + copy,
        "trim-late.mp4": source + trim + until + copy,
        "vfr.mp4": source + vfr + mp4,
        "stream.webm": source + vfr + webm,
        "fractional.mp4": source + ["-vf", "setpts=PTS*1001/1200", "-r", "30000/1001"] + mp4,
        "delayed.mp4": delayed + copy,
        "long-audio.mp4": delayed + sound,
    }
    for name, args in files.items():
        target = dest / name
        cmd = ["ffmpeg", "-v", "error", "-nostdin", "-n", *args]
        if name.endswith(".webm"):
            # A non-seekable output prevents muxing duration into the header.
            target.write_bytes(subprocess.check_output(cmd + ["pipe:1"]))
        else:
            subprocess.run(cmd + [str(target)], check=True)
        yield target


def probe(source):
    rows = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "frame=best_effort_timestamp_time,pkt_duration_time,duration_time",
                "-of",
                "json",
                str(source),
            ]
        )
    )["frames"]
    pts = [float(row["best_effort_timestamp_time"]) for row in rows]
    last = rows[-1]
    duration = last.get("duration_time", last.get("pkt_duration_time"))
    end = pts[-1] + float(duration) if duration is not None else None
    # Only the byte stream for reading cell values needs a unique output index.
    # Keep duplicate input PTS in the independent FFprobe list above. Some real
    # captures contain consecutive pictures at the same millisecond.
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(source),
            "-vf",
            "crop=320:40:960:708,format=gray,settb=1/1000,setpts=N*40",
            "-enc_time_base",
            "filter",
            "-fps_mode",
            "passthrough",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    images = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 40, 320)
    codes = [
        sum((1 << i) if frame[10:30, i * 40 + 10 : i * 40 + 30].mean() > 127 else 0 for i in range(8))
        for frame in images
    ]
    require(len(codes) == len(pts) > 0, "独立解码的数量与帧时间不符")
    return pts, end, codes


def pick(ui, button, files):
    with ui.page.expect_file_chooser() as f:
        ui.click(button)
    f.value.set_files(files)


def state(ui):
    return ui.node("video-b").evaluate("""v=>{
        const frame=new VideoFrame(v);
        try{return {native_time:v.currentTime, native_duration:String(v.duration), timestamp:frame.timestamp/1e6}}
        finally{frame.close()}
    }""")


def repeated_resume(ui, a, b, result):
    ui.set_time("b", 3.510)
    pair = ui.raw()
    require([read_code(im) for im in pair] == [0, 97], "剪辑样片 3.510 秒未恢复第 97 帧")
    ui.click("mark")
    ui.node("observation").fill("B 第 97 帧记录于剪辑后的 3.510 秒。")
    ui.save()
    with ui.page.expect_download() as d:
        ui.click("save-project")
    saved = b.with_name("剪辑 重绑.motionlab.json")
    d.value.save_as(saved)
    issue = json.loads(saved.read_text(encoding="utf-8"))["issues"][0]
    compare_stills(pair[1], decode_png(issue["b"]["image"]), "剪辑报告")
    result["rebound"] = []
    for _ in range(4):
        ctx = ui.page.context
        ui.page.close()
        ui.page = ctx.new_page()
        ui.page.goto(ui.app.as_uri())
        pick(ui, "open-project", saved)
        expect(ui.node("bind-panel")).to_be_visible()
        pick(ui, "bind-videos", [b, a])
        ui.click("project-resume")
        expect(ui.node("project-dialog")).not_to_be_visible()
        ui.clocks(0, 3.510)
        for before, after in zip(pair, ui.raw()):
            compare_stills(before, after, "倒序重绑剪辑项目")
        result["rebound"].append(state(ui))
    ui.snap("trimmed-project")


def check_file(ctx, app, out, result, a, b, captured):
    pts, end, codes = probe(b)
    require(captured or end is not None, "无法独立确认测试片段末帧时长")
    data = result["files"][b.name] = {
        "first": pts[0],
        "last_pts": pts[-1],
        "end": end,
        "frames": len(pts),
        "sha256": sha256(b.read_bytes()).hexdigest(),
        "checks": [],
    }
    ui = Workbench(ctx.new_page(), app / "index.html", {}, out, result)
    try:
        ui.page.goto(ui.app.as_uri())
        pick(ui, "choose", [a, b])
        ui.ready()
        data["initial"] = state(ui)
        data["bounds"] = ui.node("duration-b").get_attribute("title")
        tests = CAPTURE_TIMES if captured else list(TIMES)
        if b.name == "trim-late.mp4":
            tests += [1.629, 1.630, 3.510, 4.250, 4.350, 4.389, 4.390]
        if b.name == "stream.webm":
            tests += [5.910, 5.960, 5.999, 6]
        if b.name == "delayed.mp4":
            tests += [6.351, 6.370]
        for t in tests:
            i = bisect_right(pts, t + 1e-7) - 1
            expected = codes[i] if i >= 0 and (end is None or t < end - 1e-7) else None
            ui.set_time("b", t, False)
            expect(ui.node("pending-b")).not_to_be_visible()
            actual = None
            point = {"time": t, "pts": pts[i] if expected is not None else None, "expected": expected}
            data["checks"].append(point)
            if ui.node("mark").is_enabled():
                ui.clocks(0, t)
                # Read the eight square code cells in the actual displayed frame.
                actual = ui.node("frame-b").evaluate("""c=>{
                    const ctx=c.getContext("2d");
                    let code=0;
                    for(let i=0;i<8;i++) if(ctx.getImageData(980+i*40,725,1,1).data[0]>127)code+=1<<i;
                    return code;
                }""")
                point.update(state(ui))
            else:
                expect(ui.node("missing-b")).to_be_visible()
                expect(ui.node("heat")).to_be_disabled()
            point["actual"] = actual
            require(actual == expected, f"{b.name} @ {t} 预期 {expected} 实际 {actual}")
        if b.name == "trim-late.mp4":
            ui.click("return")
            ui.clocks(0, 4.389)
            require(read_code(ui.raw()[1]) == 118, "末帧编号有误")
            ui.snap("trimmed-end")
            repeated_resume(ui, a, b, data)
        if b.name == "stream.webm":
            ui.click("return")
            ui.clocks(0, 5.999)
            ui.set_time("b", 0)
            ui.click("align")
            for t in [4.250, 5.910]:
                ui.set_time("b", t)
            ui.click("play-b")
            expect(ui.node("play-b")).to_have_attribute("aria-label", "播放 B")
            ui.clocks(5.999, 5.999)
            data["after_playback"] = state(ui)
            require([read_code(im) for im in ui.raw()] == [149, 149], "联动播放结束后末帧错误")
            ui.snap("webm-end")
            ui.set_time("a", 6, False)
            for side in "ab":
                expect(ui.node("missing-" + side)).to_be_visible()
            expect(ui.node("mark")).to_be_disabled()
            ui.click("return")
            ui.clocks(5.999, 5.999)
            require([read_code(im) for im in ui.raw()] == [149, 149], "末端返回共同区间失败")
        if captured:
            ui.node("range-b").press("End")
            ui.ready()
            data["after_end"] = state(ui)
            data["last_decoded_code"] = read_code(ui.raw()[1])
            require(data["last_decoded_code"] == codes[-1], "末帧与独立录制文件不一致")
            require(
                abs(data["after_end"]["timestamp"] - pts[-1]) <= 0.000002, "末帧时间戳与 FFprobe 不符"
            )
            ui.snap(b.stem)
            next_tick = round(float(ui.node("range-b").get_attribute("max")) + 0.001, 3)
            ui.set_time("b", next_tick, False)
            expect(ui.node("missing-b")).to_be_visible()
            expect(ui.node("mark")).to_be_disabled()
            ui.click("return")
            ui.ready()
            require(read_code(ui.raw()[1]) == codes[-1], "返回末帧失败")
            data["first_disabled_tick"] = next_tick
    except Exception:
        ui.snap("error-" + b.stem)
        raise
    finally:
        ui.page.close()
    print(b.name, len(data["checks"]), "PASS", flush=True)


def capture(ctx, app, a, out):
    """A private capture page separate from the tested application."""
    p = ctx.new_page()
    p.goto((app / "tests/media/stations.html").as_uri())
    p.set_content('<input type="file"><video muted preload="auto"></video>')
    p.locator("input").set_input_files(a)
    rows = p.evaluate("""async()=>{
      const v=document.querySelector('video');
      v.src=URL.createObjectURL(document.querySelector('input').files[0]);
      await new Promise((resolve,reject)=>{v.onloadeddata=resolve; v.onerror=reject});
      const stream=v.captureStream();
      const mime=['video/webm;codecs=vp8','video/webm;codecs=vp9','video/mp4;codecs=avc1.42E01E'];
      const records=mime.filter(type=>MediaRecorder.isTypeSupported(type)).map(type=>{
        const rec=new MediaRecorder(stream,{mimeType:type,videoBitsPerSecond:2500000}),chunks=[];
        rec.ondataavailable=e=>chunks.push(e.data);
        const finished=new Promise((resolve,reject)=>{
          rec.onerror=reject;
          rec.onstop=()=>{
            const file=new FileReader();
            file.onload=()=>resolve({type,data:file.result});
            file.onerror=reject;
            file.readAsDataURL(new Blob(chunks,{type}));
          };
        });
        rec.start(200);
        return {rec,finished};
      });
      const ended=new Promise((resolve,reject)=>{v.onended=resolve; v.onerror=reject});
      await v.play();
      await ended;
      for(const {rec} of records)if(rec.state!=='inactive')rec.stop();
      return Promise.all(records.map(r=>r.finished));
    }""")
    p.close()
    require(len(rows) == 3, "此浏览器未提供全部 VP8、VP9、H.264 录制编码器。")
    for row in rows:
        codec = row["type"].split("=")[1].split(".")[0]
        dest = out / ("capture-" + codec + (".mp4" if codec == "avc1" else ".webm"))
        dest.write_bytes(base64.b64decode(row["data"].split(",")[1], validate=True))
        yield dest


def run(app, out, record):
    out.mkdir(parents=True, exist_ok=True)
    a = path(app / "samples/三站夜航", "A")
    result = {"passed": False, "evidence": [], "errors": [], "requests": [], "files": {}}
    with tempfile.TemporaryDirectory(dir=out) as tmp, sync_playwright() as pw:
        br = pw.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH") or shutil.which("chromium")
        )
        result["browser"] = br.version
        ctx = br.new_context(
            offline=True, accept_downloads=True, viewport={"width": 1366, "height": 768}
        )
        ctx.set_default_timeout(20000)
        ctx.on("weberror", lambda e: result["errors"].append(str(e.error)))
        ctx.on(
            "request",
            lambda r: result["requests"].append(r.url)
            if r.url.startswith(("http:", "https:"))
            else None,
        )
        try:
            items = capture(ctx, app, a, out) if record else generate(a, Path(tmp))
            for b in items:
                check_file(ctx, app, out, result, a, b, record)
            require(not result["errors"] and not result["requests"], "出现外部请求或浏览器错误")
            result["passed"] = True
        finally:
            br.close()
            (out / "tracks.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--record", action="store_true", help="实际重录 VP8、VP9 和 H.264，独立解码后核对。"
    )
    args = parser.parse_args()
    run(args.app.resolve(), args.out.resolve(), args.record)
