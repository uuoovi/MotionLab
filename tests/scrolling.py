"""Two different scroll rates, two offsets, one offline work order."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil

from playwright.sync_api import expect, sync_playwright

from checks.ui import Workbench
from checks.measure import compare_stills, decode_png, difference, require
from media.stations import path, read_code, scroll, verify

SIZE = (1366, 768)
ASPECT = SIZE[0] / SIZE[1]

# Author's observations from the recorded page. No copy goes into the product.
NOTES = [
    (
        "【样例批注】第二站标题“星尘之路”的末字“路”在 B 只剩左半边，A 中四个字都完整。",
        "让“路”的右侧笔画完整露出，整行标题与图 #01 A 一致。",
        "保留字号、行距、标题左边距和随滚动出场的运动。右侧 02 和圆形图案保持原位。",
        "用 1366 × 768 视口滚到 620 px，对照图 #01。向前、向后各滚一小段，确认“路”在经过该位置时也完整。",
    ),
    (
        "【样例批注】第三站“北极光带”的 03 下方，A 的实心圆是明亮的青色，B 中圆面暗到接近背景。",
        "让圆面恢复图 #02 A 中的明亮青色，和深色背景清楚分开。",
        "保留外圈、数字 03、实心圆的大小、位置和随滚动移动的轨迹。不要改动左侧标题。",
        "用 1366 × 768 视口滚到 1240 px，对照图 #02，再上下滚动查看圆面颜色。原录屏在此处须重新对齐到 A 4.000 秒与 B 5.000 秒。",
    ),
]
TARGETS = [
    ((1.6, 2.16), [40, 54], 620, (389, 162, 139, 142)),
    ((4.0, 5.0), [100, 125], 1240, (1024, 250, 225, 222)),
]


def run(app, out):
    out.mkdir(parents=True, exist_ok=True)
    folder = app / "samples/三站夜航"
    info = {
        "passed": False,
        "evidence": [],
        "errors": [],
        "requests": [],
        "media": verify(folder),
        "issues": [],
    }
    records = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH") or shutil.which("chromium")
        )
        info["browser"] = browser.version
        ctx = browser.new_context(
            offline=True, accept_downloads=True, viewport={"width": 1366, "height": 768}
        )
        ctx.set_default_timeout(15000)
        ctx.on("weberror", lambda e: info["errors"].append(str(e.error)))
        ctx.on(
            "request",
            lambda r: info["requests"].append(r.url) if r.url.startswith(("http:", "https:")) else None,
        )
        p = ctx.new_page()
        ui = Workbench(p, app / "index.html", {}, out, info)
        node, click = ui.node, ui.click

        def read_pair(a, b, expected):
            ui.clocks(a, b)
            pair = ui.raw()
            actual = [read_code(img) for img in pair]
            require(actual == expected, f"帧号不符 {actual}，应为 {expected}")
            return pair, {
                "seconds": [a, b],
                "offset": round(b - a, 3),
                "frames": actual,
                "scroll_px": [scroll(k, n) for k, n in zip("AB", actual)],
            }

        try:
            p.goto(ui.app.as_uri())
            with p.expect_file_chooser() as files:
                click("choose")
            files.value.set_files([path(folder, k) for k in "AB"])
            ui.ready()
            for i, (times, frames, y, box) in enumerate(TARGETS):
                if i:
                    ui.set_time("a", times[0])
                    _, mismatch = read_pair(4, 4.56, [100, 114])
                    require(
                        mismatch["scroll_px"][0] != mismatch["scroll_px"][1],
                        "画面滚动位置未出现预期偏离",
                    )
                    info["before_realign"] = mismatch
                    ui.snap("different-scroll-positions")
                    click("unlink")
                ui.align(*times)
                pair, observation = read_pair(*times, frames)
                require(observation["scroll_px"] == [y, y], "滚动位置未对齐")
                click("heat")
                expect(node("heatmap")).to_be_visible()
                delta = difference(*pair)
                mae = float(node("mae").inner_text())
                require(abs(mae - delta.mean()) <= 0.000501, "像素差数值不符")
                observation["mae"] = float(delta.mean())
                ui.snap(f"aligned-{i + 1}")
                x, top, w, h = box
                rect = x / SIZE[0], top / SIZE[1], w / SIZE[0], h / SIZE[1]
                observation["box_relative"] = ui.annotate(NOTES[i], rect, ASPECT)
                local = float(node("region-mae").inner_text())
                require(local > mae, "框选区域未包含预期变化")
                # Check all four edges against known physical coordinates.
                x0, y0, rw, rh = observation["box_relative"]
                edges = [
                    round(x0 * SIZE[0]),
                    round(y0 * SIZE[1]),
                    round((x0 + rw) * SIZE[0]),
                    round((y0 + rh) * SIZE[1]),
                ]
                require(edges == [x, top, x + w, top + h], "框选的像素范围与观察位置不同")
                observed = float(delta[top : top + h, x : x + w].mean())
                require(abs(local - observed) <= 0.000501, "框内均差与原图计算结果不符")
                observation["independent_local_mae"] = observed
                observation["displayed_local_mae"] = local
                ui.snap(f"issue-{i + 1}")
                ui.save()
                records.append((pair, rect, NOTES[i], times))
                info["issues"].append(observation)
            ui.jump(1)
            ui.clocks(*records[0][3])
            for before, after in zip(records[0][0], ui.raw()):
                compare_stills(before, after, "重新对齐后回看第一条")
            info["revisit"] = ui.live_region(records[0][1], ASPECT)
            ui.snap("restored-first")
            with p.expect_download() as f:
                click("save-project")
            saved = out / "三站夜航.motionlab.json"
            f.value.save_as(saved)
            data = json.loads(saved.read_text(encoding="utf-8"))
            for rec, (pair, rect, fields, times) in zip(data["issues"], records, strict=True):
                require(rec["offset"] == round(times[1] - times[0], 3), "项目中的原始偏移已改变")
                for k, original in zip("ab", pair):
                    compare_stills(original, decode_png(rec[k]["image"]), "项目中的截图")
            info["exported_boxes"] = ui.report("scrolling", records)
            info["report_sha256"] = sha256((out / "scrolling.html").read_bytes()).hexdigest()
            if not node("copy").is_visible():
                click("export")
            click("copy")
            expect(node("agent-text")).to_be_visible()
            text = node("agent-text").input_value()
            for i, fields in enumerate(NOTES):
                require(
                    f"图 #0{i + 1} A / B" in text and all(s in text for s in fields),
                    "给开发 Agent 的说明不完整",
                )
            (out / "三站夜航-给开发 Agent.txt").write_text(text, encoding="utf-8-sig")
            click("close-agent")
            require(not info["requests"] and not info["errors"], "有外部请求或浏览器错误")
            info["passed"] = True
        finally:
            if not info["passed"]:
                ui.snap("interrupted")
            browser.close()
            (out / "scrolling.json").write_text(
                json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
            )
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(args.app.resolve(), args.out.resolve())
