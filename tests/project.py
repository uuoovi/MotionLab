"""Project export, content-based rebinding, detached review and defensive validation."""

import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from checks.ui import Workbench
from checks.measure import PATCH, compare_stills, require, decode_png
from checks.cases import TITLE


def run(app, out):
    out.mkdir(parents=True, exist_ok=True)
    result = {"evidence": [], "errors": [], "external_requests": [], "passed": False}
    with tempfile.TemporaryDirectory(prefix="移动至 新目录 ", dir=out) as temp, sync_playwright() as pw:
        folder = Path(temp)
        browser = pw.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH") or shutil.which("chromium")
        )
        result["browser"] = browser.version
        ctx = browser.new_context(
            offline=True, viewport={"width": 1366, "height": 768}, accept_downloads=True
        )
        ctx.set_default_timeout(7500)
        ctx.on(
            "request",
            lambda r: result["external_requests"].append(r.url)
            if r.url.startswith(("https:", "http:"))
            else None,
        )
        ctx.on("weberror", lambda e: result["errors"].append(str(e.error)))
        page = ctx.new_page()
        ui = Workbench(page, app / "index.html", {}, out, result)
        click, node = ui.click, ui.node

        def download(button, path):
            with ui.page.expect_download() as info:
                click(button)
            info.value.save_as(path)

        def open_dialog(path):
            with ui.page.expect_file_chooser() as dialog:
                click("open-project")
            dialog.value.set_files(path)
            expect(node("project-dialog")).to_be_visible()

        def check_rejected(path):
            open_dialog(path)
            expect(node("project-error")).to_be_visible()
            expect(node("project-resume")).not_to_be_visible()
            msg = node("project-error").inner_text()
            click("project-cancel")
            expect(node("count")).to_have_text("1")
            ui.clocks(4.5, 5.0)
            return msg

        try:
            page.goto(ui.app.as_uri())
            click("sample")
            ui.ready()
            ui.align(4.5, 5.0)
            page.select_option("#rate", "0.5")
            first = ui.raw()
            click("heat")
            ui.annotate(TITLE)
            ui.save()
            ui.set_time("a", 5.25)
            project = folder / "客户 动效.motionlab.json"
            download("save-project", project)
            original = json.loads(project.read_text(encoding="utf-8"))
            require(
                not any(
                    v in project.read_text(encoding="utf-8")
                    for v in ["data:video", "blob:", "file://", str(app)]
                ),
                "Project leaked path or original video",
            )
            require(original["issues"][0]["diff"]["mae"] > 0, "Missing stored measurement")
            result["bytes"] = project.stat().st_size
            result["positions"] = [original[k]["time"] for k in "ab"]
            page.close()
            ui.page = page = ctx.new_page()
            page.goto(ui.app.as_uri())
            open_dialog(project)
            expect(node("bind-panel")).to_be_visible()
            expect(node("project-resume")).to_be_disabled()
            report = out / "project-no-source.html"
            download("project-report", report)
            other = ctx.new_page()
            other.goto(report.as_uri())
            for k, ref in zip("ab", first):
                compare_stills(
                    ref, decode_png(other.locator(".shot-" + k).get_attribute("src")), "项目仅导出"
                )
            other.close()
            result["evidence"].append(report.name)
            wrong = folder / "A.mp4"
            raw = bytearray((app / "samples/A.mp4").read_bytes())
            raw[len(raw) // 2] ^= 1
            wrong.write_bytes(raw)
            node("bind-input").set_input_files(wrong)
            expect(node("project-error")).to_be_visible()
            expect(node("project-resume")).to_be_disabled()
            result["wrong_content"] = node("project-error").inner_text()
            ui.snap("project-mismatch")
            files = [folder / "参考 新名.mp4", folder / "开发 更名.mp4"]
            for k, p in zip("AB", files):
                shutil.copyfile(app / f"samples/{k}.mp4", p)
            with page.expect_file_chooser() as picked:
                click("bind-videos")
            picked.value.set_files(files[::-1])
            expect(node("project-resume")).to_be_enabled()
            ui.snap("project-rebind")
            click("project-resume")
            expect(node("project-dialog")).not_to_be_visible()
            ui.clocks(5.25, 5.75)
            expect(node("unlink")).to_be_visible()
            expect(node("rate")).to_have_value("0.5")
            for k, f in zip("ab", files):
                expect(node("name-" + k)).to_have_text(f.name)
            ui.jump(1)
            ui.clocks(4.5, 5.0)
            ui.live_region()
            for r, shot in zip(first, ui.raw()):
                compare_stills(r, shot, "移动重绑")
            result["rebound"] = [node("name-" + k).text_content() for k in "ab"]
            ui.snap("project-restored")
            ui.report("project-restored-report", [(first, PATCH, TITLE, (4.5, 5.0))])
            result["invalid"] = {}
            for bad, alter in [
                ("rect", lambda r: r["rect"].update(x=2)),
                ("time", lambda r: r["a"].update(time=7)),
                ("id", lambda r: r.update(id=-1)),
                ("image", lambda r: r["a"].update(image="file:///forbidden.png")),
                ("dimension", lambda r: r["a"]["source"].update(width=800)),
                ("kind", lambda r: r.update(kind="__proto__")),
            ]:
                data = json.loads(project.read_text(encoding="utf-8"))
                alter(data["issues"][0])
                broken = folder / (bad + ".json")
                broken.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                result["invalid"][bad] = check_rejected(broken)
            open_dialog(project)
            expect(node("bind-panel")).to_be_visible()
            click("bind-sample")
            expect(node("project-resume")).to_be_enabled()
            click("project-resume")
            expect(node("project-dialog")).not_to_be_visible()
            ui.clocks(5.25, 5.75)
            expect(node("count")).to_have_text("1")
            ui.jump(1)
            page.locator('[data-edit="1"]').click()
            node("observation").fill("【样例批注】重新打开项目后修改文字，已检查 Forms 右端。")
            ui.save()
            download("save-project", folder / "again.motionlab.json")
            again = json.loads((folder / "again.motionlab.json").read_text(encoding="utf-8"))
            require("修改文字" in again["issues"][0]["observation"], "再次保存未保留修改")
            for key in "ab":
                require(
                    original["issues"][0][key]["image"] == again["issues"][0][key]["image"],
                    "编辑项目改变了原始图像",
                )
            require(not result["errors"] and not result["external_requests"], str(result))
            result["passed"] = True
        except Exception:
            ui.snap("project-failure")
            raise
        finally:
            ctx.close()
            browser.close()
            text = json.dumps(result, ensure_ascii=False, indent=2)
            (out / "project.json").write_text(text + "\n", encoding="utf-8")
            print(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, default=Path("test-results/project"))
    args = parser.parse_args()
    run(args.app.resolve(), args.out.resolve())
