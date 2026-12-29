"""Create and verify a silent guided video of the actual unpacked application.

The only overlay during capture is a visible pointer. Captions are rendered by
FFmpeg in a separate strip below the recorded viewport. No product states are set
by the test. All input uses the public user controls.
"""

import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from playwright.sync_api import sync_playwright, expect
from checks.ui import Workbench, bounds
from checks.measure import require, decode_png, compare_stills
from media.read_frame import read_frame

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from record_page import Capture, encode, get_browser

W, H, FPS = 1536, 784, 24
MARKER = r"""()=>{
  const el=document.createElement('div')
  el.style.cssText='position:fixed;z-index:2147483647;top:0;left:0;width:44px;height:44px;pointer-events:none;transform:translate(-100px,-100px)'
  el.innerHTML='<svg width="44" height="44" viewBox="0 0 44 44"><circle cx="17" cy="17" r="14" fill="#d7ff92" fill-opacity=".20" stroke="#c0f779" stroke-width="2"/><path d="M17 17 19 38 25 31 35 31Z" fill="white" stroke="#0d1519" stroke-linejoin="round" stroke-width="2"/></svg>'
  const ring=el.querySelector('circle')
  document.body.append(el)
  addEventListener('pointermove',e=>el.style.transform='translate('+(e.clientX-17)+'px,'+(e.clientY-17)+'px)',true)
  addEventListener('pointerdown',()=>{ring.setAttribute('fill-opacity','.75');ring.setAttribute('r',17)},true)
  addEventListener('pointerup',()=>{ring.setAttribute('fill-opacity','.20');ring.setAttribute('r',14)},true)
}"""


def timestamp(ms):
    n = round(ms / 10)
    return f"{n // 360000}:{n // 6000 % 60:02d}:{n // 100 % 60:02d}.{n % 100:02d}"


