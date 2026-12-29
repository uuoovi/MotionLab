#!/usr/bin/env python3
"""Run T1–T5 in an offline Chromium-family browser, starting from local index.html."""

import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import sys
import tempfile
import time
import traceback
from datetime import datetime, timezone

from playwright.sync_api import expect, sync_playwright

from checks.cases import CASES
from checks.ui import Workbench
from checks.measure import require

ROOT = Path(__file__).resolve().parents[1]
NAMES = {
    "A": "设计 参考 29.mp4",
    "copy": "重新导出 07.mp4",
    "B": "调试 版本 73.mp4",
    "portrait": "手机 竖屏 37.mp4",
    "broken": "录制中断 81.mp4",
}


def rename(samples, folder):
    paths = {key: folder / filename for key, filename in NAMES.items()}
    for key in ("A", "B", "portrait"):
        shutil.copyfile(samples / f"{key}.mp4", paths[key])
    shutil.copyfile(paths["A"], paths["copy"])
    with paths["B"].open("rb") as stream:
        paths["broken"].write_bytes(stream.read(20))  # deliberately truncated real MP4
    return paths


def run_case(browser, config, paths, case):
    started = time.perf_counter()
    result = {"passed": False, "evidence": [], "page_errors": [], "external_requests": []}
    context = browser.new_context(
        accept_downloads=True, offline=True, locale="zh-CN", viewport={"width": 1366, "height": 768}
    )
    context.set_default_timeout(config.timeout)
    context.on(
        "request",
        lambda req: result["external_requests"].append(req.url)
        if req.url.startswith(("http://", "https://"))
        else None,
    )
    context.on("weberror", lambda err: result["page_errors"].append(str(err.error)))
    ui = Workbench(context.new_page(), config.app, paths, config.out, result)
    try:
        CASES[case](ui, result)
        require(not result["external_requests"], "尝试外部请求 " + str(result["external_requests"]))
        require(not result["page_errors"], "JS 错误 " + str(result["page_errors"]))
        result["passed"] = True
    except Exception as exc:
        result["failure"] = str(exc)
        result["traceback"] = traceback.format_exc()
        try:
            ui.snap(case + "-failure")
        except Exception as secondary:
            result["screenshot_error"] = str(secondary)
    finally:
        context.close()
    result["elapsed_s"] = round(time.perf_counter() - started, 3)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, default=ROOT, help="解压目录或 index.html")
    parser.add_argument("--out", type=Path, default=ROOT / "test-results", help="本次证据保存目录")
    parser.add_argument("--only", nargs="+", choices=CASES, default=list(CASES))
    parser.add_argument(
        "--browser",
        default=os.environ.get("BROWSER_PATH") or shutil.which("chromium"),
        help="Chrome 或 Chromium 可执行文件路径，默认读取 BROWSER_PATH / chromium",
    )
    parser.add_argument("--timeout", type=int, default=12000, help="操作超时，单位 ms")
    parser.add_argument("--headed", action="store_true", help="在可用桌面中显示浏览器")
    config = parser.parse_args()
    config.app = config.app.resolve()
    if config.app.is_dir():
        config.app /= "index.html"
    if not config.app.is_file():
        parser.error(f"请指定已完整解压的目录。入口不存在 {config.app}")
    config.out = config.out.resolve()
    config.out.mkdir(parents=True, exist_ok=True)
    expect.set_options(timeout=config.timeout)
    summary = {
        "utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "os": platform.platform(),
        "python": platform.python_version(),
        "dependencies": {p: importlib.metadata.version(p) for p in ("playwright", "Pillow", "numpy")},
        "offline": True,
        "protocol": "file",
        "renamed_files": NAMES,
        "cases": {},
        "passed": False,
    }
    output = config.out / "results.json"

    def write():
        output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    try:
        with (
            tempfile.TemporaryDirectory(prefix="本地 视频 ", dir=config.out) as tmp,
            sync_playwright() as pw,
        ):
            paths = rename(config.app.parent / "samples", Path(tmp))
            browser = pw.chromium.launch(executable_path=config.browser, headless=not config.headed)
            try:
                summary["browser_version"] = browser.version
                for name in config.only:
                    print(f"{name}  {CASES[name].__doc__}", flush=True)
                    result = run_case(browser, config, paths, name)
                    summary["cases"][name] = result
                    if not result["passed"]:
                        print(result["traceback"], file=sys.stderr, flush=True)
                    else:
                        print(f"    PASS  {result['elapsed_s']} s", flush=True)
                    write()
            finally:
                browser.close()
        summary["passed"] = all(r["passed"] for r in summary["cases"].values())
    except Exception:
        summary["failure"] = traceback.format_exc()
        print(summary["failure"], file=sys.stderr)
    finally:
        write()
    print(f"证据与实测结果 {output}")
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
