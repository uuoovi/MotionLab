"""Recalculate the user's selected region from the unmarked exported PNG pair."""

import argparse
import json
import os
from pathlib import Path
import shutil
import numpy as np
from playwright.sync_api import sync_playwright, expect
from checks.ui import Workbench, bounds
from checks.measure import decode_png, require, compare_stills
from checks.cases import TITLE


def run(app, out):
    out.mkdir(parents=True, exist_ok=True)
    data = {"passed": False, "errors": [], "evidence": [], "observations": {}}
    with sync_playwright() as w:
        br = w.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH") or shutil.which("chromium")
        )
        ctx = br.new_context(offline=True, viewport={"width": 1366, "height": 768})
        p = ctx.new_page()
        ctx.set_default_timeout(8000)
        ctx.on("weberror", lambda e: data["errors"].append(str(e.error)))
        ui = Workbench(p, app / "index.html", {}, out, data)
        node, click = ui.node, ui.click

        def read():
            expect(node("region-values")).to_be_visible()
            return [node(k).inner_text() for k in ["region-mae", "rgb-a", "rgb-b"]]

        def report(name, items):
            path = out / (name + ".html")
            with p.expect_download() as file:
                click("export")
                click("download")
            file.value.save_as(path)
            review = ctx.new_page()
            review.goto(path.as_uri())
            expect(review.locator("article")).to_have_count(len(items))
            readings = []
            for i, (a, b, expectation) in enumerate(items):
                entry = review.locator("article").nth(i)
                images = [decode_png(entry.locator(".shot-" + k).get_attribute("src")) for k in "ab"]
                for new, old in zip(images, (a, b)):
                    compare_stills(new, old, "保存的原图")
                if not expectation:
                    expect(entry.locator(".local")).to_have_count(0)
                    readings.append(None)
                    continue
                plane = entry.locator(".imagebox").nth(1)
                fractions = plane.locator(".region").evaluate(
                    "e=>[e.style.left,e.style.top,e.style.width,e.style.height].map(v=>parseFloat(v)/100)"
                )
                x, y, w, h = fractions
                width, height = images[0].size
                box = [
                    int(0.5 + x * width),
                    int(0.5 + y * height),
                    int(0.5 + (x + w) * width),
                    int(0.5 + (y + h) * height),
                ]
                aa, bb = [np.array(im.crop(box), dtype=np.float64) for im in images]
                diff = float(np.abs(aa - bb).mean())
                means = [[int(c + 0.5) for c in v.mean(axis=(0, 1))] for v in (aa, bb)]
                findings = [
                    f"{diff:.3f}",
                    *[(s + " (" + ", ".join(map(str, v)) + ")") for s, v in zip("AB", means)],
                ]
                require(findings == expectation, f"界面均值不符 {expectation=} {findings=}")
                for text in findings:
                    expect(entry.locator(".local")).to_contain_text(text)
                readings.append({"pixel_bounds": box, "mae": diff, "mean_rgb": means})
            data["observations"][name] = readings
            ui.snap(name, review)
            review.close()

        try:
            p.goto(ui.app.as_uri())
            click("sample")
            ui.ready()
            ui.align(4.5, 5)
            pair = ui.raw()
            click("heat")
            ui.annotate(TITLE)
            first = read()
            ui.snap("region-panel")
            ui.save()
            require(first == read(), "保存改变颜色读数")
            click("export")
            click("copy")
            expect(node("clipboard-state")).not_to_be_empty()
            require(all(v in node("agent-text").input_value() for v in first), "导出文本遗漏框内统计")
            click("close-agent")
            report("region-capture", [(*pair, first)])
            dest = out / "regions.motionlab.json"
            with p.expect_download() as saved:
                click("save-project")
            saved.value.save_as(dest)
            saved_data = json.loads(dest.read_text(encoding="utf-8"))
            # An edited file must not be able to supply an arbitrary measurement.
            saved_data["issues"][0]["local"]["mae"] = 221.998
            saved_data["issues"][0]["local"]["right"] = [123, 0, 2]
            saved_data["issues"][0]["diff"]["mae"] = 222
            changed = out / "changed-measurement.json"
            changed.write_text(json.dumps(saved_data), encoding="utf-8")
            node("project-input").set_input_files(changed)
            click("bind-sample")
            click("project-resume")
            expect(node("project-dialog")).not_to_be_visible()
            ui.ready()
            require(read() == first, "项目应从 PNG 重算测量值")
            ui.snap("region-resumed")
            click("unlink")
            ui.annotate(["独立取时", "", "", ""])
            expect(node("region-values")).not_to_be_visible()
            ui.save()
            node("file-b").set_input_files(app / "samples/portrait.mp4")
            ui.ready()
            ui.align(1, 1)
            mixed = ui.raw()
            ui.annotate(["比例不同", "", "", ""], (0.1, 0.1, 0.7, 0.3), 9 / 16)
            expect(node("region-values")).not_to_be_visible()
            ui.save()
            p.locator('[data-edit="1"]').click()
            expect(node("archive")).to_be_visible()
            click("clear-box")
            expect(node("region-values")).not_to_be_visible()
            plane = bounds(node("archived-img-b"))

            def point(x, y):
                return plane["x"] + x * plane["width"], plane["y"] + y * plane["height"]

            p.mouse.move(*point(0.5, 0.1))
            p.mouse.down()
            p.mouse.move(*point(0.88, 0.32), steps=8)
            p.mouse.up()
            edited = read()
            require(edited != first, "修改框选应即时更新")
            ui.snap("region-archive")
            click("save")
            report("region-history", [(*pair, edited), (*pair, None), (*mixed, None)])
            require(not data["errors"], str(data["errors"]))
            data["passed"] = True
        except Exception:
            ui.snap("region-failure")
            raise
        finally:
            br.close()
            text = json.dumps(data, ensure_ascii=False, indent=2)
            print(text)
            (out / "region.json").write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, default=Path("test-results/region"))
    args = parser.parse_args()
    run(args.app.resolve(), args.out.resolve())
