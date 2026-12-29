"""Mark geometry, edit/cancel, deletion, pasted text and archive recovery."""

import argparse
import json
import os
import shutil
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from checks.ui import Workbench, bounds, region
from checks.cases import TITLE
from checks.measure import PATCH, compare_stills, require


def run(app, out):
    out.mkdir(parents=True, exist_ok=True)
    result = {"evidence": [], "errors": []}
    with sync_playwright() as w:
        browser = w.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH") or shutil.which("chromium")
        )
        ctx = browser.new_context(
            offline=True, viewport={"width": 1366, "height": 768}, accept_downloads=True
        )
        ctx.set_default_timeout(7000)
        page = ctx.new_page()
        page.on("pageerror", lambda e: result["errors"].append(str(e)))
        ui = Workbench(page, app / "index.html", {}, out, result)
        node = ui.node
        click = ui.click

        def drag(box, start, end):
            def point(p):
                return box["x"] + p[0] * box["width"], box["y"] + p[1] * box["height"]

            page.mouse.move(*point(start))
            page.mouse.down()
            page.mouse.move(*point(end), steps=10)
            page.mouse.up()

        try:
            page.goto(ui.app.as_uri())
            click("sample")
            ui.ready()
            ui.align(4.5, 5)
            first = ui.raw()
            result["initial"] = ui.annotate(TITLE)
            ui.snap("annotation")
            rect = bounds(node("region-b"))
            drag(rect, (0.5, 0.5), (0.8, 0.8))
            x, y, rw, rh = PATCH
            changed = [x + 0.3 * rw, y + 0.3 * rh, rw, rh]
            result["moved"] = ui.live_region(changed)
            drag(bounds(node("region-b")), (1, 1), (1.35, 1.35))
            changed[2] *= 1.35
            changed[3] *= 1.35
            result["resized"] = ui.live_region(changed)
            click("clear-box")
            expect(node("region-b")).not_to_be_visible()
            drag(bounds(node("frame-b")), (x + rw, y + rh), (x, y))
            result["redrawn"] = ui.live_region()
            ui.save()
            ui.snap("saved")
            ui.set_time("a", 1)
            expect(node("region-b")).not_to_be_visible()
            ui.jump(1)
            ui.clocks(4.5, 5)
            ui.live_region()
            for i, j in zip(first, ui.raw()):
                compare_stills(i, j, "jump")
            page.locator('[data-edit="1"]').click()
            node("observation").fill("放弃这些修改")
            click("clear-box")
            click("discard")
            click("discard-now")
            ui.live_region()
            assert TITLE[0] in page.locator('[data-jump="1"]').inner_text()
            page.locator('[data-edit="1"]').click()
            text = '【样例批注】<img src=x onerror=alert(1)> & "中文"\\nForms 右端被遮住。'.replace(
                "\\n", "\n"
            )
            node("observation").fill(text)
            ui.save()
            new_fields = [text, *TITLE[1:]]
            ui.report("annotation-edit", [(first, PATCH, new_fields, (4.5, 5.0))])
            click("export")
            click("copy")
            expect(node("agent")).to_be_visible()
            expect(node("clipboard-state")).not_to_be_empty()
            agent = node("agent-text").input_value()
            assert "#01" in agent and text in agent and TITLE[3] in agent
            result["clipboard"] = node("clipboard-state").inner_text()
            if "Ctrl+C" in result["clipboard"]:
                assert node("agent-text").evaluate(
                    "node => node.selectionStart==0 && node.selectionEnd===node.value.length"
                )
            ui.snap("agent-copy")
            click("close-agent")
            ui.set_time("a", 1.5)
            drag(bounds(node("frame-b")), (0.2, 0.1), (0.6, 0.7))
            expect(node("observation")).to_be_visible()
            ui.live_region((0.2, 0.1, 0.4, 0.6))
            node("observation").fill("第二条实际截图")
            ui.save()
            assert node("count").inner_text() == "2"
            page.locator('[data-delete="2"]').click()
            page.keyboard.press("Escape")
            assert node("count").inner_text() == "2"
            page.locator('[data-delete="2"]').click()
            click("remove-now")
            expect(node("count")).to_have_text("1")
            node("file-b").set_input_files(app / "samples/portrait.mp4")
            expect(node("video-b")).to_have_js_property("videoWidth", 360)
            ui.ready()
            page.locator('[data-jump="1"]').click()
            expect(node("archive")).to_be_visible()
            result["archive"] = region(node("archived-img-b"), node("archived-region"), PATCH, 16 / 9)
            ui.snap("annotation-archive")
            page.locator('[data-edit="1"]').click()
            node("keep").fill("保留橙色雕塑")
            click("save")
            click("back-current")
            ui.ready()
            expect(node("video-b")).to_have_js_property("videoWidth", 360)
            new_fields[2] = "保留橙色雕塑"
            ui.report("annotation-archive-export", [(first, PATCH, new_fields, (4.5, 5.0))])
            require(not result["errors"], str(result["errors"]))
            result["passed"] = True
        except Exception:
            ui.snap("annotation-failure")
            result["passed"] = False
            raise
        finally:
            ctx.close()
            browser.close()
            data = json.dumps(result, ensure_ascii=False, indent=2)
            print(data)
            (out / "annotations.json").write_text(data + "\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, default=Path("test-results/annotations"))
    args = parser.parse_args()
    run(args.app.resolve(), args.out.resolve())
