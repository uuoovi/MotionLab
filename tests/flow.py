"""Black-box tests of the optional CLI, its decoded images and actual SVG arrows."""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def ffmpeg(*args, data=None):
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-n", *map(str, args)],
        input=data,
        stdout=subprocess.PIPE,
        check=True,
        timeout=60,
    ).stdout


def translated(path, width, height, step, uniform=False):
    # Crop translated windows from a fixed texture. Frame content is known
    # independently of any corner detector or optical flow implementation.
    rng = np.random.default_rng(144)
    noise = rng.integers(25, 230, size=(height // 8 + 20, width // 8 + 20), dtype=np.uint8)
    texture = np.repeat(np.repeat(noise, 8, axis=0), 8, axis=1)
    if uniform:
        texture.fill(144)
    dx, dy = step
    frames = []
    for i in range(8):
        x, y = 80 - i * dx, 80 - i * dy
        frames.append(texture[y : y + height, x : x + width].tobytes())
    ffmpeg(
        "-f",
        "rawvideo",
        "-pixel_format",
        "gray",
        "-video_size",
        f"{width}x{height}",
        "-framerate",
        16,
        "-i",
        "-",
        "-c:v",
        "libx264",
        "-threads",
        2,
        "-crf",
        12,
        "-pix_fmt",
        "yuv420p",
        path,
        data=b"".join(frames),
    )
    return path


def inspect(article):
    pts = article.locator("p").last.inner_text()
    ticks = list(map(int, re.search(r"PTS\s+(-?\d+) → (-?\d+)", pts).groups()))
    counts = list(map(int, re.findall(r"\d+", article.locator(".counts").inner_text())))
    paths = article.locator("svg path").evaluate_all("items=>items.map(x=>x.getAttribute('d'))")
    dots = article.locator("svg circle").count()
    require(
        len(paths) == counts[2] and len(paths) + dots == counts[1] <= counts[0], "图例与图中点数不一致"
    )
    dims = article.locator(".plot img").evaluate("im=>[im.naturalWidth,im.naturalHeight]")
    require(
        article.locator("svg").get_attribute("viewBox") == f"0 0 {dims[0]} {dims[1]}",
        "叠图与底图不同尺寸",
    )
    result = dict(
        pts=ticks,
        timing=pts,
        frames=article.locator("p").nth(1).inner_text(),
        size=dims,
        corners=counts[0],
        kept=counts[1],
        arrows=len(paths),
        dots=dots,
        summary=article.locator("strong").inner_text(),
    )
    vectors = []
    for d in paths:
        x, y, u, v = map(float, re.findall(r"-?\d+\.\d+", d)[:4])
        require(
            0 <= min(x, u) <= max(x, u) <= dims[0] and 0 <= min(y, v) <= max(y, v) <= dims[1],
            "箭头超出画面",
        )
        vectors.append([u - x, v - y])
    if vectors:
        median = np.median(vectors, axis=0)
        result["svg_median_px"] = median.round(3).tolist()
        result["directions"] = {
            s[0]: int(s[2:]) for s in article.locator(".directions span").all_inner_texts()
        }
        require(sum(result["directions"].values()) == len(vectors), "方向分组丢失箭头")
        displayed = list(map(float, re.findall(r"[+-]\d+\.\d+", result["summary"])))
        require(
            len(displayed) == 2 and np.max(np.abs(median - displayed)) <= 0.016,
            "箭头端点与显示中位数不一致",
        )
    return result, np.array(vectors)


def check_samples(page, samples, measured):
    for i, (file, nums) in enumerate(zip(samples, ((76, 79), (88, 91)))):
        # Select by decoded frame ordinal, independently of the tool's timestamp lookup.
        raw = ffmpeg(
            "-i",
            file,
            "-vf",
            f"select='eq(n,{nums[0]})+eq(n,{nums[1]})'",
            "-frames:v",
            2,
            "-fps_mode",
            "passthrough",
            "-pix_fmt",
            "bgr24",
            "-f",
            "rawvideo",
            "-",
        )
        expected = np.frombuffer(raw, np.uint8).reshape(2, 360, 640, 3)
        images = page.locator("article").nth(i).locator("img")
        diffs = []
        for index, start_or_end in enumerate([0, 0, 1]):
            encoded = images.nth(index).get_attribute("src").split(",", 1)[1]
            decoded = cv2.imdecode(np.frombuffer(base64.b64decode(encoded), np.uint8), cv2.IMREAD_COLOR)
            diffs.append(int(cv2.absdiff(decoded, expected[start_or_end]).max()))
        measured[i].update(expected_frame_indices=nums, max_abs_errors_bgr=diffs)
        require(
            diffs == [0, 0, 0] and measured[i]["pts"] == [n * 512 for n in nums], "样片帧内容或 PTS 不符"
        )
        require(measured[i]["arrows"] > 0, "运动样片没有箭头")


def verify(app, out, data):
    global np, cv2
    import numpy as np
    import cv2
    from playwright.sync_api import sync_playwright

    data["environment"] = dict(
        python=sys.version.split()[0],
        opencv=cv2.__version__,
        numpy=np.__version__,
        ffmpeg=ffmpeg("-version").decode().splitlines()[0],
    )
    samples = (app / "samples/A.mp4", app / "samples/B.mp4")
    reports = {}

    def run(name, inputs, times=(0.125, 0.125, 0.25), reject=None, destination=None):
        output = destination or out / (name + ".html")
        cmd = [
            sys.executable,
            "-B",
            str(app / "tools/flow.py"),
            *map(str, inputs),
            "--time-a",
            str(times[0]),
            "--time-b",
            str(times[1]),
            "--interval",
            str(times[2]),
            "--output",
            str(output),
        ]
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        before = output.read_bytes() if output.exists() else None
        done = subprocess.run(cmd, capture_output=True, encoding="utf-8", env=env, timeout=60)
        if reject:
            detail = done.stderr.strip().splitlines()[-1] if done.stderr.strip() else ""
            data["rejections"][name] = dict(returncode=done.returncode, message=detail)
            require(done.returncode != 0 and reject in detail, f"{name} 未按预期拒绝。{detail}")
            require(
                (output.read_bytes() if output.exists() else None) == before, f"{name} 产生或覆盖了输出"
            )
            return
        require(done.returncode == 0 and output.is_file(), f"{name} 生成失败。{done.stderr}")
        text = output.read_text("utf-8")
        require(
            "<script" not in text.lower() and str(app) not in text and str(out) not in text,
            "HTML 含脚本或本机路径",
        )
        reports[name] = output
        data["evidence"].append(output.name)

    run("samples", samples, (3.2, 3.7, 0.125))
    with TemporaryDirectory(dir=out) as tmp:
        root = Path(tmp)
        name = "向右上 & '参考'.mp4" if os.name == "nt" else "向右上 & '<mark>'.mp4"
        a = translated(root / name, 480, 272, (3, -2))
        b = translated(root / "反向 1152.mp4", 1152, 648, (-4, 3))
        static = translated(root / "静止.mp4", 480, 272, (0, 0))
        blank = translated(root / "纯色.mp4", 480, 272, (0, 0), True)
        run("translation", (a, b))
        run("still", (static, blank))
        delayed = root / "延迟视频长音频.mp4"
        ffmpeg(
            "-itsoffset",
            0.5,
            "-i",
            a,
            "-f",
            "lavfi",
            "-i",
            "anullsrc=cl=mono:r=48000:d=2",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            delayed,
        )
        # Make source frame 3 span [.1875, .375). Rotate by display metadata.
        vfr, rotated = root / "变帧率.mp4", root / "旋转 90 度.mp4"
        ffmpeg(
            "-i",
            a,
            "-vf",
            "settb=1/16,setpts='if(gte(N,4),PTS+2,PTS)'",
            "-fps_mode",
            "vfr",
            "-c:v",
            "libx264",
            "-threads",
            2,
            "-bf",
            0,
            "-crf",
            12,
            vfr,
        )
        ffmpeg("-display_rotation:v:0", 90, "-i", vfr, "-c:v", "copy", rotated)
        run("timing", (rotated, delayed), (0.125, 0.625, 0.22))
        invalid = root / "损坏.mp4"
        invalid.write_bytes(b"not a video")
        anamorphic = root / "非方形像素.mp4"
        ffmpeg("-i", a, "-vf", "setsar=4/3", "-c:v", "libx264", "-threads", 2, anamorphic)
        run("non-square", (anamorphic, b), reject="非方形像素")
        run("gap-before-video", (delayed, a), (0.1, 0.1, 0.125), "无对应画面")
        run("audio-tail", (a, delayed), (0.125, 0.875, 0.125), "无对应画面")
        run("end-exactly", samples, (3.2, 8.375, 0.125), "无对应画面")
        run("same-frame", (a, b), (0.125, 0.125, 0.001), "同一帧")
        run("corrupt", (invalid, b), reject="解码")
        run("missing", (root / "missing.mp4", b), reject="找不到")
        run("zero-interval", samples, (0, 0, 0), "大于零")
        run("negative", samples, (-0.1, 0.2, 0.1), "非负")
        run("nonfinite", samples, (0.2, "nan", 0.1), "有限")
        run("overwrite", samples, reject="尚不存在", destination=reports["samples"])

    # Generated video files have been removed before opening the reports.
    with sync_playwright() as w:
        browser = w.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH") or shutil.which("chromium")
        )
        data["environment"]["browser"] = browser.version
        page = browser.new_page(
            offline=True, java_script_enabled=False, viewport={"width": 1366, "height": 768}
        )
        page.set_default_timeout(5000)
        requests = data["external_requests"] = []

        def observe(request):
            if not request.url.startswith("data:") and request.url not in report_urls:
                requests.append(request.url)

        report_urls = {path.as_uri() for path in reports.values()}
        page.on("request", observe)
        for key, path in reports.items():
            page.goto(path.as_uri())
            require(
                page.locator("script,mark").count() == 0 and page.locator("img").count() == 6,
                "报告文本或内嵌图片异常",
            )
            require(
                page.evaluate("""Array.from(document.images).every(i=>i.src.startsWith('data:image/png;')
                     && i.complete && i.naturalWidth && i.naturalHeight)"""),
                "图片未独立加载",
            )
            result = [inspect(node) for node in page.locator("article").all()]
            measured = data["measurements"][key] = [item[0] for item in result]
            require(len(measured) == 2, "缺少任一侧报告")
            for width, height in data["viewports_px"]:
                page.set_viewport_size({"width": width, "height": height})
                require(
                    page.evaluate("document.documentElement.scrollWidth<=innerWidth"),
                    f"{width} px 下布局溢出",
                )
            screen = out / (key + ".png")
            page.screenshot(path=screen, full_page=True)
            data["evidence"].append(screen.name)
            if key == "samples":
                check_samples(page, samples, measured)
            elif key in ("translation", "timing"):
                note = page.locator(".notice").inner_text()
                require("尺寸不同" in note, "未说明缩放差异")
                if key == "translation":
                    require(page.locator("bdi").first.inner_text() == name, "文件名未按普通文字显示")
                    targets = [([12, -8], [480, 272], "↗"), ([-16 * 5 / 6, 10], [960, 540], "↙")]
                else:
                    require(
                        "实际帧间隔不同" in note and "0.0625 s" in note and "0.1875 s" in note,
                        "未说明两侧实际间隔差异",
                    )
                    targets = [([-2, -3], [272, 480], "↖"), ([9, -6], [480, 272], "↗")]
                for i, (expected, size, direction) in enumerate(targets):
                    item, vectors = result[i]
                    require(item["size"] == size and len(vectors) >= 60, "图像尺寸或有效箭头不足")
                    errors = np.linalg.norm(vectors - expected, axis=1)
                    pixels = page.locator(".plot").nth(i).screenshot()
                    b, g, r = (
                        cv2.imdecode(np.frombuffer(pixels, np.uint8), cv2.IMREAD_COLOR)
                        .astype(int)
                        .transpose(2, 0, 1)
                    )
                    green = int(((g > 210) & (g > r + 25) & (b < 145)).sum())
                    item.update(
                        expected_px=expected,
                        p90_error_px=round(float(np.percentile(errors, 90)), 4),
                        green_overlay_pixels=green,
                        expected_direction=direction,
                    )
                    require(item["directions"][direction] >= 0.9 * len(vectors), "箭头方向分组错误")
                    require(item["p90_error_px"] <= 0.5 and green > 200, "实际叠图像素或平移估计异常")
            else:
                require(
                    measured[0]["dots"] > 60 and measured[0]["arrows"] == 0, "静止画面出现误检或跟踪不足"
                )
                require(
                    measured[1]["corners"] == 0 and "无法判断" in measured[1]["summary"],
                    "纯色画面被误判",
                )
        browser.close()
        require(not requests, "报告尝试外部请求")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, default=Path("test-results/flow"))
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        parser.error("请指定新的输出目录。")
    data = dict(
        passed=False,
        evidence=[],
        measurements={},
        rejections={},
        errors=[],
        viewports_px=[[390, 768], [1920, 1080], [1366, 768]],
    )
    try:
        verify(args.app.resolve(), out, data)
        data["passed"] = True
    except Exception as exc:
        data["errors"].append(str(exc))
        raise
    finally:
        (out / "flow.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(out / "flow.json", "passed=", data["passed"])


if __name__ == "__main__":
    main()
