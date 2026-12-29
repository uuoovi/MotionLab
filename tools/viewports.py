"""Optional side-by-side review of two pages at four fixed CSS viewport sizes."""

import argparse
import base64
from datetime import datetime
from html import escape
import io
import json
import os
from pathlib import Path
import sys

from record_page import check, get_browser, parse_target

VIEWS = [("桌面", 1920, 1080), ("笔记本", 1366, 768), ("平板宽度", 768, 1024), ("手机宽度", 390, 844)]
METRICS = """()=>{
  const root=document.scrollingElement || document.documentElement
  return {width:innerWidth,height:innerHeight,scale:devicePixelRatio,
    x:scrollX,y:scrollY,scroll_width:root.scrollWidth,scroll_height:root.scrollHeight,
    content_width:root.clientWidth,overflow_x:Math.max(0,root.scrollWidth-root.clientWidth)}
}"""
STYLE = """
*{box-sizing:border-box}html{font:15px/1.6 "Segoe UI","Microsoft YaHei","Noto Sans CJK SC",sans-serif;background:#f0f2f4;color:#202528}
body{max-width:1440px;margin:0 auto;padding:34px clamp(14px,4vw,68px)}h1,h2,p,figure{margin:0}h1{font-size:clamp(24px,3.4vw,38px)}
h2{font-size:21px}.top,nav,figcaption{display:flex;flex-wrap:wrap;align-items:center;gap:9px;justify-content:space-between}
.wordmark{font:bold 20px/1.2 Arial;letter-spacing:-.6px}.wordmark i{font-weight:900;color:#609932;letter-spacing:-2px;margin-right:5px}
header{margin-top:32px}header p,footer,.muted{color:#556067;font-size:14px}nav{margin:22px 0;justify-content:flex-start;gap:9px}
a{color:#284738;text-decoration:none}nav a{padding:7px 13px;border:1px solid #bbc7c4;border-radius:8px;background:#fafcfc}
article{padding:clamp(12px,2.1vw,28px);background:#fff;border-radius:15px;border:1px solid #d5dadc;margin:22px 0;break-inside:avoid}
article .top{border-bottom:1px solid #d8dfe1;padding-bottom:14px}.pair{display:grid;gap:18px;grid-template-columns:repeat(2,minmax(0,1fr))}
figure{text-align:center}figcaption{margin:16px 0 10px;text-align:left;gap:6px 14px}figcaption span{font-size:13px;color:#535e65}
b{font-weight:650}figcaption b{background:#def1ea;color:#1d654c;border-radius:5px;padding:2px 8px}.b b{background:#eaeaff;color:#553d9b}
img{display:block;max-width:100%;max-height:620px;object-fit:contain;margin:auto;outline:1px solid #0001;border-radius:5px}
.note{margin:16px 0 0;border-radius:7px;padding:10px 13px;background:#f1f4f5;font-size:14px;overflow-wrap:anywhere}
.warn{background:#fff1dc;color:#734715}details{margin-top:14px}summary{font-size:14px;font-weight:600;cursor:pointer;color:#294f42}
details img{margin:14px auto 0}.legend{display:inline-block;min-width:90px;border:1px solid #ccc;border-radius:4px;height:11px;background:linear-gradient(90deg,#0f101b,#362667 3.14%,#93338d 12.55%,#e04167 25.1%,#ff8631 50.2%,#ffce56 75.3%,#fffad5)}
@media(max-width:700px){.pair{grid-template-columns:1fr;gap:0}.note{font-size:13px}figcaption{gap:6px}}
@media print{body{padding:0}nav{display:none}article{break-before:page}article:first-child{break-before:auto}}
"""


def uri(raw):
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


def measure(left, right):
    # Same physical quantity as the workbench. All screenshots have 1:1 CSS pixels.
    import numpy as np
    from PIL import Image

    images = [
        np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"), dtype=np.int16) for raw in (left, right)
    ]
    check(images[0].shape == images[1].shape, "截图尺寸不同，无法逐像素比较。")
    delta = np.abs(images[0] - images[1]).sum(axis=2, dtype=np.uint16)
    stops = np.array(
        [
            [0, 15, 16, 27],
            [8, 54, 38, 103],
            [32, 147, 51, 141],
            [64, 224, 65, 103],
            [128, 255, 134, 49],
            [192, 255, 206, 86],
            [255, 255, 250, 213],
        ]
    )
    colors = np.column_stack(
        [np.interp(np.arange(766) / 3, stops[:, 0], stops[:, ch]) for ch in (1, 2, 3)]
    )
    heat = np.rint(colors).astype(np.uint8)[delta]
    buffer = io.BytesIO()
    Image.fromarray(heat).save(buffer, format="PNG")
    return float(delta.mean() / 3.0), buffer.getvalue()


