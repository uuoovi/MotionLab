"""Run a minimal real export after opening a directory via file://."""

import argparse
import base64
import io
import os
import shutil
import time
from pathlib import Path
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright
from media.read_frame import read_frame


def smoke(app, out):
    out.mkdir(parents=True, exist_ok=True)
    files = [out / "参考 0.mp4", out / "开发 1.mp4"]
    for p, k in zip(files, ("A", "B")):
        shutil.copyfile(app / "samples" / f"{k}.mp4", p)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH")
            or shutil.which("google-chrome")
            or shutil.which("chromium")
        )
        print("Chrome", browser.version, app)
        logs = []
        for sample in (True, False):
            start = time.perf_counter()
            ctx = browser.new_context(
                offline=True, viewport={"width": 1366, "height": 768}, accept_downloads=True
            )
            page = ctx.new_page()
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: logs.append(str(e)))
            page.on(
                "console",
                lambda m: print(m.type, m.text[:180]) if m.type in ("error", "warning") else None,
            )
            mode = "sample" if sample else "files"
            page.goto((app / "index.html").as_uri())
            if sample:
                page.click("#sample")
            else:
                with page.expect_file_chooser() as chooser:
                    page.click("#choose")
                chooser.value.set_files(files)
            page.wait_for_selector("#mark:enabled")
            for k, v in (("a", "4.5"), ("b", "5.0")):
                page.fill("#time-" + k, v)
                page.press("#time-" + k, "Enter")
            page.wait_for_selector("#mark:enabled")
            frames = []
            for key in "ab":
                data = page.locator("#frame-" + key).evaluate("c=>c.toDataURL().split(',')[1]")
                frames.append(Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB"))
                assert read_frame(frames[-1]) == 108
            page.screenshot(path=out / (mode + "-pair.png"))
            page.click("#mark")
            page.fill("#observation", "【样例批注】B 的蓝色方块遮住了 <Forms> 右端，字母 s 不可见。")
            page.fill("#expected", "与 A 一样完整显示 Forms。")
            page.fill("#keep", "保留右侧橙红色立体图形和标题位置。")
            page.fill("#retest", "回到 A 4.500 秒、B 5.000 秒，检查第二行末尾的 m、s。")
            page.click("#save")
            page.click("#export")
            with page.expect_download() as download:
                page.click("#download")
            report = out / (mode + ".html")
            download.value.save_as(report)
            print(mode, "seconds", round(time.perf_counter() - start, 3), "bytes", report.stat().st_size)
            ctx.close()
            page = browser.new_page(offline=True, viewport={"width": 1366, "height": 900})
            page.goto(report.as_uri())
            assert "<Forms>" in page.locator("article").inner_text()
            for key, original in zip("ab", frames):
                image = page.locator(".shot-" + key)
                assert image.evaluate("im=>im.naturalWidth") == 640
                data = image.get_attribute("src").split(",")[1]
                saved = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
                assert not ImageChops.difference(original, saved).getbbox()
            page.screenshot(path=out / (mode + "-report.png"), full_page=True)
            page.close()
        assert not logs, logs
        print(
            "PASS: sample and local file paths, seek 108/108, original PNGs and Chinese text after offline reopen."
        )
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, default=Path("test-results/smoke"))
    args = parser.parse_args()
    smoke(args.app.resolve(), args.out.resolve())
