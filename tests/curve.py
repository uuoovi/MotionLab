"""Compare measured curve points with the user's actual displayed frames."""

import argparse
import json
import os
import shutil
import time
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from checks.ui import Workbench, bounds
from checks.measure import compare_stills, decode_png, difference, require


def run(app, out):
    out.mkdir(parents=True, exist_ok=True)
    data = {"passed": False, "evidence": [], "points": [], "errors": []}
    with sync_playwright() as w:
        br = w.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH") or shutil.which("chromium")
        )
        page = br.new_page(offline=True, viewport={"width": 1366, "height": 768})
        page.set_default_timeout(10000)
        page.on("pageerror", lambda e: data["errors"].append(str(e)))
        ui = Workbench(page, app / "index.html", {}, out, data)
        node, click = ui.node, ui.click
        try:
            page.goto(ui.app.as_uri())
            click("sample")
            ui.ready()
            expect(node("curve")).to_be_disabled()
            ui.align(2, 2.5)
            original = ui.raw()
            before = time.perf_counter()
            click("curve")
            expect(node("curve-status")).to_contain_text("已采样", timeout=25000)
            data["scan_s"] = round(time.perf_counter() - before, 3)
            data["scan"] = node("curve-status").inner_text()
            data["size"] = node("curve-size").inner_text()
            require("384 × 216" in data["size"] and "跳过" not in data["scan"], str(data))
            ui.clocks(2, 2.5)
            for initial, new in zip(original, ui.raw()):
                compare_stills(initial, new, "曲线采样不应改变主画面")

            def verify(t, expect_hot):
                box = bounds(node("curve-graph"))
                page.mouse.click(
                    box["x"] + 5 + (box["width"] - 10) * t / 8, box["y"] + box["height"] / 2
                )
                ui.ready()
                pos = [float(node("range-" + k).input_value()) for k in "ab"]
                require(abs(pos[0] - t) < 0.01 and abs(pos[1] - pos[0] - 0.5) < 0.001, str(pos))
                displayed = float(node("curve-value").inner_text().split("/")[0].split()[-1])
                require((displayed > 2.5 if expect_hot else displayed == 0), str(displayed))
                frames = []
                for k in "ab":
                    uri = node("frame-" + k).evaluate("""c=>{
                        const x=document.createElement('canvas');x.width=384;x.height=216;
                        const ctx=x.getContext('2d',{alpha:false,willReadFrequently:true});
                        ctx.imageSmoothingQuality='high';ctx.drawImage(c,0,0,384,216);
                        return x.toDataURL();
                    }""")
                    frames.append(decode_png(uri))
                measured = float(difference(*frames).mean())
                require(abs(measured - displayed) <= 0.000501, f"{measured=} {displayed=}")
                data["points"].append(dict(times=pos, displayed=displayed, independent=measured))

            verify(3.5, False)
            verify(4.5, True)
            ui.snap("curve")
            verify(5.5, False)
            click("curve-peak")
            ui.ready()
            peak = float(node("range-a").input_value())
            data["peak_a"] = peak
            require(3.99 < peak < 5.0, "采样峰值未在对应变化区间内")
            click("heat")
            ui.snap("curve-heat")
            click("side")
            click("offset-plus")
            ui.ready()
            expect(node("curve-panel")).not_to_be_visible()
            click("curve")
            expect(node("curve-status")).to_contain_text("正在采样")
            click("curve-close")
            expect(node("curve-panel")).not_to_be_visible()
            click("curve")
            click("unlink")
            expect(node("curve-panel")).not_to_be_visible()
            expect(node("curve")).to_be_disabled()
            node("file-b").set_input_files(app / "samples/portrait.mp4")
            ui.ready()
            ui.align(1, 1)
            expect(node("curve")).to_be_disabled()
            require(not data["errors"], str(data["errors"]))
            data["passed"] = True
        except Exception:
            ui.snap("curve-failure")
            raise
        finally:
            br.close()
            text = json.dumps(data, ensure_ascii=False, indent=2)
            print(text)
            (out / "curve.json").write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, default=Path("test-results/curve"))
    args = parser.parse_args()
    run(args.app.resolve(), args.out.resolve())
