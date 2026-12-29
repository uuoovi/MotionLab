"""Live playback, controller and race checks in a local browser."""

from pathlib import Path
import base64
import io
import os
import json
import argparse
import shutil
from playwright.sync_api import sync_playwright, expect
from PIL import Image
from media.read_frame import read_frame


def run(app, out):
    out.mkdir(parents=True, exist_ok=True)
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.environ.get("BROWSER_PATH") or shutil.which("chromium")
        )
        page = browser.new_page(offline=True, viewport={"width": 1366, "height": 768})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(7000)
        page.goto((app / "index.html").as_uri())
        page.click("#sample")
        records = {"browser": browser.version, "errors": errors}

        def ready():
            page.wait_for_selector("#mark:enabled")

        def wait_for_media(side, seconds):
            page.locator("#video-" + side).evaluate(
                """async (v, t)=>{
                const start=performance.now();
                while (v.currentTime<=t) {
                    if (performance.now()-start>5000) throw Error('Video playback stalled at '+v.currentTime);
                    await new Promise(r=>requestAnimationFrame(r));
                }
            }""",
                seconds,
            )

        def seek(side, t, wait=True):
            page.fill("#time-" + side, str(t))
            page.press("#time-" + side, "Enter")
            if wait:
                ready()

        def pos():
            return page.evaluate("""()=>['a','b'].map(k=>+document.querySelector('#range-'+k).value)""")

        def check(a, b):
            ready()
            assert pos() == [a, b], (a, b, pos())

        def frames():
            return [
                read_frame(
                    Image.open(
                        io.BytesIO(
                            base64.b64decode(
                                page.locator("#frame-" + k).evaluate(
                                    "node=>node.toDataURL().split(',')[1]"
                                )
                            )
                        )
                    )
                )
                for k in "ab"
            ]

        def jump(slider, times):
            return page.evaluate(
                """({slider,times})=>times.map(t=>{
                const r=document.querySelector('#range-'+slider);
                r.value=t;r.dispatchEvent(new Event('input',{bubbles:true}));
                return document.querySelector('#mark').disabled;
            })""",
                {"slider": slider, "times": times},
            )

        try:
            check(0, 0)
            page.click("#play-a")
            wait_for_media("a", 0.22)
            assert page.locator("#mark").is_disabled()
            page.click("#play-a")
            ready()
            assert pos()[0] > 0.2 and pos()[1] == 0, pos()
            records["solo_a"] = pos()
            page.click("#play-b")
            wait_for_media("b", 0.18)
            page.click("#play-b")
            ready()
            records["solo_b"] = pos()
            assert pos()[1] > 0.15 and pos()[0] == records["solo_a"][0]
            seek("a", "00:01.250")
            seek("b", "1.75")
            page.click("#align")
            check(1.25, 1.75)
            assert frames() == [30, 30]
            page.click("#offset-plus")
            check(1.25, 1.76)
            page.click("#offset-minus")
            check(1.25, 1.75)
            page.click("#back-a")
            check(1.21, 1.71)
            page.click("#next-b")
            check(1.25, 1.75)
            page.select_option("#rate", "0.5")
            page.click("#joint-play")
            wait_for_media("a", 1.52)
            live = page.locator("video").evaluate_all(
                "vs=>vs.map(v=>({time:v.currentTime,rate:v.playbackRate,paused:v.paused}))"
            )
            records["live"] = live
            assert all(not v["paused"] for v in live) and live[0]["rate"] == 0.5
            assert abs(live[1]["time"] - live[0]["time"] - 0.5) < 0.1
            page.click("#play-b")
            ready()
            records["paused"] = pos()
            records["paused_frames"] = frames()
            assert abs(pos()[1] - pos()[0] - 0.5) < 0.001
            assert abs(frames()[0] - frames()[1]) <= 1
            slider = page.locator("#range-b").bounding_box()
            y = slider["y"] + slider["height"] / 2
            page.mouse.move(slider["x"] + slider["width"] * 0.26, y)
            page.mouse.down()
            page.mouse.move(slider["x"] + slider["width"] * 0.62, y, steps=8)
            page.mouse.up()
            ready()
            records["drag_b"] = pos()
            assert 4.9 < pos()[1] < 5.6 and abs(pos()[1] - pos()[0] - 0.5) < 0.001
            assert abs(frames()[0] - frames()[1]) <= 1
            # Exercise both coalesced and already in-flight decoder requests.
            blocked = jump("a", [0.25, 4, 2.75])
            page.evaluate("()=>new Promise(r=>requestAnimationFrame(r))")
            blocked += jump("b", [2, 3.5, 5])
            check(4.5, 5)
            assert all(blocked) and frames() == [108, 108]
            records["race"] = {"blocked": blocked, "frame_numbers": frames()}
            page.screenshot(path=out / "transport.png")
            # Follow the sample order as a recipient would. Observe the real
            # playing video on both sides of the occlusion as well as within it.
            seek("a", 3.5)
            check(3.5, 4)
            assert frames() == [84, 84]
            page.select_option("#rate", "0.5")
            page.click("#joint-play")
            records["slow_review"] = []
            for target, covered in [(3.68, False), (4.45, True), (5.25, False)]:
                wait_for_media("a", target)
                point = page.evaluate("""() => {
                    const a = document.querySelector('#video-a');
                    const b = document.querySelector('#video-b');
                    const c = document.createElement('canvas');
                    c.width = c.height = 8;
                    const ctx = c.getContext('2d');
                    ctx.drawImage(b, 260, 212, 8, 8, 0, 0, 8, 8);
                    return {times:[a.currentTime,b.currentTime], speed:a.playbackRate,
                         playing: !a.paused && !b.paused, blocked:document.querySelector('#mark').disabled,
                         rgb:[...ctx.getImageData(4,4,1,1).data].slice(0,3)};
                }""")
                records["slow_review"].append(point)
                assert point["playing"] and point["blocked"] and point["speed"] == 0.5
                assert abs(point["times"][1] - point["times"][0] - 0.5) < 0.1, point
                red, green, blue = point["rgb"]
                assert (blue > max(red, green) + 100) == covered, point
                if covered:
                    page.screenshot(path=out / "half-speed.png")
            wait_for_media("a", 5.5)
            page.click("#joint-play")
            ready()
            records["slow_stop"] = pos()
            for t, number in [(5, 120), (4.5, 108), (5, 120)]:
                seek("a", t)
                check(t, t + 0.5)
                assert frames() == [number, number]
            seek("b", 0.125, False)
            expect(page.locator("#missing-a")).to_be_visible()
            assert page.locator("#mark").is_disabled()
            page.click("#return")
            check(0, 0.5)
            page.click("#unlink")
            seek("a", 7.7)
            seek("b", 8.2)
            page.click("#align")
            page.select_option("#rate", "2")
            page.click("#joint-play")
            check(7.999, 8.499)
            assert frames() == [191, 191], frames()
            records["end_aligned"] = [pos(), frames()]
            seek("a", 8, False)
            for key in "ab":
                expect(page.locator("#missing-" + key)).to_be_visible()
                expect(page.locator("#picture-" + key)).not_to_be_visible()
            for key in ("mark", "heat", "curve", "wipe", "save-project"):
                expect(page.locator("#" + key)).to_be_disabled()
            records["typed_end"] = [page.locator("#time-" + k).input_value() for k in "ab"]
            assert records["typed_end"] == ["00:08.000", "00:08.500"]
            page.screenshot(path=out / "exclusive-end.png")
            page.click("#return")
            check(7.999, 8.499)
            assert frames() == [191, 191]
            page.click("#unlink")
            seek("b", 60, False)
            expect(page.locator("#missing-b")).to_be_visible()
            expect(page.locator("#picture-a")).to_be_visible()
            expect(page.locator("#mark")).to_be_disabled()
            page.click("#return")
            check(7.999, 8.499)
            seek("a", 7)
            seek("b", 8.25)
            page.click("#align")
            page.click("#joint-play")
            expect(page.locator("#missing-b")).to_be_visible()
            expect(page.locator("#mark")).to_be_disabled()
            records["end_outside"] = "B " + page.locator("#missing-b").inner_text()
            page.click("#unlink")
            ready()
            seek("a", 0.25)
            seek("b", 3.75)
            check(0.25, 3.75)
            assert not errors, errors
            records["passed"] = True
        except Exception:
            page.screenshot(path=out / "transport-failure.png")
            records["passed"] = False
            raise
        finally:
            text = json.dumps(records, ensure_ascii=False, indent=2)
            (out / "transport.json").write_text(text + "\n", encoding="utf-8")
            print(text)
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, default=Path("test-results/transport"))
    args = parser.parse_args()
    run(args.app.resolve(), args.out.resolve())
