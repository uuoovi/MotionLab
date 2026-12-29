"""Public MotionLab UI only. Each observation comes from a visible control or screenshot."""

import re

from PIL import Image
from playwright.sync_api import expect

from .measure import (
    PATCH,
    SHIFT,
    SIZE,
    TRUTH,
    compare_stills,
    decode_png,
    difference,
    number,
    region_relative,
    require,
)


def clock(value):
    parts = value.strip().split(":")
    require(len(parts) in (2, 3), f"无法读出时间码 {value!r}")
    return sum(float(n) * 60**i for i, n in enumerate(reversed(parts)))


def offset_text(text, offset):
    value = text.replace("−", "-").replace("＋", "+").replace("－", "-")
    sign = r"\+" if offset > 0 else "-" if offset < 0 else "[-+±]?"
    wanted = sign + r"\s*" + re.escape(f"{abs(offset):.3f}") + r"(?!\d)"
    require(re.search(wanted, value), f"未见偏移 {offset:+.3f}，实际 {text[:180]!r}")


def bounds(node, aspect=None):
    expect(node).to_be_visible()
    node.scroll_into_view_if_needed()  # wait for a stable element before reading its geometry
    box = node.bounding_box()
    require(box and box["width"] > 0 and box["height"] > 0, "画面或矩形不可见")
    if aspect:
        require(
            abs(box["width"] - box["height"] * aspect) < 3,
            f"画面显示未保持原始比例 {aspect}，实际 {box}",
        )
    return box


def region(frame, marker, expected, aspect):
    bounds(marker)
    # Read both after scrolling. Otherwise viewport coordinates could refer to different offsets.
    media = bounds(frame, aspect)
    return region_relative(media, marker.bounding_box(), expected)


def png(node):
    return decode_png(node.evaluate("canvas => canvas.toDataURL('image/png')"))


