"""T6 and first-report timing. Operate a new extraction, not the development tree."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
import zipfile

from playwright.sync_api import sync_playwright, expect
from checks.ui import Workbench, region
from checks.measure import PATCH, compare_stills, decode_png, require
from media.read_frame import read_frame

FIX = (
    "【样例批注 · 修复】B 的蓝色方块盖住了第二行 Forms 的右端，m 右侧和整个 s 都看不见。",
    "让 B 的 Forms 和 A 一样完整可见，标题右端不应出现蓝色遮挡。",
    "保留 Soft / Forms 的两行排版、字号和位置，保留右侧橙红色造型及其运动。",
    "仅用 B 时间 = A 时间 + 0.500 秒定位，保持原片时序。先核对两图左下角 FRAME 108，再以 0.5× 联动播放，从 A 的 3.500 秒（t < 4.000）看到 5.500 秒（t > 5.000），检查标题右端。",
)
CONTROL = (
    "【样例批注 · 回归对照】画面左下角为 FRAME 120 时，两侧的 Forms 都已完整显示。此处用于复验 #01，没有发现第二处遮挡。",
    "修复 #01 后，这一时刻的标题仍应完整，右端不能跳动或闪现色块。",
    "保留本帧的标题基线、字距以及文字与橙红色造型之间的间隔。",
    "慢放经过 A 5.000 秒、B 5.500 秒时暂停。用时间码定位到 FRAME 120，对照红框中的 m 和 s。再往返拖动一次，检查有无闪回。",
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unpack(path, folder):
    with zipfile.ZipFile(path) as archive:
        require(not archive.testzip(), "ZIP 校验失败")
        for info in archive.infolist():
            require((folder / info.filename).resolve().is_relative_to(folder), "不安全的压缩路径")
        archive.extractall(folder)
    return folder / "MotionLab"


def run(archive, out, executable, sample=False):
    label = "first" if sample else "T6"
    out.mkdir(exist_ok=True, parents=True)
    review = out / "独立复查"
    if review.exists() and any(review.iterdir()):
        review = Path(tempfile.mkdtemp(prefix="独立复查 ", dir=out))
    review.mkdir(exist_ok=True)
    data = {
        "utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "archive": archive.name,
        "archive_sha256": sha(archive.read_bytes()),
        "sample": sample,
        "passed": False,
        "offline": True,
        "external_requests": [],
        "page_errors": [],
        "actions": [],
        "evidence": [],
    }

    def monitor(ctx):
        ctx.on(
            "request",
            lambda r: data["external_requests"].append(r.url)
            if r.url.startswith(("http:", "https:"))
            else None,
        )
        ctx.on("weberror", lambda e: data["page_errors"].append(str(e.error)))

    def stamp(step):
        data["actions"].append({"step": step, "s": round(time.perf_counter() - start, 3)})

    def save():
        (out / (label + ".json")).write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )

    save()
    with tempfile.TemporaryDirectory(prefix="全新 解压验收 ", dir=out) as tmp, sync_playwright() as pw:
        base = Path(tmp)
        unpacked = base / "桌面 录屏工具"
        app = unpack(archive, unpacked)
        videos = base / "原始 录屏"
        videos.mkdir()
        filenames = ["参考 A & 排版.mp4", "开发 B 预览.mp4"]
        for i, k in enumerate("AB"):
            shutil.copyfile(app / f"samples/{k}.mp4", videos / filenames[i])
        browser = pw.chromium.launch(executable_path=executable)
        data["browser"] = browser.version
        ctx = browser.new_context(
            offline=True, locale="zh-CN", viewport={"width": 1366, "height": 768}, accept_downloads=True
        )
        ctx.set_default_timeout(10000)
        monitor(ctx)
        page = ctx.new_page()
        ui = Workbench(page, app / "index.html", {}, out, data)
        click = ui.click
        node = ui.node

        def snap(name):
            ui.snap(label + "-" + name)

        def export(name):
            click("export")
            with page.expect_download() as file:
                click("download")
            file.value.save_as(name)
            require(name.stat().st_size > 1000, "导出内容为空")

        expected = []
        target = base / "下载的返工单.html"
        try:
            start = time.perf_counter()
            page.goto(ui.app.as_uri())
            stamp("从解压目录打开 index.html")
            snap("start")
            if sample:
                click("sample")
            else:
                with page.expect_file_chooser() as choose:
                    click("choose")
                choose.value.set_files([videos / f for f in filenames])
            ui.ready()
            stamp("载入内置样例" if sample else "从文件选择器导入改名后的两段 MP4")
            snap("loaded")
            ui.align(4.5, 5.0)
            frames, stamps = ui.frames(4.5, 5)
            require(stamps == [108, 108], f"首条实际帧错误 {stamps}")
            stamp("输入 A 4.5 与 B 5.0，确认对齐")
            snap("aligned")
            click("heat")
            expect(node("heatmap")).to_be_visible()
            snap("heat")
            stamp("切到差异热力图复核")
            ui.annotate(FIX)
            snap("marked")
            ui.save()
            stamp("框出标题右端并填写四项返工要求，保存 #01")
            expected.append((frames, FIX, (4.5, 5.0), stamps))
            if not sample:
                ui.set_time("a", 5.0)
                frames, stamps = ui.frames(5.0, 5.5)
                require(stamps == [120, 120], f"对照帧错误 {stamps}")
                ui.annotate(CONTROL)
                page.select_option("#kind", "check")
                ui.save()
                stamp("保存第 120 帧的回归对照 #02")
                expected.append((frames, CONTROL, (5.0, 5.5), stamps))
                ui.jump(1)
                ui.clocks(4.5, 5.0)
                ui.live_region()
                snap("history")
                click("export")
                click("copy")
                expect(node("agent")).to_be_visible()
                agent = node("agent-text").input_value()
                for i, (_, texts, _, _) in enumerate(expected, 1):
                    require(
                        f"#{i:02}" in agent and all(t in agent for t in texts), "Agent 文本与证据不符"
                    )
                (out / "给开发 Agent.txt").write_text(agent, encoding="utf8")
                click("close-agent")
                stamp("复查第一条原框，提取相同编号的 Agent 文本")
            export(target)
            stamp("导出 HTML 并把下载保存到磁盘")
            data["to_export_s"] = data["actions"][-1]["s"]
            ctx.close()
            browser.close()
            # Start over with no browser cache, no original test paths, no index.html.
            videos.rename(base / "已移开的素材")
            unpacked.rename(base / "已移开的应用")
            require(not ui.app.exists() and not videos.exists(), "临时文件尚未隔离")
            name = "样例返工单.html" if not sample else "首次导出.html"
            report = review / name
            shutil.copyfile(target, report)
            require(list(review.iterdir()) == [report], "报告目录含其他资源")
            data["report"] = report.relative_to(out).as_posix()
            data["report_sha256"] = sha(report.read_bytes())
            data["report_bytes"] = report.stat().st_size
            stamp("关闭浏览器、移走解压目录和测试视频，将报告单独复制到空目录")
            html = report.read_text(encoding="utf8")
            require(
                all(
                    x not in html
                    for x in (
                        "blob:",
                        "file:///",
                        "localhost",
                        str(base),
                        "<script",
                        "<video",
                        "<iframe",
                        "<link ",
                    )
                ),
                "报告包含外部资源或活动脚本",
            )
            require("t &lt; 4.000" in html and "t &gt; 5.000" in html, "尖括号未安全转义")
            browser = pw.chromium.launch(executable_path=executable)
            ctx = browser.new_context(
                offline=True,
                java_script_enabled=False,
                locale="zh-CN",
                viewport={"width": 1366, "height": 900},
            )
            monitor(ctx)
            page = ctx.new_page()
            page.goto(report.as_uri())
            require(not page.evaluate("navigator.onLine"), "浏览器未进入断网模式")
            require(page.locator("article").count() == len(expected), "条目数量错误")
            require(page.locator("img").count() == 2 * len(expected), "报告图片数量不符")
            data["recovered"] = []
            for idx, (original, fields, (a, b), nums) in enumerate(expected, 1):
                entry = page.locator(f'article[data-id="{idx}"]')
                words = entry.inner_text()
                require(
                    ("修复要求" if idx == 1 else "回归对照") == entry.locator(".top h2").inner_text(),
                    "记录类型错误",
                )
                for field in fields:
                    require(field in words, "批注缺失 " + field)
                for text in (f"#{idx:02}", f"00:{a:06.3f}", f"00:{b:06.3f}", "+0.500", "未知"):
                    require(text in words, "复查信息缺失 " + text)
                if not sample:
                    require(all(f in words for f in filenames), "文件名显示错误")
                images = []
                for key, ref, number in zip("ab", original, nums, strict=True):
                    image = entry.locator("img.shot-" + key)
                    require(
                        image.evaluate("(i)=>i.naturalWidth==640&&i.naturalHeight==360"), "图片无法解码"
                    )
                    got = decode_png(image.get_attribute("src"))
                    compare_stills(ref, got, f"离线重开 #{idx} 图 {key}")
                    require(read_frame(got) == number, "实际截图帧号错误")
                    images.append(sha(got.tobytes()))
                rect = region(entry.locator(".shot-b"), entry.locator(".region"), PATCH, 16 / 9)
                data["recovered"].append(
                    {
                        "id": idx,
                        "times": [a, b],
                        "offset": 0.5,
                        "frame_numbers": nums,
                        "rgb_sha256": images,
                        "region": rect,
                    }
                )
            stamp("在新浏览器禁用网络和 JavaScript 后读回图片、标记、文字和时间")
            ui.snap(label + "-report-review", page=page)
            require(not data["external_requests"] and not data["page_errors"], str(data))
            data["passed"] = True
            print(label, "PASS", data["to_export_s"], "s", data["report"], data["report_sha256"])
        except Exception:
            if not page.is_closed():
                ui.snap(label + "-failure", page=page)
            raise
        finally:
            save()
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--zip", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=Path("test-results/offline"))
    parser.add_argument("--sample", action="store_true", help="仅测首次体验至单条带图导出")
    parser.add_argument("--browser", default=os.environ.get("BROWSER_PATH") or shutil.which("chromium"))
    args = parser.parse_args()
    run(args.zip.resolve(), args.out.resolve(), args.browser, args.sample)
