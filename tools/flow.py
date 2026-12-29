"""Optional offline two-frame optical flow. No dependency from the workbench."""

import argparse
import base64
from fractions import Fraction
from html import escape
import json
import math
from pathlib import Path
import subprocess
import sys

MAX_SIDE = 960
LOCAL = ["-v", "error", "-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm"]


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def run(command):
    try:
        result = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, timeout=180)
    except FileNotFoundError:
        raise ValueError(f"请安装 {command[0]} 并加入 PATH。") from None
    except subprocess.TimeoutExpired:
        raise ValueError(f"{command[0]} 处理超时，请尝试较短的片段。") from None
    check(
        not result.returncode and not result.stderr,
        f"{command[0]} 无法完整解码。请检查视频、格式与 FFmpeg 版本。",
    )
    return result.stdout


def seconds(value):
    return f"{float(value):.6f}".rstrip("0").rstrip(".") + " s"


def decode(path, t, interval):
    check(path.is_file(), "找不到本地视频文件。")
    # Decode from the beginning. Keep timestamps in integer stream ticks. A short
    # look-ahead also lets us check the next PTS when duration is unavailable.
    fields = (
        "format=start_time:stream=width,height,time_base,sample_aspect_ratio,start_pts,duration_ts"
        ":stream_side_data=rotation:frame=pts,duration,pkt_duration,width,height,sample_aspect_ratio"
    )
    info = json.loads(
        run(
            [
                "ffprobe",
                *LOCAL,
                "-threads",
                "2",
                "-select_streams",
                "V:0",
                "-read_intervals",
                f"%+{float(t + interval + 2):.6f}",
                "-show_entries",
                fields,
                "-of",
                "json",
                str(path),
            ]
        )
    )
    frames = info.get("frames", [])
    check(info.get("streams") and frames, "没有可解码的视频帧。")
    stream = info["streams"][0]
    w, h = stream["width"], stream["height"]
    check(all((f["width"], f["height"]) == (w, h) for f in frames), "暂不支持中途改变尺寸的视频。")
    check(
        all(f.get("sample_aspect_ratio") in (None, "1:1", "0:1") for f in [stream, *frames]),
        "暂不支持非方形像素。请先按显示比例转码。",
    )
    rotation = next((s["rotation"] for s in stream.get("side_data_list", []) if "rotation" in s), 0)
    check(rotation % 90 == 0, "暂不支持非直角旋转。")
    if rotation % 180:
        w, h = h, w  # FFmpeg autorotation
    scale = min(1, MAX_SIDE / max(w, h))
    size = round(w * scale), round(h * scale)
    check(min(size) >= 32, "画面太窄，无法可靠跟踪。")

    tick = Fraction(stream["time_base"])
    check(tick > 0, "视频时间基准无效。")
    origin = Fraction(info.get("format", {}).get("start_time", "0"))
    check(
        all("pts" in f for f in frames) and all(a["pts"] < b["pts"] for a, b in zip(frames, frames[1:])),
        "视频帧缺少时间戳，或时间戳没有严格递增。",
    )

    def at(time):
        target = (time + origin) / tick
        missing = f"{seconds(time)} 无对应画面。请核对两侧时间和间隔。"
        if "duration_ts" in stream:
            check(target < stream.get("start_pts", frames[0]["pts"]) + stream["duration_ts"], missing)
        i = next((i for i in reversed(range(len(frames))) if frames[i]["pts"] <= target), None)
        check(i is not None, missing)
        frame = frames[i]
        duration = frame.get("duration") or frame.get("pkt_duration", 0)
        # Never extend a final frame indefinitely, or step across a known gap.
        check(target < frame["pts"] + duration if duration > 0 else i + 1 < len(frames), missing)
        return frame["pts"]

    p, q = at(t), at(t + interval)
    check(q > p, "两个时刻落在同一帧，请加大间隔。")
    select = f"select='eq(pts,{p})+eq(pts,{q})'"
    if size != (w, h):
        select += f",scale={size[0]}:{size[1]}:flags=area"
    raw = run(
        [
            "ffmpeg",
            *LOCAL,
            "-nostdin",
            "-xerror",
            "-threads",
            "2",
            "-copyts",
            "-i",
            str(path),
            "-map",
            "0:V:0",
            "-an",
            "-sn",
            "-dn",
            "-vf",
            select,
            "-frames:v",
            "2",
            "-fps_mode",
            "passthrough",
            "-pix_fmt",
            "bgr24",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    check(len(raw) == 2 * size[0] * size[1] * 3, "未取得两张指定时间戳的画面。")
    images = np.frombuffer(raw, np.uint8).reshape(2, size[1], size[0], 3)
    return images, (w, h), (p, q), tick, origin


def track(images):
    a, b = (cv2.cvtColor(im, cv2.COLOR_BGR2GRAY) for im in images)
    h, w = a.shape
    points = cv2.goodFeaturesToTrack(a, 500, 0.01, max(9, max(w, h) / 48), blockSize=5)
    if points is None:
        return 0, []
    options = dict(
        winSize=(21, 21),
        maxLevel=3,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01),
    )

    def follow(start, end, xy):
        nxt, status, error = cv2.calcOpticalFlowPyrLK(start, end, xy, None, **options)
        valid = (
            (status[:, 0] == 1)
            & (error[:, 0] <= 20)
            & (nxt[:, 0] >= 0).all(axis=1)
            & (nxt[:, 0] < [w, h]).all(axis=1)
        )
        return nxt, valid

    end, good = follow(a, b, points)
    if not good.any():
        return len(points), []
    src, dst = points[good], end[good]
    back, ok = follow(b, a, dst)
    ok &= np.linalg.norm((back - src)[:, 0], axis=1) <= 1
    return len(points), list(zip(src[ok, 0].tolist(), dst[ok, 0].tolist()))


def overlay(images):
    count, pairs = track(images)
    marks, movement = [], []
    directions = [0] * 8
    for (x, y), (u, v) in pairs:
        dx, dy = u - x, v - y
        distance = math.hypot(dx, dy)
        if distance < 1:
            marks.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="1.7"/>')
            continue
        movement.append((dx, dy))
        directions[math.floor(math.atan2(dy, dx) * 4 / math.pi + 0.5) % 8] += 1
        # Arrow tips remain at the tracked positions even for short vectors.
        k = min(0.55, 6 / distance)
        a, b = u - k * dx, v - k * dy
        sx, sy = -k * dy / 2, k * dx / 2
        marks.append(
            f'<path d="M{x:.2f} {y:.2f} L{u:.2f} {v:.2f} M{a + sx:.2f} {b + sy:.2f} '
            f'L{u:.2f} {v:.2f} L{a - sx:.2f} {b - sy:.2f}">'
            f"<title>Δx {dx:+.2f} px · Δy {dy:+.2f} px</title></path>"
        )
    if movement:
        mx, my = np.median(movement, axis=0)
        summary = f"箭头分量中位数　Δx {mx:+.2f}　Δy {my:+.2f} px"
        bins = "".join(f"<span>{icon} {n}</span>" for icon, n in zip("→↘↓↙←↖↑↗", directions))
    else:
        summary = "通过筛选的点位移均小于 1 px" if pairs else "没有可靠跟踪点，无法判断运动方向"
        bins = ""
    counts = f"角点 {count}　通过筛选 {len(pairs)}　箭头 {len(movement)}"
    return "".join(marks), counts, summary, bins


def png(image):
    ok, data = cv2.imencode(".png", image, [cv2.IMWRITE_PNG_COMPRESSION, 5])
    check(ok, "无法写入 PNG。")
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def panel(label, path, t, interval):
    try:
        images, source, pts, tick, origin = decode(path.resolve(), t, interval)
    except ValueError as exc:
        raise ValueError(f"{label} · {exc}") from None
    h, w = images.shape[1:3]
    marks, counts, summary, bins = overlay(images)
    first, last = map(png, images)
    start, end = (seconds(p * tick - origin) for p in pts)
    elapsed = (pts[1] - pts[0]) * tick
    html = f'''<article style="--plot:{w * 50 / h:.4f}vh;--thumb:{w * 28 / h:.4f}vh">
<h2><b>{label}</b> <bdi>{escape(path.name)}</bdi></h2>
<p>指定　{seconds(t)} → {seconds(t + interval)}</p>
<p>取帧　{start} → {end}　间隔 {seconds(elapsed)}</p>
<div class="plot"><img alt="{label} 起点画面" src="{first}">
<svg viewBox="0 0 {w} {h}" role="img" aria-label="{label} 运动方向估计">
<g>{marks}</g></svg></div>
<p class="counts">{counts}</p><strong>{summary}</strong>
<div class="directions" aria-label="各方向箭头数量">{bins}</div>
<div class="pair">
<figure><figcaption>起点原图 · {start}</figcaption><img src="{first}" alt="{label} 起点无标记"></figure>
<figure><figcaption>终点原图 · {end}</figcaption><img src="{last}" alt="{label} 终点无标记"></figure>
</div>
<p>显示尺寸 {source[0]} × {source[1]}　分析及插图 {w} × {h} px</p>
<p>PTS　{pts[0]} → {pts[1]}　时基 {tick} s　容器起点 {seconds(origin)}</p>
</article>'''
    return html, elapsed, (source, w, h)


STYLE = """
*{box-sizing:border-box}body{margin:auto;padding:24px clamp(14px,3vw,52px) 40px;max-width:1660px;
font:14px/1.6 "Segoe UI","Microsoft YaHei","Noto Sans CJK SC",sans-serif;font-variant-numeric:tabular-nums;
background:#101114;color:#bdc2cd}h1,h2,p,figure{margin:0}h1,h2,strong{color:#f3f4f6}h1{font-size:25px}
header,h2{display:flex;gap:12px;align-items:center}header{justify-content:space-between;flex-wrap:wrap;margin-bottom:8px}
em{font-style:normal;color:#bcf474;font-weight:700}b{background:#96e9c0;color:#161920;border-radius:5px;padding:0 8px}
article+article b{background:#b9b0fe}h2{margin-bottom:9px;font-size:17px}bdi{min-width:0;overflow-wrap:anywhere}
main,.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin:18px 0}
article{background:#1b1d22;border:1px solid #32353c;border-radius:12px;padding:16px}
img{display:block;width:100%;height:auto;border-radius:5px}figcaption{margin-bottom:6px}
.plot{margin:12px auto;position:relative;max-width:var(--plot)}.plot img{filter:brightness(.72)}
.pair img{max-width:var(--thumb);margin:auto}.notice{margin-top:8px;color:#ffce85}
.directions{display:flex;flex-wrap:wrap;gap:0 15px;color:#bcf474;margin-top:3px}
svg{position:absolute;inset:0;width:100%;height:100%}g{filter:drop-shadow(0 1px 1px #000)}
circle{fill:#daebff;stroke:#152132;stroke-width:.8}path{fill:none;stroke:#bcff53;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.counts{color:#d4d7dc}strong{font-size:16px}.pair{gap:10px;margin:12px 0}footer,article p,figcaption{font-size:13px}
footer p+p{margin-top:5px}@media(max-width:820px){main{grid-template-columns:minmax(0,1fr)}}
@media print{body,article{background:white;color:#333;padding:6px}h1,h2,em,strong,.counts,.notice,.directions{color:#111}
article{break-inside:avoid}*{print-color-adjust:exact;-webkit-print-color-adjust:exact}}
"""


def report(args):
    interval = args.interval
    a, dt_a, size_a = panel("A", args.a, args.time_a, interval)
    b, dt_b, size_b = panel("B", args.b, args.time_b, interval)
    warnings = []
    if dt_a != dt_b:
        warnings.append(f"实际帧间隔不同，A 为 {seconds(dt_a)}，B 为 {seconds(dt_b)}。")
    if size_a != size_b:
        warnings.append("两侧尺寸不同，分别按各自分析图绘制。")
    notice = '<p class="notice">' + "".join(warnings) + "请勿直接比较箭头长度。</p>" if warnings else ""
    offset = args.time_b - args.time_a
    return f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'">
<title>运动方向 · MotionLab</title><style>{STYLE}</style>
<body><header><h1>MotionLab　运动方向</h1>
<p>指定偏移 B − A　{float(offset):+.6f} s　　指定间隔　{seconds(interval)}</p></header>
<p><em>绿色箭头</em> 从起点指向估计终点，长度按分析图像素绘制，底图已压暗。浅色圆点表示位移小于 1 px。向右为 +x，向下为 +y。</p>{notice}
<main>{a}{b}</main>
<footer>
<p>各侧独立跟踪。取帧时间为帧显示时间戳 PTS × 时基减去容器起点，可能早于指定时间。两幅无标记原图均按分析尺寸保存，长边超过 960 px 时等比缩小。</p>
<p>OpenCV {cv2.__version__} · 金字塔 Lucas–Kanade 稀疏光流。仅保留双向匹配且往返误差 ≤ 1 px 的点。每个箭头归入八个方向中最接近的一组。分量中位数可能掩盖局部或相反方向的运动。</p>
<p>低纹理、重复图案、遮挡、缩放、压缩及大位移都可能造成漏检或误配。这里的 px 属于分析图，不等于 CSS 像素。仅供观察，无法由此判断元素速度、网页性能、还原度或原因。</p>
</footer></body></html>"""


def time_arg(text):
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("请输入非负有限秒数。")
    return Fraction(str(value))


def main():
    parser = argparse.ArgumentParser(
        description="比较已手动对齐的两段本地视频在指定间隔内的运动方向。时间单位为秒。"
    )
    parser.add_argument("a", type=Path, help="A 视频路径")
    parser.add_argument("b", type=Path, help="B 视频路径")
    parser.add_argument("--time-a", required=True, type=time_arg, help="A 起点")
    parser.add_argument("--time-b", required=True, type=time_arg, help="B 起点")
    parser.add_argument("--interval", required=True, type=time_arg, help="两侧取样间隔")
    parser.add_argument("--output", required=True, type=Path, help="新的 .html 文件")
    args = parser.parse_args()
    if not args.interval:
        parser.error("间隔必须大于零。")
    if args.output.suffix.lower() != ".html" or args.output.exists():
        parser.error("请为输出指定尚不存在的 .html 文件。")
    global cv2, np
    try:
        import cv2
        import numpy as np
    except ImportError:
        parser.error("请安装 opencv-python-headless 和 numpy，详见 docs/光流.md。")
    cv2.setNumThreads(1)
    try:
        html = report(args)
        with args.output.open("x", encoding="utf-8") as f:
            f.write(html)
    except (ValueError, OSError, cv2.error, OverflowError) as exc:
        sys.exit(f"未生成报告。{exc}")
    print("已生成", args.output)


if __name__ == "__main__":
    main()
