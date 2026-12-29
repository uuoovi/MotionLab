"""Reproduce an independent first-use review, then check the revised workflow."""

import argparse
import json
import os
from pathlib import Path
import shutil
from playwright.sync_api import sync_playwright, expect
from checks.ui import Workbench, bounds
from checks.measure import require, compare_stills, PATCH, region_relative
from checks.cases import TITLE
from media.read_frame import read_frame


def run(app, out):
    out.mkdir(exist_ok=True, parents=True)
    data = {"passed": False, "errors": [], "evidence": []}
    with sync_playwright() as w:
        br = w.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH") or shutil.which("chromium")
        )
        ctx = br.new_context(offline=True, viewport={"width": 1366, "height": 768})
        ctx.set_default_timeout(8500)
        ctx.on("weberror", lambda e: data["errors"].append(str(e.error)))
        p = ctx.new_page()
        ui = Workbench(p, app / "index.html", {}, out, data)
        click, node = ui.click, ui.node

        def cycle(use_pts):
            ui.set_time("a", 0)
            ui.set_time("b", 0)
            for _ in range(13):
                click("next-b")
            ui.clocks(0, 0.52)
            require([read_frame(f) for f in ui.raw()] == [0, 0], "微调后的动作不符")
            expect(node("align-starts")).to_contain_text("+0.500")
            if use_pts:
                ui.snap("choose-start")
            click("align-starts" if use_pts else "align")
            ui.clocks(0, 0.50 if use_pts else 0.52)
            expect(node("mode")).to_contain_text("已联动")
            ui.set_time("a", 1.5)
            click("next-a")
            ui.ready()
            frames = [read_frame(f) for f in ui.raw()]
            click("heat")
            measured = float(node("mae").inner_text())
            result = {"frames": frames, "mae": measured, "offset": node("offset").inner_text()}
            key = "by-frame-start" if use_pts else "by-clock"
            data[key] = result
            ui.snap(key)
            if use_pts:
                require(frames == [36, 36] and measured == 0.0, str(result))
            else:
                require(frames == [36, 37] and measured > 2.0, str(result))

        try:
            p.goto(ui.app.as_uri())
            click("sample")
            ui.ready()
            cycle(False)
            click("unlink")
            cycle(True)
            ui.set_time("a", 4.96)
            click("curve")
            expect(node("curve-status")).to_contain_text("已采样", timeout=25000)
            expect(node("curve-value")).to_contain_text("最近采样点")
            expect(node("curve-value")).to_contain_text("05.000")
            expect(node("curve-value")).to_contain_text("0.000 / 255")
            expect(node("curve-peak")).to_contain_text("跳到采样峰值")
            expect(node("metrics")).to_contain_text("当前画面")
            data["boundary"] = {
                "current": node("metrics").inner_text(),
                "sample": node("curve-value").inner_text(),
            }
            require(float(node("mae").inner_text()) > 3, "实际画面仍应有遮挡")
            ui.snap("curve-vs-current")
            click("wipe")
            node("wipe-split").focus()
            p.keyboard.press("Space")
            for k in "ab":
                expect(node("video-" + k)).to_have_js_property("paused", False)
            p.keyboard.press("Space")
            ui.ready()
            click("curve-close")
            ui.set_time("a", 4.5)
            click("mark")
            node("observation").fill("临时输入")
            p.keyboard.press("Escape")
            expect(node("confirm-discard")).to_be_visible()
            click("discard-now")
            ui.ready()
            ui.annotate(TITLE)
            box = bounds(node("retest"))
            start = bounds(node("save"))
            require(box["y"] + box["height"] < start["y"], "复验动作与保存键重叠")
            require(
                p.locator("#editor .forms").evaluate("e=>e.scrollTop") == 0,
                "四项核心字段应在 1366×768 同屏显示",
            )
            data["fields"] = {"retest_end": box["y"] + box["height"], "save_top": start["y"]}
            ui.snap("visible-fields")
            ui.save()
            frames = ui.raw()

            def check_thumb():
                thumb = p.locator('[data-jump="1"] .thumb-image')
                b = bounds(thumb)
                return region_relative(b, bounds(thumb.locator(".region")), PATCH)

            data["thumbnail"] = check_thumb()
            with p.expect_download() as info:
                click("save-project")
            dest = out / "继续编辑.motionlab.json"
            info.value.save_as(dest)
            p.close()
            p = ui.page = ctx.new_page()
            p.goto(ui.app.as_uri())
            node("project-input").set_input_files(dest)
            click("bind-sample")
            click("project-resume")
            expect(node("project-dialog")).not_to_be_visible()
            ui.clocks(4.5, 5)
            data["restored"] = ui.live_region()
            data["restored_thumbnail"] = check_thumb()
            for before, after in zip(frames, ui.raw()):
                compare_stills(before, after, "重开项目")
            ui.snap("restored-box")
            p.keyboard.press("Escape")
            expect(node("drawer")).not_to_be_visible()
            # The actual decoded frame starts may be fractional milliseconds.
            click("unlink")
            ui.set_time("a", 2.359)
            ui.set_time("b", 3.001)
            before = ui.raw()
            click("align-starts")
            ui.ready()
            ui.clocks(2.334, 3.0)
            for original, after in zip(before, ui.raw()):
                compare_stills(original, after, "定位非整数帧起点")
            data["rounded"] = [node("time-" + s).input_value() for s in "ab"]
            require(not data["errors"], str(data["errors"]))
            data["passed"] = True
        except Exception:
            ui.snap("review-failure")
            raise
        finally:
            br.close()
            s = json.dumps(data, ensure_ascii=False, indent=2)
            print(s)
            (out / "review.json").write_text(s + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, default=Path("test-results/review"))
    args = parser.parse_args()
    run(args.app.resolve(), args.out.resolve())