class Timeline:
    def __init__(self, work):
        self.work = work
        self.frames = []
        self.cues = []
        self.duration = 0

    def begin(self, page, pointer=False):
        self.page = page
        if pointer:
            page.evaluate(MARKER)
        self.client = page.context.new_cdp_session(page)
        self.chunk = []
        client = self.client
        current = self.chunk

        def receive(event):
            client.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})
            ms = event["metadata"]["timestamp"] * 1000
            name = self.work / f"frame-{len(self.frames)}-{len(current):05d}.jpg"
            name.write_bytes(base64.b64decode(event["data"]))
            current.append(Capture(ms, name))

        client.on("Page.screencastFrame", receive)
        client.send("Page.startScreencast", {"format": "jpeg", "quality": 96, "everyNthFrame": 1})
        first = self.work / f"initial-{len(self.frames)}.jpg"
        page.screenshot(path=first, type="jpeg", quality=96)
        self.start = self.now()
        self.head = first

    def now(self):
        return self.page.evaluate("performance.timeOrigin+performance.now()")

    def cue(self, label, line):
        t = self.duration if not self.chunk or not self.cues else self.duration + self.now() - self.start
        # Hold each completed UI state long enough to read its caption.
        if self.cues and self.cues[-1][0] >= self.duration - 1:
            start, _, caption = self.cues[-1]
            remaining = start + max(4000, len(caption) * 135) - t
            if remaining > 0:
                self.page.wait_for_timeout(remaining)
                t = self.duration + self.now() - self.start
        self.cues.append((max(0, round(t)), label, line))

    def end(self):
        ended = self.now()
        self.client.send("Page.stopScreencast")
        self.client.detach()
        self.frames.append(Capture(self.duration, self.head))
        for f in sorted(self.chunk, key=lambda f: f.ms):
            if self.start < f.ms < ended:
                self.frames.append(Capture(self.duration + f.ms - self.start, f.path))
        self.duration += ended - self.start

    def write(self, folder, raw):
        events = [
            """[Script Info]
ScriptType: v4.00+
PlayResX: 1536
PlayResY: 864
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Chapter,Noto Sans CJK SC,33,&H0074F4BC,&H00000000,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,4,32,0,0,1
Style: Copy,Noto Sans CJK SC,33,&H00F5F3F2,&H00000000,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,4,32,0,0,1
Style: Small,Noto Sans CJK SC,24,&H00B8B2AC,&H00000000,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,6,0,32,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
        ]
        for i, (start, title, copy) in enumerate(self.cues):
            end = self.cues[i + 1][0] if i + 1 < len(self.cues) else self.duration + 200
            for style, x, text in [
                ("Chapter", 34, f"{i + 1:02d}   {title}"),
                ("Copy", 198, copy),
                ("Small", 1504, "MotionLab   /   实操演示"),
            ]:
                prefix = f"Dialogue: 0,{timestamp(start)},{timestamp(end)},{style},,0,0,0,,"
                events.append(prefix + "{\\pos(" + str(x) + ",824)}" + text + "\n")
        (self.work / "guide.ass").write_text("".join(events), encoding="utf-8-sig")
        dest = folder / "MotionLab-实操演示.mp4"
        filters = (
            "pad=iw:ih+80:0:0:color=0x1b1d22,drawbox=x=0:y=784:w=iw:h=1:c=0x383c42:t=fill,ass=guide.ass"
        )
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-nostdin",
                "-n",
                "-i",
                str(raw),
                "-vf",
                filters,
                "-an",
                "-c:v",
                "libx264",
                "-threads",
                "4",
                "-preset",
                "veryfast",
                "-crf",
                "15",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(dest),
            ],
            cwd=self.work,
            check=True,
        )
        return dest


def run(app, out):
    out.mkdir(parents=True, exist_ok=True)
    data = {"passed": False, "errors": [], "requests": [], "evidence": []}
    with tempfile.TemporaryDirectory(prefix="ml-guide-", dir=out) as tmp:
        work = Path(tmp)
        clip = Timeline(work)
        report = out / "演示导出.html"
        with sync_playwright() as w:
            br = w.chromium.launch(
                executable_path=get_browser(os.environ.get("BROWSER_PATH")),
                args=["--force-device-scale-factor=1"],
            )
            ctx = br.new_context(
                offline=True, locale="zh-CN", viewport={"width": W, "height": H}, accept_downloads=True
            )
            ctx.on("weberror", lambda e: data["errors"].append(str(e.error)))
            ctx.on(
                "request",
                lambda r: data["requests"].append(r.url)
                if r.url.startswith(("http:", "https:"))
                else None,
            )
            ctx.set_default_timeout(10000)
            p = ctx.new_page()
            ui = Workbench(p, app / "index.html", {}, out, data)
            p.goto(ui.app.as_uri())

            def point(key, x=0.5, y=0.5):
                box = bounds(ui.node(key))
                return box["x"] + x * box["width"], box["y"] + y * box["height"]

            def glide(key, x=0.5, y=0.5, steps=20):
                p.mouse.move(*point(key, x, y), steps=steps)

            def click(key):
                glide(key)
                p.wait_for_timeout(150)
                p.mouse.down()
                p.wait_for_timeout(110)
                p.mouse.up()

            def typing(key, text):
                click(key)
                for i in range(0, len(text), 4):
                    p.keyboard.insert_text(text[i : i + 4])
                    p.wait_for_timeout(80)
                p.wait_for_timeout(350)

            def cue(title, copy):
                print(title, flush=True)
                clip.cue(title, copy)

            wait = p.wait_for_timeout
            clip.begin(p, True)
            cue("启动", "完整解压文件夹，用 Chrome 或 Edge 打开 index.html。")
            wait(1300)
            glide("cover-split", 0.55, 0.5, 14)
            p.mouse.down()
            glide("cover-split", 0.36, 0.5, 18)
            glide("cover-split", 0.61, 0.5, 18)
            p.mouse.up()
            wait(850)
            cue("导入", "点击「体验样例」。也可以选择两段本地录屏，A 放参考版，B 放开发版。")
            click("sample")
            ui.ready()
            wait(2200)
            cue("定位", "点击画面下方的时间码，A 输入 4.5，B 输入 5，分别按回车。")
            for k, t in [("a", "4.5"), ("b", "5")]:
                click("time-" + k)
                p.keyboard.press("Control+a")
                p.keyboard.type(t, delay=200)
                wait(380)
                p.keyboard.press("Enter")
                ui.ready()
                wait(470)
            ui.clocks(4.5, 5)
            original = ui.raw()
            require([read_frame(x) for x in original] == [108, 108], "操作时未定位到目标画面")
            cue("对齐", "左下角的帧号都是 108。点击「以当前两帧对齐」，偏移为 +0.500 秒。")
            wait(750)
            click("align")
            glide("offset")
            wait(1300)
            cue("比较", "切换到「差异热力图」，标题右端出现亮色。差异只用于定位。")
            click("heat")
            glide("heatmap", 0.42, 0.58)
            wait(1950)
            cue("框选", "点击「标记问题」回到原图。在 B 画面上拖动，框住蓝色方块。")
            click("mark")
            wait(500)
            glide("frame-b", 224 / 640, 176 / 360)
            wait(300)
            p.mouse.down()
            glide("frame-b", 304 / 640, 256 / 360, 36)
            p.mouse.up()
            ui.live_region()
            wait(1000)
            cue("批注", "写下看到的现象和预期效果。还不能确定的原因可以留空。")
            typing("observation", "【样例批注】蓝色方块遮住了 Forms 右端。")
            typing("expected", "去掉遮挡，保证 m 和 s 完整可见。")
            cue("复验", "说明要保留哪些细节，并写出修改后的检查步骤。")
            typing("keep", "保留两行标题的位置和橙红色造型的运动。")
            typing("retest", "核对 FRAME 108，再慢放 A 的第 4 至 5 秒，检查标题有没有被挡住。")
            wait(650)
            cue("保存", "保存后，点击问题卡片即可回到当时的画面和标记。")
            click("save")
            ui.ready()
            wait(950)
            glide("entries", 0.5, 0.18)
            p.mouse.down()
            wait(110)
            p.mouse.up()
            ui.clocks(4.5, 5)
            ui.live_region()
            wait(700)
            cue("复制", "复制给开发 Agent 的纯文本，按相同编号引用截图。")
            click("export")
            click("copy")
            expect(ui.node("agent-text")).to_be_visible()
            require("#01" in ui.node("agent-text").input_value(), "缺少编号")
            wait(2450)
            p.keyboard.press("Escape")
            wait(300)
            cue("导出", "选择「导出 HTML 返工单」。把下载的单个文件和文字交给开发者。")
            click("export")
            wait(580)
            with p.expect_download() as item:
                click("download")
            item.value.save_as(report)
            wait(1450)
            clip.end()
            ctx.close()
            # The second scene opens the actual downloaded file in an isolated context.
            ctx = br.new_context(offline=True, locale="zh-CN", viewport={"width": W, "height": H})
            q = ctx.new_page()
            q.goto(report.as_uri())
            for k, im in zip("ab", original):
                compare_stills(
                    im, decode_png(q.locator(".shot-" + k).get_attribute("src")), "演示中的导出"
                )
            expect(q.locator(".region")).to_be_visible()
            expect(q.locator("article")).to_contain_text("样例批注")
            clip.begin(q)
            cue("复查", "单独打开 HTML，无需原视频就能看到截图、时间和红框。")
            q.wait_for_timeout(2300)
            q.mouse.move(960, 580)
            for _ in range(29):
                q.mouse.wheel(0, 16)
                q.wait_for_timeout(36)
            cue("交接", "对照返工要求逐项复验。要继续编辑，记得另存项目并保留原视频。")
            q.wait_for_timeout(4000)
            clip.end()
            data["browser"] = br.version
            br.close()
        require(not data["errors"] and not data["requests"], str(data))
        print("开始编码", len(clip.frames), "帧", flush=True)
        raw, capture = encode(work, clip.frames, clip.duration / 1000, FPS, [W, H])
        dest = clip.write(out, raw)
        meta = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_name,width,height,nb_frames,duration,pix_fmt",
                    "-of",
                    "json",
                    str(dest),
                ]
            )
        )["streams"]
        require(
            len(meta) == 1
            and meta[0]["codec_name"] == "h264"
            and [meta[0]["width"], meta[0]["height"]] == [W, H + 80],
            "演示编码错误",
        )
        require(int(meta[0]["nb_frames"]) == int(capture["video"]["nb_frames"]), "帧数发生变化")
        subprocess.run(
            ["ffmpeg", "-nostdin", "-xerror", "-v", "error", "-i", str(dest), "-f", "null", "-"],
            check=True,
        )
        data.update(steps=clip.cues, video=meta[0], frames_used=capture["frames_used"], passed=True)
        (out / "demo.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(dest, meta[0], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, default=Path("test-results/demo"))
    args = parser.parse_args()
    run(args.app.resolve(), args.out.resolve())
