"""UI-level T1–T5. The time anchors and regions here are only for the supplied fixtures."""

import re

from playwright.sync_api import expect

from .measure import (
    FPS,
    PATCH,
    SHIFT,
    SIZE,
    TRUTH,
    compare_stills,
    difference,
    number,
    regional_means,
    require,
)
from .ui import bounds

SEGMENT = (1.25, 2.25, 3.5)
TITLE = (
    "样例批注：B 的蓝色方块遮住 Forms 右端，末尾的 s 不可见。",
    "让 Forms 整词可见，标题右端与 A 一致。",
    "保留两行标题的排版、右侧橙色造型及其运动。",
    "对齐两侧 FRAME 108，检查右端，并播放前后片段复查。",
)


def t1(ui, result):
    """A versus a renamed second copy of A. A dropped or stale seek must not score zero."""
    ui.load("A", "copy")
    ui.align(0, 0)
    result["points"] = []
    for t in SEGMENT:
        point, pair, _ = ui.measure(t, t, f"T1-{t:.2f}")
        point["peak_pixel_mae"] = float(difference(*pair).max())
        result["points"].append(point)
        require(point["peak_pixel_mae"] == 0, f"同片像素不一致 {point}")
    ui.snap("T1-side")


def t2(ui, result):
    """Measure the same three anchors before and after calibration; reverse input order."""
    ui.load()
    ui.align(0, 0)
    result.update(before=[], after=[])
    for t in SEGMENT:
        point, _, _ = ui.measure(t, t, f"T2-before-{t:.2f}")
        result["before"].append(point)
        left, right = point["frame_numbers"]
        require(abs((left - right) - SHIFT * FPS) <= 1, "未校准的两段视频应相差 12 帧")
    ui.click("unlink")
    expect(ui.node("heat")).to_be_disabled()
    ui.align(SEGMENT[0], SEGMENT[0] + SHIFT)
    for t, baseline in zip(SEGMENT, result["before"]):
        point, _, _ = ui.measure(t, t + SHIFT, f"T2-after-{t:.2f}")
        result["after"].append(point)
        left, right = point["frame_numbers"]
        require(abs(left - right) <= 1, f"校准后两侧差距超过 1 帧 {point}")
        require(point["mae"] < baseline["mae"], f"校准后差异未下降 {point}")
    ui.snap("T2-aligned")
    ui.load("B", "A")
    ui.align(2.75, 2.25)
    point, _, _ = ui.measure(2.75, 2.25, "T2-reverse")
    result["reverse"] = point
    require(abs(point["frame_numbers"][0] - point["frame_numbers"][1]) <= 1, "对调后没有对齐")
    ui.gap("a", 0.125, "T2-before-start")
    result["boundary"] = []
    for t in (SHIFT, 8.375):
        ui.set_time("a", t)
        _, stamps = ui.frames(t, t - SHIFT)
        require(abs(stamps[0] - stamps[1]) <= 1, f"边界恢复失败 {stamps}")
        result["boundary"].append({"seconds": [t, t - SHIFT], "frame_numbers": stamps})
    ui.snap("T2-last")


def t3(ui, result):
    """The known patch must stand out in the actual difference image and heatmap."""
    ui.load()
    ui.align(3.5, 4.0)
    baseline, clean, cool = ui.measure(3.5, 4.0, "T3-control")
    sample, pair, hot = ui.measure(4.5, 5.0, "T3-heat")
    base = regional_means(difference(*clean))
    actual = regional_means(difference(*pair))
    # Compare the two rendered heatmaps directly. No assumptions about the colour palette.
    thermal = regional_means(difference(cool, hot))
    result.update(
        rect_xywh=TRUTH["rect"],
        baseline=baseline,
        sample=sample,
        control_inside=base["inside"],
        **actual,
        heatmap_change=thermal,
    )
    require(
        actual["inside"] > actual["outside"] and actual["inside"] > base["inside"],
        f"遮挡框内的差异未能超过两个对照 {result}",
    )
    require(thermal["inside"] > thermal["outside"], f"热图没有突出遮挡框 {thermal}")
    for name, image in zip(("A", "B", "heatmap"), (*pair, hot)):
        filename = f"T3-{name}.png"
        image.save(ui.out / filename)
        result["evidence"].append(filename)
    ui.snap("T3-side")
    result["region_1366"] = ui.annotate(TITLE)
    ui.snap("T3-mark-1366")
    ui.page.set_viewport_size({"width": 1920, "height": 1080})
    result["region_1920"] = ui.live_region()
    ui.snap("T3-mark-1920")
    ui.save()
    result["export_regions"] = ui.report("T3-export", [(pair, PATCH, TITLE, (4.5, 5.0))])