def capture(browser, address, local, width, height, args):
    ctx = browser.new_context(
        viewport={"width": width, "height": height},
        device_scale_factor=1,
        offline=local or args.offline,
        accept_downloads=False,
        service_workers="block",
        permissions=[],
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
    )
    try:
        page = ctx.new_page()
        page.set_default_timeout(30000)
        reply = page.goto(address, wait_until="load")
        check(reply is None or reply.ok, "页面返回错误，请检查地址与访问权限。")
        page.evaluate(
            "()=>Promise.race([document.fonts.ready.then(()=>true),new Promise(r=>setTimeout(r,5000))])"
        )
        if args.settle_ms:
            page.wait_for_timeout(args.settle_ms)
        page.evaluate('y=>scrollTo({top:y,left:0,behavior:"instant"})', args.y)
        page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r())))")
        if args.after_ms:
            page.wait_for_timeout(args.after_ms)
        before = page.evaluate(METRICS)
        png = page.screenshot(type="png", full_page=False, scale="css")
        metrics = page.evaluate(METRICS)
        check(
            metrics["width"] == width
            and metrics["height"] == height
            and metrics["scale"] == 1
            and (int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big"))
            == (width, height),
            "实际视口或截图大小不符合设置。",
        )
        metrics["stable_position"] = all(before[key] == metrics[key] for key in ("x", "y"))
        return png, metrics
    finally:
        ctx.close()


def figures(group, shots):
    pieces = []
    for side, label, raw in zip("ab", ["A 参考版", "B 开发版"], shots):
        fact = group[side]
        detail = (
            f"Y {fact['y']} px　·　文档 {fact['scroll_width']} × {fact['scroll_height']}"
            f"　·　横向超出 {fact['overflow_x']} px"
        )
        pieces.append(
            f'<figure class="{side}"><figcaption><b>{label}</b><span>{detail}</span></figcaption>'
            f'<img alt="{group["label"]} {label}" src="{uri(raw)}"></figure>'
        )
    return '<div class="pair">' + "".join(pieces) + "</div>"


def section(group, shots, heat):
    caption = f"{group['label']}　{group['width']} × {group['height']}"
    measure_html = ""
    if heat:
        measure_html = f'''<details><summary>查看差异热力图　|　全画面 RGB 平均绝对差 {group["mae"]:.3f} / 255</summary>
        <p class="muted">按原图 {group["width"]} × {group["height"]} 逐像素比较　0 <span class="legend"></span> 255</p>
        <img class="heat" alt="差异热力图" src="{uri(heat)}"></details>'''
    warnings = group["warnings"]
    notices = '<p class="note warn">' + "　".join(map(escape, warnings)) + "</p>" if warnings else ""
    if heat is None:
        notices += '<p class="note">未计算像素差。' + escape(group["skipped"]) + "</p>"
    return f"""<article id="v{group["width"]}"><div class="top"><h2>{caption}</h2><a href="#start">回到顶部 ↑</a></div>
    {figures(group, shots)}{notices}{measure_html}</article>"""


def inspect(browser, args, sources, label, width, height):
    info = {"label": label, "width": width, "height": height, "warnings": [], "mae": None}
    images = []
    for key, (url, local) in zip("ab", sources):
        screenshot, facts = capture(browser, url, local, width, height, args)
        info[key] = facts
        images.append(screenshot)
        k = key.upper()
        if facts["overflow_x"]:
            info["warnings"].append(
                f"{k} 文档比可见区宽 {facts['overflow_x']} px，请复查横向滚动是否符合预期。"
            )
        if facts["y"] != args.y or facts["x"] != 0:
            info["warnings"].append(f"{k} 未到达目标位置，实际 X {facts['x']}、Y {facts['y']} px。")
        if not facts["stable_position"]:
            info["warnings"].append(f"{k} 在截取期间仍在滚动。")
    heat = None
    if not args.compare:
        info["skipped"] = "未指定 --compare，尚未确认两幅截图对应同一事件。"
    elif not all(
        info[k]["stable_position"] and info[k]["y"] == args.y and info[k]["x"] == 0 for k in "ab"
    ):
        info["skipped"] = "实际滚动位置与要求不符或尚未稳定。"
    else:
        info["mae"], heat = measure(*images)
    return info, section(info, images, heat)


def run(args):
    from playwright.sync_api import sync_playwright

    check(0 <= args.y <= 30000000, "滚动位置需要非负整数，且不超过 30000000。")
    check(
        all(0 <= ms <= 30000 for ms in (args.after_ms, args.settle_ms)),
        "等待时长应在 0 到 30000 毫秒内。",
    )
    dst = args.output.resolve()
    summary = dst.with_suffix(".viewports.json")
    check(dst.suffix.lower() == ".html", "目标应以 .html 结尾。")
    check(not dst.exists() and not summary.exists(), "目标报告或同名测量记录已存在，请另起文件名。")
    addresses = [parse_target(arg) for arg in (args.a, args.b)]
    data = {
        "views": [],
        "target_y": args.y,
        "settle_ms": args.settle_ms,
        "after_ms": args.after_ms,
        "compare": args.compare,
    }
    entries = []
    with sync_playwright() as w:
        browser = w.chromium.launch(
            executable_path=get_browser(args.browser), args=["--force-device-scale-factor=1"]
        )
        try:
            data["browser"] = browser.version
            for label, width, height in VIEWS:
                group, html = inspect(browser, args, addresses, label, width, height)
                data["views"].append(group)
                entries.append(html)
                print(f"{label} {width} × {height} 已截取　{len(group['warnings'])} 项提示", flush=True)
        finally:
            browser.close()
    nav = "".join(f'<a href="#v{width}">{width} × {height}</a>' for _, width, height in VIEWS)
    title = "四种视口 · 页面复查"
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    data["exported"] = stamp
    intro = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
    <title>{title} · MotionLab</title><style>{STYLE}</style></head><body id="start">
    <div class="top"><div class="wordmark"><i>///</i> MotionLab</div><span class="muted">{stamp}</span></div>
    <header><h1>{title}</h1><p>目标 Y {args.y} px　·　加载后等待 {args.settle_ms} ms　·　滚动后等待 {args.after_ms} ms　·　设备像素比 1</p></header>
    <nav>{nav}</nav><main>"""
    tail = """</main><footer>这是桌面浏览器的固定视口截图，未模拟真实手机硬件。横向空间超出可见区并不一定是错误。
    页面按顺序独立加载，动态内容、字体与加载时机可能不同。请人工确认动作对应关系，像素差异只帮助定位。
    报告已内嵌全部图片，可单独离线打开。</footer></body></html>"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("x", encoding="utf-8") as f:
        f.writelines([intro, *entries, tail])
    with summary.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print("已生成", dst.name, "和", summary.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="在四种 CSS 视口下测量两页的真实滚动位置、横向空间与画面。"
    )
    parser.add_argument("a", help="参考版 URL 或本地 HTML 路径")
    parser.add_argument("b", help="开发版 URL 或本地 HTML 路径")
    parser.add_argument("--output", type=Path, required=True, help="新建独立 HTML 文件")
    parser.add_argument("--browser", default=os.environ.get("BROWSER_PATH"))
    parser.add_argument("--offline", action="store_true", help="禁止网络访问，本地 HTML 默认开启")
    parser.add_argument("--y", type=int, default=0, help="从文档顶部向下移动的 CSS 像素")
    parser.add_argument("--settle-ms", type=int, default=600, help="页面初始等待")
    parser.add_argument("--after-ms", type=int, default=400, help="滚动后等待")
    parser.add_argument(
        "--compare", action="store_true", help="确认两页在这些位置对应同一事件，并计算 RGB 像素差"
    )
    try:
        run(parser.parse_args())
    except KeyboardInterrupt:
        sys.exit("已中止视口检查。")
    except Exception as exc:
        sys.exit("检查未完成。" + str(exc))
