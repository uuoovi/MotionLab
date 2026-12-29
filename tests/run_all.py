"""Run the release checks from an unpacked MotionLab directory.

No clock or expected results are taken from the application. Each child test runs
in a fresh process. Logs and a partial summary remain if a run is interrupted.
"""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from record_page import get_browser  # noqa: E402 - use the bundled tools directory
from pack import build, contents  # noqa: E402

CORE = ["acceptance", "T6", "first"]
REGRESSION = [
    "smoke",
    "transport",
    "annotations",
    "project",
    "curve",
    "views",
    "review",
    "region",
    "resilience",
]
EXTRA = ["media", "edges", "phone", "scrolling", "tracks", "capture", "record", "viewports", "flow"]


def check_tree(archive):
    """Ensure the executable sources and test materials actually came from this ZIP."""
    with ZipFile(archive) as z:
        if z.testzip():
            raise ValueError("压缩包校验失败。")
        if len(set(z.namelist())) != len(z.namelist()):
            raise ValueError("压缩包包含重复项。")
        paths = {"MotionLab/" + f.relative_to(ROOT).as_posix(): f for f in contents()}
        listed = {name for name in z.namelist() if not name.endswith("/")}
        if set(paths) != listed:
            raise ValueError("目录文件列表和压缩包不同。请从全新解压的目录运行。")
        for key, path in paths.items():
            if z.read(key) != path.read_bytes():
                raise ValueError(f"文件内容与压缩包不一致，请重新解压后再验收。{key}")
    return len(paths)


def command(name, target, zipfile):
    if name == "capture":
        return ["tests/tracks.py", "--record", "--app", ROOT, "--out", target]
    if name == "media":
        target.mkdir()
        return [
            "tests/media/verify.py",
            "--json",
            target / "verify.json",
            "--sheet",
            target / "sheet.png",
        ]
    if name in ("first", "T6"):
        return ["tests/offline.py", "--zip", zipfile, "--out", target] + (
            ["--sample"] if name == "first" else []
        )
    return [f"tests/{name}.py", "--app", ROOT, "--out", target]


def main():
    parser = argparse.ArgumentParser(
        description="对已解压的 MotionLab 分项验收。T7 请另找未参与者只看导出报告。"
    )
    parser.add_argument("--zip", type=Path, help="本目录的来源 ZIP。若省略，会对当前源码重新打包。")
    parser.add_argument(
        "--browser",
        default=os.environ.get("BROWSER_PATH"),
        help="浏览器可执行文件的路径，或设置 BROWSER_PATH",
    )
    parser.add_argument(
        "--out", type=Path, default=ROOT / "test-results" / datetime.now().strftime("%Y%m%d-%H%M%S")
    )
    parser.add_argument("--core-only", action="store_true", help="只跑 T1–T6 及内置样片首次导出计时")
    parser.add_argument(
        "--extras", action="store_true", help="同时跑素材、媒体边界、固定滚动、四视口和光流测试"
    )
    parser.add_argument(
        "--long", action="store_true", help="另测两段六分钟 1080p 长录屏与十二条记录的保存、重开和导出"
    )
    parser.add_argument("--demo", action="store_true", help="另外录制并验证带中文字幕的静音演示视频")
    args = parser.parse_args()
    browser = get_browser(args.browser)
    if not browser:
        parser.error("请用 --browser 指定已安装的 Chrome 或 Edge。")
    out = args.out.resolve()
    out.mkdir(exist_ok=True, parents=True)
    if any(out.iterdir()):
        parser.error("请使用新的空证据目录。")
    if out.is_relative_to(ROOT) and out.relative_to(ROOT).parts[0] in {
        "tests",
        "tools",
        "docs",
        "src",
        "samples",
    }:
        parser.error("证据请放在源码目录之外或根目录下的 test-results。")
    if args.zip:
        archive = args.zip.resolve()
        if not archive.is_file():
            parser.error("找不到指定压缩包。")
    else:
        archive = out / "MotionLab-local.zip"
        build(archive)
    checked = check_tree(archive)
    group = list(CORE)
    if not args.core_only:
        group.extend(REGRESSION)
    if args.extras:
        group.extend(EXTRA)
    if args.long:
        group.append("session")
    if args.demo:
        group.append("demo")
    env = os.environ.copy()
    env.update(
        BROWSER_PATH=browser, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8"
    )
    env.pop("PYTHONOPTIMIZE", None)
    deps = {}
    for package in ["playwright", "Pillow", "numpy", "opencv-python-headless"]:
        try:
            deps[package] = version(package)
        except PackageNotFoundError:
            pass
    data = {
        "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "archive": archive.name,
        "sha256": sha256(archive.read_bytes()).hexdigest(),
        "checked_files": checked,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "dependencies": deps,
        "browser_executable": Path(browser).name,
        "plan": group,
        "checks": {},
        "passed": False,
    }
    summary = out / "run.json"

    def save():
        summary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    save()
    for index, key in enumerate(group, 1):
        log = out / (key + ".log")
        cmd = [sys.executable, "-B", *map(str, command(key, out / key, archive))]
        print(f"[{index}/{len(group)}] {key}", flush=True)
        start = time.perf_counter()
        with log.open("xb") as file:
            result = subprocess.run(cmd, env=env, cwd=ROOT, stdout=file, stderr=subprocess.STDOUT)
        passed = result.returncode == 0
        entry = {
            "passed": passed,
            "exit": result.returncode,
            "seconds": round(time.perf_counter() - start, 3),
            "log": log.name,
        }
        data["checks"][key] = entry
        if key == "acceptance" and (out / key / "results.json").exists():
            data["browser_version"] = json.loads(
                (out / key / "results.json").read_text(encoding="utf-8")
            ).get("browser_version")
        save()
        print("  PASS" if passed else f"  FAIL  见 {log}", flush=True)
    data["passed"] = all(x["passed"] for x in data["checks"].values())
    data["ended_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    save()
    print("汇总文件", summary)
    return 0 if data["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