def t4(ui, result):
    """Dispatch all seek inputs and a real button click in a single JS task."""
    ui.load()
    ui.align(1.25, 1.75)
    result["rapid_seek"] = ui.page.evaluate(
        """times => {
        const slider = document.querySelector('#range-a');
        const mark = document.querySelector('#mark');
        const attempts = [];
        for (const t of times) {
            slider.value = String(t);
            slider.dispatchEvent(new Event('input', {bubbles:true}));
            attempts.push({requested:t, actual:Number(slider.value), blocked:mark.disabled});
        }
        mark.click();
        return attempts;
    }""",
        [0.5, 6.25, 4.5],
    )
    require(
        all(item["blocked"] for item in result["rapid_seek"]),
        f"定位未完成时可截取 {result['rapid_seek']}",
    )
    require(
        all(item["actual"] == item["requested"] for item in result["rapid_seek"]),
        f"时间轴没有收到三次正确定位 {result['rapid_seek']}",
    )
    expect(ui.node("observation")).not_to_be_visible()
    first, result["last_frames"] = ui.frames(4.5, 5.0)
    result["original_box"] = ui.annotate(TITLE)
    ui.save()
    ui.click("unlink")
    ui.align(6.0, 6.25)
    second, result["second_frames"] = ui.frames(6.0, 6.25)
    second_text = (
        "样例批注：人为改变了校准点，两侧帧号相差 6。",
        "独立保留第二组时间，复查时请勿套用首条校准。",
        "保留首条问题的原图、原框及复验说明。",
        "回看两条记录，分别核对偏移是否仍对应各自的截图。",
    )
    second_rect = (0.04, 0.87, 0.25, 0.08)
    result["second_box"] = ui.annotate(second_text, second_rect)
    ui.save()
    ui.snap("T4-second")
    ui.jump(1)
    recovered, result["recovered_frames"] = ui.frames(4.5, 5.0)
    for side, original, current in zip("AB", first, recovered):
        compare_stills(original, current, f"回看首条问题 {side}")
    result["recovered_box"] = ui.live_region(result["original_box"])
    ui.snap("T4-first-restored")
    result["export_regions"] = ui.report(
        "T4-export", [(first, PATCH, TITLE, (4.5, 5.0)), (second, second_rect, second_text, (6.0, 6.25))]
    )


def t5(ui, result):
    """Preserve old evidence through mixed aspect ratios, failed replacements and gaps."""
    ui.load("A", "portrait")
    ui.align(1.0, 1.0)
    expect(ui.node("heat")).to_be_disabled()
    expect(ui.node("heatmap")).not_to_be_visible()
    reason = (ui.node("heat").get_attribute("title") or "") + "\n" + ui.page.locator("body").inner_text()
    result["aspect_message"] = next(
        (line for line in reason.splitlines() if re.search(r"比例|宽高比|纵横比|长宽比", line)), ""
    )
    require(result["aspect_message"], "比例不一致时界面未解释禁用原因")
    portrait = TRUTH["portrait"]
    portrait_size = portrait["width"], portrait["height"]
    aspect = portrait_size[0] / portrait_size[1]
    pair = ui.raw()
    require((pair[0].size, pair[1].size) == (SIZE, portrait_size), "横竖屏原图尺寸错误")
    bounds(ui.node("frame-a"), SIZE[0] / SIZE[1])
    bounds(ui.node("frame-b"), aspect)
    ui.snap("T5-mixed")
    mixed_rect = (0.07, 0.41, 0.86, 0.47)
    note = (
        "样例批注：竖屏的橙色造型移到标题下方。",
        "复核竖屏时保留完整造型。",
        "保留竖屏比例，不做横向拉伸。",
        "在 B 上查看框内造型和上下边缘。",
    )
    result["mixed_box"] = ui.annotate(note, mixed_rect, aspect)
    ui.snap("T5-mark")
    ui.save()
    ui.node("file-b").set_input_files(ui.files["broken"])
    error = ui.node("error-b")
    expect(error).to_be_visible()
    result["error"] = error.inner_text().strip()
    require(result["error"], "损坏文件没有给出文字提示")
    expect(ui.node("heat")).to_be_disabled()
    ui.snap("T5-corrupt")
    for side, expected, current in zip("AB", pair, ui.raw()):
        compare_stills(expected, current, f"损坏替换应保留 {side}")
    ui.node("file-b").set_input_files(ui.files["B"])
    expect(ui.node("video-b")).to_have_js_property("videoWidth", 640)
    ui.ready()
    expect(error).not_to_be_visible()
    expect(ui.node("heat")).to_be_disabled()
    ui.sources = "A", "B"
    ui.align(1.0, 2.0)
    ui.gap("a", 7.875, "T5-after-end")
    ui.set_time("a", 7.25)
    ui.clocks(7.25, 8.25)
    ui.gap("b", 0.375, "T5-before-start")
    ui.set_time("b", 2.0)
    ui.clocks(1.0, 2.0)
    ui.click("unlink")
    ui.align(1.0, 1.5)
    recovered, images, _ = ui.measure(1.0, 1.5, "T5-recovered")
    result["recovered"] = recovered
    require(number(images[0], 1.0, "A") == number(images[1], 1.5, "B"), "恢复后两侧画面未对齐")
    result["export_regions"] = ui.report("T5-export", [(pair, mixed_rect, note, (1.0, 1.0))])


CASES = {"T1": t1, "T2": t2, "T3": t3, "T4": t4, "T5": t5}
