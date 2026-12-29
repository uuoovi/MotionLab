"""Exercise timing, interrupted pointer gestures and mixed source exports from a real browser."""

import argparse
import json
import os
from pathlib import Path
import shutil
import tempfile
import time

from playwright.sync_api import expect, sync_playwright
from checks.ui import Workbench, bounds
from checks.measure import compare_stills, decode_png, require
from media.read_frame import read_frame


def run(app, out):
    out.mkdir(parents=True, exist_ok=True)
    result = {"passed": False, "errors": [], "requests": [], "evidence": []}
    with sync_playwright() as w, tempfile.TemporaryDirectory(dir=out) as temp:
        br = w.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH") or shutil.which("chromium")
        )
        ctx = br.new_context(
            offline=True, accept_downloads=True, viewport={"width": 1366, "height": 768}
        )
        ctx.set_default_timeout(9000)
        ctx.on("weberror", lambda e: result["errors"].append(str(e.error)))
        ctx.on(
            "request",
            lambda r: result["requests"].append(r.url)
            if r.url.startswith(("http:", "https:"))
            else None,
        )
        p = ctx.new_page()
        ui = Workbench(p, app / "index.html", {}, out, result)
        click, node = ui.click, ui.node

        def same_codes(code):
            pair = ui.raw()
            frames = [read_frame(im) for im in pair]
            require(frames == [code, code], f"期望两侧均为 {code}，读取到 {frames}")
            return pair

        def download(key, name):
            with p.expect_download() as f:
                click(key)
            path = out / name
            f.value.save_as(path)
            return path

        def drag():
            box = bounds(node("picture-b"))

            def pos(x, y):
                return box["x"] + box["width"] * x / 640, box["y"] + box["height"] * y / 360

            p.mouse.move(*pos(224, 176))
            p.mouse.down()
            p.mouse.move(*pos(304, 256), steps=8)

        def go(t):
            box = node("curve-graph").bounding_box()
            p.mouse.click(box["x"] + 5 + (box["width"] - 10) * t / 8, box["y"] + box["height"] / 2)

        try:
            p.goto(ui.app.as_uri())
            click("sample")
            ui.ready()
            result["uncommitted_time"] = {}
            for linked in [False, True]:
                ui.set_time("a", 1.25)
                ui.set_time("b", 1.75)
                if linked:
                    click("align")
                node("time-b").fill("5.000")
                drag()
                p.mouse.up()
                ui.clocks(4.5 if linked else 1.25, 5)
                expect(node("editor")).not_to_be_visible()
                expect(node("toast")).to_contain_text("核对画面")
                frames = [read_frame(im) for im in ui.raw()]
                require(frames == ([108, 108] if linked else [30, 108]), "时间码输入被框选吞掉")
                result["uncommitted_time"]["linked" if linked else "solo"] = frames
                if linked:
                    ui.snap("time-before-drawing")
                drag()
                p.mouse.up()
                expect(node("editor")).to_be_visible()
                expect(node("edit-times")).to_contain_text("00:05.000")
                p.keyboard.press("Escape")
                click("discard-now")
                expect(node("editor")).not_to_be_visible()
                if linked:
                    click("unlink")
            node("time-b").fill("3.000")
            p.keyboard.press("Control+s")
            ui.clocks(4.5, 3)
            expect(node("toast")).to_contain_text("保存项目")
            node("time-b").fill("xyz")
            drag()
            p.mouse.up()
            ui.clocks(4.5, 3)
            expect(node("editor")).not_to_be_visible()
            expect(node("toast")).to_contain_text("时间格式无效")
            ui.set_time("a", 0.02)
            ui.set_time("b", 0.519)
            ui.clocks(0.02, 0.519)
            same_codes(0)
            expect(node("align-starts")).to_contain_text("+0.500")
            ui.snap("one-millisecond")
            click("align-starts")
            ui.clocks(0, 0.50)
            result["calibrated"] = []
            click("heat")
            for t in [1, 2.125, 3.5, 4.5, 5, 6.5]:
                ui.set_time("a", t)
                ui.clocks(t, t + 0.5)
                same_codes(round(t * 24))
                mean = float(node("mae").inner_text())
                require((mean > 3 if t == 4.5 else mean == 0), "帧起点对齐结果异常")
                result["calibrated"].append([t, t + 0.5, round(t * 24), mean])
            click("curve")
            expect(node("curve-status")).to_contain_text("已采样", timeout=35000)
            click("wipe")
            result["quick_seeks"] = []
            for i in range(4):
                points = [pos + i / 8 for pos in [1, 2.5, 4.5]]
                begin = time.perf_counter()
                for val in points:
                    go(val)
                ms = round(1000 * (time.perf_counter() - begin), 1)
                last = points[-1]
                ui.clocks(last, last + 0.5)
                same_codes(round(last * 24))
                result["quick_seeks"].append(
                    {"clicked": points, "elapsed_ms": ms, "landed": node("time-a").input_value()}
                )
            ui.snap("rapid-seeks")
            node("curve-graph").focus()
            for _ in range(3):
                p.keyboard.press("ArrowLeft")
            ui.clocks(4.5, 5)
            same_codes(108)
            click("joint-play")
            expect(node("video-a")).to_have_js_property("paused", False)
            go(4.5)
            ui.clocks(4.5, 5)
            first = same_codes(108)
            click("curve-close")
            click("heat")
            drag()
            p.keyboard.press("a")
            ui.clocks(4.5, 5)
            same_codes(108)
            p.mouse.up()
            expect(node("editor")).to_be_visible()
            expect(node("region-mae")).to_contain_text("120.994")
            click("clear-box")
            node("observation").fill("蓝色块遮住标题末尾")
            drag()
            p.keyboard.press("Escape")
            p.mouse.up()
            expect(node("editor")).to_be_visible()
            expect(node("region-b")).not_to_be_visible()
            drag()
            p.keyboard.press("Control+Enter")
            p.mouse.up()
            expect(node("editor")).not_to_be_visible()
            expect(node("count")).to_have_text("1")
            result["gesture"] = ui.live_region()
            original = download("save-project", "held-pointer.motionlab.json")
            issue = json.loads(original.read_text(encoding="utf-8"))["issues"][0]
            require(
                issue["rect"] and abs(issue["local"]["mae"] - 120.9941667) < 0.0001, "未保存拖动中的标记"
            )
            for k, im in zip("ab", first):
                compare_stills(im, decode_png(issue[k]["image"]), "拖动中保存的画面")
            ui.snap("held-pointer")
            click("offset-plus")
            ui.ready()
            node("project-input").set_input_files(original)
            expect(node("project-keep")).to_be_visible()
            click("project-cancel")
            expect(node("project-dialog")).not_to_be_visible()
            click("swap")
            click("mark")
            node("observation").fill("交换方向后的对照")
            click("save")
            click("export")
            node("export-scope").select_option("current")
            expect(node("export-ids")).to_have_text("将导出 #02")
            expect(node("export-current")).to_contain_text("B.mp4")
            click("export")
            p.locator('[data-jump="1"]').click()
            expect(node("archive")).to_be_visible()
            click("export")
            expect(node("export-scope")).to_have_value("all")
            expect(node("export-ids")).to_have_text("将导出 #01、#02")
            node("export-scope").select_option("current")
            expect(node("export-warning")).to_contain_text("不包含正在查看的 #01")
            node("export-scope").select_option("selected")
            expect(node("export-ids")).to_have_text("将导出 #01")
            ui.snap("review-export")
            report = download("download", "archived-only.html")
            q = ctx.new_page()
            q.goto(report.as_uri())
            ids = q.locator("article").evaluate_all("list=>list.map(x=>x.dataset.id)")
            require(ids == ["1"], f"输出了意料之外的条目 {ids}")
            result["exported"] = ids
            for k, im in zip("ab", first):
                compare_stills(im, decode_png(q.locator(".shot-" + k).get_attribute("src")), "回看导出")
            q.close()
            click("export")
            click("copy")
            text = node("agent-text").input_value()
            require("#01" in text and "#02" not in text, "文本与 HTML 的范围不同")
            click("close-agent")
            click("back-current")
            ui.ready()
            click("export")
            # Use File objects from the real browser file picker to construct a drop.
            # The input lives on a test-only element, never in a product code path.
            files = p.evaluate_handle("""()=>{const el=document.createElement('input');
                el.type='file';el.multiple=true;return el}""").as_element()
            files.set_input_files([app / "samples/A.mp4", app / "samples/portrait.mp4"])
            drop = files.evaluate_handle("""el=>{const transfer=new DataTransfer();
                for(const file of el.files)transfer.items.add(file);return transfer}""")
            node("screen-a").dispatch_event("drop", {"dataTransfer": drop})
            expect(node("name-b")).to_have_text("portrait.mp4")
            ui.ready()
            expect(node("export-list")).not_to_be_visible()
            click("export")
            expect(node("export-warning")).to_contain_text("2 条其他视频")
            result["drop"] = node("export-warning").inner_text()
            ui.snap("drag-replace")
            p.close()
            p = ui.page = ctx.new_page()
            p.goto(ui.app.as_uri())
            paths = [Path(temp) / f"同源{n}.mp4" for n in ["参考", "开发"]]
            for path in paths:
                shutil.copyfile(app / "samples/A.mp4", path)
            node("pair-input").set_input_files(paths)
            ui.ready()
            ui.align(4, 4)
            saved = download("save-project", "twins.motionlab.json")

            def bind(group, names):
                node("project-input").set_input_files(saved)
                expect(node("bind-panel")).to_be_visible()
                node("bind-input").set_input_files(group)
                expect(node("project-resume")).to_be_enabled()
                for k, name in zip("ab", names):
                    expect(node("bind-state-" + k)).to_contain_text(name)
                click("project-resume")
                expect(node("project-dialog")).not_to_be_visible()
                ui.clocks(4, 4)
                same_codes(96)
                live = [node("name-" + k).inner_text() for k in "ab"]
                require(live == names, "文件内容相同时角色被覆盖")
                return live

            result["reversed"] = bind(paths[::-1], [x.name for x in paths])
            ui.snap("identical-content")
            renamed = [x.rename(x.with_name(f"另存为{i}.mp4")) for i, x in enumerate(paths)]
            result["renamed"] = bind(renamed, [x.name for x in renamed])
            result["one_file"] = bind(renamed[:1], [renamed[0].name] * 2)
            require(not result["errors"] and not result["requests"], str(result))
            result["passed"] = True
        except Exception:
            ui.snap("resilience-failure")
            raise
        finally:
            br.close()
            s = json.dumps(result, ensure_ascii=False, indent=2)
            (out / "resilience.json").write_text(s + "\n", encoding="utf-8")
            print(s)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, default=Path("test-results/resilience"))
    args = parser.parse_args()
    run(args.app.resolve(), args.out.resolve())
