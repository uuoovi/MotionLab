"""Run the optional recorder against a local file and a loopback-only test page."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import numpy as np
from playwright.sync_api import sync_playwright, expect
from checks.measure import require
from checks.ui import Workbench


def run(app, out):
    out.mkdir(parents=True, exist_ok=True)
    data = {"passed": False, "evidence": [], "errors": [], "recordings": {}}
    sample = app / "tests/scroll-demo.html"

    def save():
        (out / "record.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def capture(target, name, viewport="960x540", script=None):
        dst = out / (name + ".mp4")
        cmd = [
            sys.executable,
            "-B",
            str(app / "tools/record_page.py"),
            str(target),
            "--output",
            str(dst),
            "--viewport",
            viewport,
            "--settle-ms",
            "120",
        ]
        if script:
            cmd += ["--script", str(script)]
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=80)
        require(done.returncode == 0, done.stderr)
        print(done.stdout, flush=True)
        meta = json.loads(dst.with_suffix(".scroll.json").read_text("utf-8"))
        details = data["recordings"][name] = {
            k: v for k, v in meta.items() if k not in ("trace", "source_times_ms")
        }
        require(meta["frames_used"] > 10, "录制获得的不同画面不足")
        require(len(meta["source_times_ms"]) == int(meta["video"]["nb_frames"]), "时间索引长度不一致")
        require(meta["source_times_ms"] == sorted(meta["source_times_ms"]), "时间索引未按顺序")
        require(
            meta["video"]["codec_name"] == "h264"
            and meta["video"]["width"] == meta["viewport"][0] * meta["dpr"],
            "错误格式",
        )
        if not script:
            require(
                meta["end_y"] == 1600 and meta["max_scroll_error_px"] == 0 and not meta["warnings"],
                "计划滚动未完成",
            )
            require(int(meta["video"]["nb_frames"]) == 144, "成片长度不正确")
        save()
        return dst, details

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/demo":
                self.send_error(404)
                return
            body = sample.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html;charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    a, da = capture(sample, "本地页面")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            b, db = capture(f"http://127.0.0.1:{server.server_port}/demo", "回环网页")
        finally:
            server.shutdown()
            thread.join()
    require(da["offline"] and db["source"] == "网页", "文件和网页分支未正确执行")
    short = out / "竖屏脚本.json"
    short.write_text('{"points":[[0,0],[300,0],[1000,800],[1700,2400],[2200,2400]]}', encoding="utf-8")
    mobile, dm = capture(sample, "窄视口", viewport="375x812", script=short)
    require(dm["dpr"] == 2 and dm["warnings"] and dm["max_scroll_error_px"] == 200, "未提示超出页面底端")
    with sync_playwright() as w:
        br = w.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH") or shutil.which("chromium")
        )
        ctx = br.new_context(offline=True, viewport={"width": 1366, "height": 768})
        page = ctx.new_page()
        page.on("pageerror", lambda e: data["errors"].append(str(e)))
        ui = Workbench(page, app / "index.html", {}, out, data)
        try:
            page.goto(ui.app.as_uri())
            with page.expect_file_chooser() as picker:
                ui.click("choose")
            picker.value.set_files([a, b])
            ui.ready()
            ui.click("align")
            # Decode stable intervals and compare with three known solid background colors in the source.
            readings = data["read_back"] = []
            for t, rgb in [(0.22, [238, 234, 222]), (2.85, [178, 204, 246]), (5.8, [196, 233, 137])]:
                ui.set_time("a", t)
                ui.clocks(t, t)
                measured = []
                for im in ui.raw():
                    color = np.array(im, dtype="float32")[85:105, 70:92, :].mean(axis=(0, 1))
                    require(max(abs(color - rgb)) <= 10, f"录入的时间段错误 {t} {rgb} {color}")
                    measured.append([round(float(x), 2) for x in color])
                readings.append({"seconds": t, "reference": rgb, "actual": measured})
                ui.snap("scroll-" + str(t))
            ui.set_time("a", 2.85)
            stills = ui.raw()
            ui.click("heat")
            data["independent_captures_mae"] = float(ui.node("mae").inner_text())
            ui.snap("recording-heat")
            text = [
                "两次录制均到达 800 px 的蓝色画面。",
                "背景和进度条应相同。",
                "保持花形图案与标题。",
                "按原脚本再次录制并在停留段核对。",
            ]
            rect = (0.87, 0.86, 0.11, 0.09)
            ui.annotate(text, rect)
            ui.node("kind").select_option("check")
            ui.save()
            ui.report("recording-compare", [(stills, rect, text, (2.85, 2.85))])
            ui.node("file-b").set_input_files(mobile)
            ui.ready()
            expect(ui.node("video-b")).to_have_js_property("videoWidth", 750)
            expect(ui.node("video-b")).to_have_js_property("videoHeight", 1624)
            ui.align(1, 1)
            expect(ui.node("heat")).to_be_disabled()
            ui.snap("recording-portrait")
            require(not data["errors"], str(data["errors"]))
            data["passed"] = True
        except Exception:
            ui.snap("recording-failure")
            raise
        finally:
            br.close()
            save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, default=Path("test-results/record"))
    args = parser.parse_args()
    run(args.app.resolve(), args.out.resolve())
