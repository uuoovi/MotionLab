"""Real slider pixels, desktop layout, direction changes and evidence scope."""

import argparse
import io
import json
import os
import shutil
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright, expect
from checks.ui import Workbench, bounds, png
from checks.measure import compare_stills, require, decode_png, number


def run(app, out):
    out.mkdir(exist_ok=True, parents=True)
    data = {"passed": False, "evidence": [], "errors": [], "layouts": {}, "sliders": []}
    with sync_playwright() as w:
        br = w.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH") or shutil.which("chromium")
        )
        ctx = br.new_context(offline=True, viewport={"width": 1366, "height": 768})
        p = ctx.new_page()
        p.on("pageerror", lambda error: data["errors"].append(str(error)))
        p.set_default_timeout(9000)
        ui = Workbench(p, app / "index.html", {}, out, data)
        node, click, press = ui.node, ui.click, p.keyboard.press

        def layout(name, width, height):
            p.set_viewport_size({"width": width, "height": height})
            p.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
            overflow = p.evaluate(
                """()=>[document.body.scrollWidth-innerWidth,document.body.scrollHeight-innerHeight]"""
            )
            require(
                overflow[0] <= 1 and (width <= 840 or overflow[1] <= 1), f"{name} {width}: {overflow}"
            )
            data["layouts"][f"{name}-{width}"] = overflow
            if width in (1366, 1920):
                ui.snap(f"{name}-{width}")

        def slide(target, x):
            slider = node(target)
            box = bounds(slider)

            def point(f):
                return box["x"] + box["width"] * f, box["y"] + box["height"] * 0.5

            p.mouse.move(*point(float(slider.input_value()) / 100))
            p.mouse.down()
            p.mouse.move(*point(x / 100), steps=7)
            p.mouse.up()
            require(abs(float(slider.input_value()) - x) < 1.5, f"{target} 未跟随手势")
            line = bounds(slider.locator("..").locator(".guide-line"))
            require(
                abs(line["x"] + line["width"] * 0.5 - point(x / 100)[0]) < box["width"] * 0.016,
                "分隔线错位",
            )

        def sample(target):
            # Uniform patch in the actual rendered composition, away from the vertical rule.
            img = Image.open(io.BytesIO(node(target).screenshot())).convert("RGB")
            return img.getpixel((round(img.width * 0.395), round(img.height * 0.56)))

        try:
            p.goto(ui.app.as_uri())
            for width, height in [(1920, 1080), (375, 812), (1366, 768)]:
                layout("home", width, height)
            slide("cover-split", 22)
            click("help")
            expect(node("guide")).to_be_visible()
            ui.snap("guide")
            press("Escape")
            click("sample")
            ui.ready()
            expect(node("wipe")).to_be_disabled()
            press("a")
            expect(node("video-a")).to_have_js_property("paused", False)
            expect(node("video-b")).to_have_js_property("paused", True)
            press("a")
            ui.ready()
            press("b")
            expect(node("video-b")).to_have_js_property("paused", False)
            press("b")
            ui.ready()
            ui.set_time("a", 4.5)
            ui.set_time("b", 5)
            press("l")
            expect(node("unlink")).to_be_visible()
            ui.clocks(4.5, 5)
            for width, height in [(1920, 1080), (1366, 768)]:
                layout("aligned", width, height)
            original = ui.raw()
            click("wipe")
            expect(node("side")).to_have_attribute("aria-pressed", "false")
            expect(node("wipe")).to_have_attribute("aria-pressed", "true")
            for source, side in zip(original, "ab"):
                compare_stills(source, png(node("wipe-" + side)), side)
            for percent, side in [(26, 1), (69, 0)]:
                slide("wipe-split", percent)
                actual = sample("wipe-plane")
                expected = original[side].getpixel((253, 202))
                require(
                    max(abs(x - y) for x, y in zip(actual, expected)) < 8,
                    f"滑动显示错误 {actual=} {expected=}",
                )
                data["sliders"].append(dict(percent=percent, display=actual, expected=expected))
                ui.snap("split-" + str(percent))
            old = int(node("wipe-split").input_value())
            node("wipe-split").press("ArrowLeft")
            require(int(node("wipe-split").input_value()) == old - 1, "方向键滑动失效")
            for width, height in [(1920, 1080), (1366, 768)]:
                layout("split", width, height)
                bounds(node("wipe-plane"), 16 / 9)
            ui.set_time("a", 3.5)
            for side in "ab":
                number(png(node("wipe-" + side)), 3.5, "A")
            ui.set_time("a", 4.5)
            click("mark")
            expect(node("frame-b")).to_be_visible()
            expect(node("wipe-panel")).not_to_be_visible()
            expect(node("swap")).to_be_disabled()
            node("observation").press_sequentially("mlab")
            node("observation").fill("蓝色块挡住标题右侧 <原方向>")
            press("Control+Enter")
            expect(node("count")).to_have_text("1")
            click("swap")
            ui.clocks(5, 4.5)
            data["reversed"] = node("offset").inner_text()
            for shot, s in zip(reversed(original), "ab"):
                compare_stills(shot, png(node("frame-" + s)), s)
            ui.snap("reverse")
            click("heat")
            for width, height in [(1920, 1080), (1200, 800), (980, 680), (900, 600), (1366, 768)]:
                layout("heat", width, height)
            click("curve")
            expect(node("curve-status")).to_contain_text("已采样", timeout=30000)
            data["short_viewports"] = {}
            for width, height in [
                (1366, 621),
                (1280, 624),
                (1093, 525),
                (960, 540),
                (854, 480),
                (768, 1024),
                (390, 844),
                (360, 800),
            ]:
                layout("short", width, height)
                image = bounds(node("frame-a"), 16 / 9)
                heat = bounds(node("heatmap"), 16 / 9)
                require(min(image["height"], heat["height"]) >= 94, "工具栏挤压视频画面")
                require(bounds(node("curve-close"))["x"] < width - 20, "曲线关闭按钮超出视口")
                data["short_viewports"][str(width)] = [image["height"], heat["height"]]
                if width == 1093:
                    ui.snap("scaled-curve")
            layout("regular", 1366, 768)
            click("curve-close")
            press("m")
            expect(node("editor")).to_be_visible()
            node("kind").select_option("note")
            node("observation").fill("交换后的 A 包含蓝色块。")
            ui.save()
            expect(node("count")).to_have_text("2")
            click("export")
            expect(node("export-warning")).to_contain_text("1 条其他视频")
            node("export-scope").select_option("current")
            expect(node("export-size")).to_contain_text("1 条记录")
            ui.snap("scope")
            with p.expect_download() as dl:
                click("download")
            report = out / "reverse-only.html"
            dl.value.save_as(report)
            page = ctx.new_page()
            page.goto(report.as_uri())
            expect(page.locator("article")).to_have_count(1)
            expect(page.locator('article[data-id="2"]')).to_contain_text("交换后的 A")
            expect(page.locator("article")).not_to_contain_text("原方向")
            for i, k in enumerate("ab"):
                compare_stills(
                    original[1 - i], decode_png(page.locator(".shot-" + k).get_attribute("src")), k
                )
            page.close()
            ctx.grant_permissions([])
            click("export")
            click("copy")
            expect(node("clipboard-state")).to_contain_text("Ctrl+C")
            data["clipboard_denied"] = node("clipboard-state").inner_text()
            require(
                node("agent-text").evaluate(
                    "e => e.selectionStart===0 && e.selectionEnd===e.value.length"
                ),
                "手动复制未全选",
            )
            require(
                "#01" not in node("agent-text").input_value()
                and "#02" in node("agent-text").input_value(),
                "文本导出范围错误",
            )
            ui.snap("clipboard-denied")
            click("close-agent")
            p.locator('[data-jump="1"]').click()
            expect(node("archive")).to_be_visible()
            click("back-current")
            click("swap")
            ui.clocks(4.5, 5)
            ui.set_time("a", 2)
            ui.jump(1)
            ui.clocks(4.5, 5)
            expect(node("archive")).not_to_be_visible()
            for source, now in zip(original, ui.raw()):
                compare_stills(source, now, "恢复方向后回看")
            with p.expect_download() as pr:
                press("Control+s")
            loaded = json.loads(Path(pr.value.path()).read_text("utf-8"))
            require(len(loaded["issues"]) == 2 and loaded["offset"] == 0.5, "保存项目快捷键")
            click("wipe")
            ui.gap("b", 0.1, "split-gap")
            expect(node("wipe-panel")).not_to_be_visible()
            click("return")
            ui.ready()
            node("file-b").set_input_files(app / "samples/portrait.mp4")
            ui.ready()
            ui.align(1, 1)
            expect(node("wipe")).to_be_disabled()
            click("swap")
            ui.ready()
            expect(node("video-a")).to_have_js_property("videoWidth", 360)
            press("l")
            expect(node("align")).to_be_visible()
            press("?")
            expect(node("guide")).to_be_visible()
            click("guide-close")
            require(not data["errors"], str(data["errors"]))
            data["passed"] = True
        except Exception:
            ui.snap("views-failure")
            raise
        finally:
            br.close()
            text = json.dumps(data, ensure_ascii=False, indent=2)
            print(text)
            (out / "views.json").write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, default=Path("test-results/views"))
    args = parser.parse_args()
    run(args.app.resolve(), args.out.resolve())
