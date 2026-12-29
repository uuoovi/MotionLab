"""Reopen standalone viewport reports and independently verify real page pixels."""

import argparse
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
from playwright.sync_api import sync_playwright, expect
import numpy as np
from checks.measure import require, decode_png, difference


def run(app, out):
    out.mkdir(exist_ok=True, parents=True)
    source = app / "tests/scroll-demo.html"
    data = {"passed": False, "evidence": [], "requests": [], "errors": [], "mae": {}}

    def capture(dev, tag, compare):
        dest = out / (tag + ".html")
        cmd = [
            sys.executable,
            "-B",
            str(app / "tools/viewports.py"),
            str(source),
            str(dev),
            "--output",
            str(dest),
            "--y",
            "800",
            "--settle-ms",
            "70",
            "--after-ms",
            "120",
            "--offline",
        ]
        if compare:
            cmd.append("--compare")
        job = subprocess.run(cmd, timeout=90, capture_output=True, text=True)
        require(job.returncode == 0, job.stderr)
        print(tag, job.stdout, flush=True)
        data["evidence"].extend([dest.name, tag + ".viewports.json"])
        return dest, json.loads(dest.with_suffix(".viewports.json").read_text(encoding="utf-8"))["views"]

    with tempfile.TemporaryDirectory(prefix="网页 实测 ") as work:
        original = source.read_text(encoding="utf-8")
        revised = Path(work) / "开发版.html"
        # Use real CSS clipping and horizontal document overflow only at narrow widths.
        revised.write_text(
            original.replace(
                "</style>",
                """
        @media(max-width:430px){
            h1{max-width:31vmin;overflow:hidden}
            body::after{content:"";position:absolute;top:850px;left:0;width:calc(100vw + 48px);height:1px}
        }</style>""",
            ),
            encoding="utf-8",
        )
        before, measurements = capture(revised, "narrow", True)
        short = Path(work) / "长度不足.html"
        short.write_text(original.replace("2200px + 100vh", "240px + 100vh"), encoding="utf-8")
        missing, gaps = capture(short, "different-scroll", True)
        unconfirmed, unchecked = capture(revised, "without-comparison", False)
    with sync_playwright() as w:
        br = w.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH") or shutil.which("chromium")
        )
        p = br.new_page(offline=True, java_script_enabled=False, viewport={"width": 1366, "height": 930})
        p.on(
            "request",
            lambda r: data["requests"].append(r.url)
            if not r.url.startswith(("file:", "data:"))
            else None,
        )
        p.on("pageerror", lambda e: data["errors"].append(str(e)))

        def shoot(selector, tag):
            p.locator(selector).screenshot(path=out / (tag + ".jpg"), quality=92)
            data["evidence"].append(tag + ".jpg")

        try:
            p.goto(before.as_uri())
            expect(p.locator("article")).to_have_count(4)
            sizes = [(1920, 1080), (1366, 768), (768, 1024), (390, 844)]
            for (width, height), group in zip(sizes, measurements, strict=True):
                article = p.locator(f"article#v{width}")
                expect(article).to_be_visible()
                imgs = [
                    decode_png(article.locator(sel).get_attribute("src"))
                    for sel in (".a img", ".b img", "img.heat")
                ]
                require(all(i.size == (width, height) for i in imgs), "报告应保留真实全幅视口")
                delta = difference(*imgs[:2])
                actual = float(delta.mean())
                data["mae"][width] = actual
                require(abs(actual - group["mae"]) < 1e-8, "报告读数不符")
                expect(article.locator("summary")).to_contain_text(f"{actual:.3f}")
                require(group["a"]["y"] == group["b"]["y"] == 800, "未准确滚动到目标位置")
                heat = np.asarray(imgs[2], dtype=np.int16)
                marked = np.any(heat != [15, 16, 27], axis=2)
                require(not np.any(marked & (delta == 0)), "热力图错误高亮")
                require(np.all(marked[delta > 1]), "热力图遗漏变化区域")
                if width == 390:
                    require(
                        actual > 0 and group["b"]["overflow_x"] == 48 and group["a"]["overflow_x"] == 0,
                        str(group),
                    )
                    expect(article.locator(".warn")).to_contain_text("48 px")
                    article.locator("summary").click()
                    shoot("#v390", "narrow-open")
                else:
                    require(actual == 0 and not group["warnings"], str(group))
            p.goto(missing.as_uri())
            expect(p.locator("img.heat")).to_have_count(0)
            for group in gaps:
                require(
                    group["mae"] is None and group["b"]["y"] == 240 and group["warnings"], str(group)
                )
            shoot("#v1366", "different-scroll")
            p.goto(unconfirmed.as_uri())
            expect(p.locator("img.heat")).to_have_count(0)
            require(
                len(unchecked) == 4 and all(g["mae"] is None for g in unchecked),
                "未确认对应事件时不进行像素比较",
            )
            p.set_viewport_size({"width": 375, "height": 812})
            for file in [before, unconfirmed]:
                p.goto(file.as_uri())
                require(
                    p.evaluate("document.documentElement.scrollWidth<=innerWidth"), "手机复查页横向溢出"
                )
            require(not data["requests"] and not data["errors"], str(data))
            data["passed"] = True
        except Exception:
            p.screenshot(path=out / "viewports-failure.jpg")
            raise
        finally:
            br.close()
            s = json.dumps(data, ensure_ascii=False, indent=2)
            print(s)
            (out / "viewports.json").write_text(s + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, default=Path("test-results/viewports"))
    args = parser.parse_args()
    run(args.app.resolve(), args.out.resolve())