class Workbench:
    def __init__(self, page, app, files, out, result):
        self.page, self.app, self.files, self.out = page, app, files, out
        self.result = result
        self.sources = ("A", "B")

    def node(self, name):
        return self.page.locator("#" + name)

    def click(self, name):
        self.node(name).click()

    def snap(self, stem, page=None):
        target = page or self.page
        name = stem + ".jpg"
        target.screenshot(
            path=self.out / name, animations="disabled", quality=92, full_page=page is not None
        )
        self.result["evidence"].append(name)

    def ready(self):
        expect(self.node("mark")).to_be_visible()
        expect(self.node("mark")).to_be_enabled()
        for side in "ab":
            video = self.node("video-" + side)
            require(
                video.evaluate("v => v.paused && !v.seeking && v.readyState >= 2"),
                f"{side.upper()} 尚在播放或定位，截取已可用",
            )

    def load(self, a="A", b="B"):
        self.page.goto(self.app.as_uri())
        self.sources = a, b
        self.node("pair-input").set_input_files([self.files[a], self.files[b]])
        self.ready()
        self.side()
        for side, source in zip("ab", self.sources):
            expected = (
                TRUTH["frames"] / TRUTH["fps"] + (SHIFT if source == "B" else 0)
                if source != "portrait"
                else TRUTH["portrait"]["frames"] / TRUTH["fps"]
            )
            duration = self.node("video-" + side).evaluate("v => v.duration")
            require(abs(duration - expected) < 0.01, f"{side} 的时长错误 {duration}, 应为 {expected}")
        expect(self.node("heat")).to_be_disabled()

    def set_time(self, side, t, wait=True):
        box = self.node("time-" + side)
        box.fill(str(t))
        box.press("Enter")
        if wait:
            self.ready()
            actual = clock(box.input_value())
            require(abs(actual - t) < 0.0011, f"{side} 定位错误 {actual}，应为 {t}")

    def clocks(self, a, b):
        self.ready()
        actual = [clock(self.node("time-" + s).input_value()) for s in "ab"]
        require(
            max(abs(actual[0] - a), abs(actual[1] - b)) < 0.0011, f"时间码 {actual} 和目标 {[a, b]} 不符"
        )
        offset_text(self.node("offset").inner_text(), b - a)

    def align(self, a, b):
        self.set_time("a", a)
        self.set_time("b", b)
        self.click("align")
        self.clocks(a, b)
        expect(self.node("unlink")).to_be_visible()

    def gap(self, side, t, stem):
        other = "b" if side == "a" else "a"
        self.set_time(side, t, wait=False)
        msg = self.node("missing-" + other)
        expect(msg).to_be_visible()
        expect(msg).to_contain_text("无对应画面")
        expect(self.node("mark")).to_be_disabled()
        expect(self.node("heat")).to_be_disabled()
        expect(self.node("heatmap")).not_to_be_visible()
        self.snap(stem)

    def side(self):
        if self.node("heatmap").is_visible():
            self.click("side")
        for s in "ab":
            expect(self.node("frame-" + s)).to_be_visible()

    def raw(self):
        return tuple(png(self.node("frame-" + s)) for s in "ab")

    def frames(self, a, b):
        self.clocks(a, b)
        pair = self.raw()
        stamps = [number(im, t, src) for im, t, src in zip(pair, (a, b), self.sources)]
        return pair, stamps

    def printed_numbers(self, pair, stem):
        """Put the two on-screen FRAME labels side by side without redrawing any numbers."""
        width, height = 192, 50
        strip = Image.new("RGB", (width * 2, height))
        for i, image in enumerate(pair):
            strip.paste(image.crop((0, image.height - height, width, image.height)), (width * i, 0))
        filename = stem + "-frames.png"
        strip.save(self.out / filename)
        self.result["evidence"].append(filename)
        return filename

    def measure(self, a, b, stem):
        self.set_time("a", a)
        pair, stamps = self.frames(a, b)
        delta = difference(*pair)
        expect(self.node("heat")).to_be_enabled()
        self.click("heat")
        expect(self.node("heatmap")).to_be_visible()
        expect(self.node("mae")).to_be_visible()
        heat = png(self.node("heatmap"))
        require(heat.size == SIZE, f"热力图分辨率 {heat.size}，应为 {SIZE}")
        readout = self.node("mae").inner_text()
        match = re.search(r"\d+\.\d{3,}", readout)
        require(match, f"未能读出至少三位小数的 MAE，界面文字 {readout!r}")
        info = {
            "seconds": [a, b],
            "frame_numbers": stamps,
            "displayed": float(match[0]),
            "mae": float(delta.mean()),
            "heatmap_px": list(heat.size),
            "printed_numbers": self.printed_numbers(pair, stem),
        }
        self.snap(stem)
        require(abs(info["mae"] - info["displayed"]) <= 0.000501, f"独立 MAE 与界面显示不符 {info}")
        self.side()
        return info, pair, heat

    def live_region(self, expected=PATCH, aspect=SIZE[0] / SIZE[1]):
        return region(self.node("frame-b"), self.node("region-b"), expected, aspect)

    def annotate(self, text, rect=PATCH, aspect=SIZE[0] / SIZE[1]):
        self.click("mark")
        expect(self.node("observation")).to_be_visible()
        image = bounds(self.node("frame-b"), aspect)
        x, y, w, h = rect
        px = image["x"] + x * image["width"]
        py = image["y"] + y * image["height"]
        self.page.mouse.move(px, py)
        self.page.mouse.down()
        self.page.mouse.move(px + w * image["width"], py + h * image["height"], steps=8)
        self.page.mouse.up()
        relative = self.live_region(rect, aspect)
        for name, value in zip(("observation", "expected", "keep", "retest"), text, strict=True):
            self.node(name).fill(value)
        return relative

    def save(self):
        self.click("save")
        expect(self.node("observation")).not_to_be_visible()
        self.ready()

    def jump(self, record):
        row = self.page.locator(f'[data-jump="{record}"]')
        if not row.is_visible():
            self.click("issues")
        row.click()
        self.ready()

    def report(self, stem, evidence):
        """Read downloaded file in another offline tab. Validate pixels, text and geometry."""
        self.click("export")
        with self.page.expect_download() as download:
            self.click("download")
        path = self.out / f"{stem}.html"
        download.value.save_as(path)
        self.result["evidence"].append(path.name)
        report = self.page.context.new_page()
        try:
            report.goto(path.resolve().as_uri())
            expect(report.locator("article[data-id]")).to_have_count(len(evidence))
            rectangles = []
            for i, (pair, rect, fields, times) in enumerate(evidence, 1):
                entry = report.locator(f'article[data-id="{i}"]')
                text = entry.inner_text()
                for value in fields:
                    require(value in text, f"报告 #{i} 缺少批注 {value}")
                for t in times:
                    require(f"{t:06.3f}" in text, f"报告 #{i} 缺少时间 {t:.3f}")
                offset_text(text, times[1] - times[0])
                for side, reference in zip("ab", pair):
                    image = entry.locator("img.shot-" + side)
                    expect(image).to_be_visible()
                    captured = decode_png(image.get_attribute("src"))
                    compare_stills(reference, captured, f"报告 #{i} 图 {side}")
                    bounds(image, captured.width / captured.height)
                rectangles.append(
                    region(
                        entry.locator("img.shot-b"),
                        entry.locator(".region"),
                        rect,
                        pair[1].width / pair[1].height,
                    )
                )
            self.snap(stem + "-review", page=report)
            return rectangles
        finally:
            report.close()
