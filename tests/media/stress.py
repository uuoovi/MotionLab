"""Derive test recordings only from the shipped MP4s and FFmpeg's silent audio."""

from hashlib import sha256
import json
import subprocess


def create(app, root):
    reference = app / "samples/A.mp4"
    vertical = app / "samples/portrait.mp4"

    def encode(name, *args, pipe=False):
        dst = root / name
        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n", *map(str, args)]
        if pipe:
            dst.write_bytes(subprocess.check_output(cmd + ["-f", "webm", "pipe:1"]))
        else:
            subprocess.run(cmd + [str(dst)], check=True)
        return dst

    h264 = [
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "veryfast",
        "-crf",
        "14",
        "-threads",
        "2",
    ]
    vp9 = [
        "-c:v",
        "libvpx-vp9",
        "-threads",
        "2",
        "-deadline",
        "realtime",
        "-cpu-used",
        "8",
        "-b:v",
        "0",
        "-crf",
        "20",
    ]
    short = encode("short.mp4", "-i", reference, "-frames:v", 96, "-c", "copy")
    for name, delay in [("audio-tail", 0), ("delayed", 1.5)]:
        encode(
            name + ".mp4",
            "-itsoffset",
            delay,
            "-i",
            short,
            "-f",
            "lavfi",
            "-i",
            "anullsrc=cl=mono:r=48000:d=8",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
        )
    # Long keyframe intervals and reordered frames, including the corrupted-tail case.
    long = encode("long.mp4", "-i", reference, *h264, "-g", 144, "-bf", 3, "-movflags", "+faststart")
    (root / "truncated.mp4").write_bytes(long.read_bytes()[: long.stat().st_size * 64 // 100])
    encode("half.mp4", "-i", reference, "-vf", "scale=320:180", *h264)
    encode(
        "hd.mp4",
        "-t",
        5,
        "-i",
        reference,
        "-vf",
        "scale=1920:1080:flags=lanczos",
        *h264,
        "-bf",
        3,
        "-g",
        120,
        "-keyint_min",
        120,
        "-sc_threshold",
        0,
    )
    encode("rotated.mp4", "-display_rotation:v:0", 90, "-t", 3, "-i", reference, "-c:v", "copy")
    encode("transposed.mp4", "-t", 3, "-i", reference, "-vf", "transpose=cclock", *h264)
    encode("anamorphic.mp4", "-t", 3, "-i", reference, "-vf", "setsar=4/3", *h264)
    encode(
        "vfr.mp4",
        "-i",
        reference,
        "-vf",
        "select='if(lte(t,2),1,if(lte(t,4),not(mod(n,12)),1))'",
        "-fps_mode",
        "vfr",
        *h264,
        "-bf",
        3,
    )
    encode("fractional.mp4", "-i", reference, "-frames:v", 97, "-c", "copy")
    encode("vp9.webm", "-t", 3, "-i", reference, *vp9)
    encode("vertical.webm", "-t", 2, "-i", vertical, *vp9)
    concat = root / "concat.txt"
    concat.write_text("file 'vp9.webm'\nfile 'vertical.webm'\n", encoding="ascii")
    encode("dynamic.webm", "-f", "concat", "-safe", 0, "-i", concat, "-c", "copy")
    encode(
        "vp8.webm",
        "-t",
        3,
        "-i",
        reference,
        "-c:v",
        "libvpx",
        "-deadline",
        "realtime",
        "-cpu-used",
        8,
        "-threads",
        2,
        "-b:v",
        "2M",
    )
    encode("stream.webm", "-t", 3, "-i", reference, *vp9, pipe=True)
    (root / "broken.mp4").write_bytes(b"broken data instead of an mp4")
    (root / "empty.mp4").touch(exist_ok=False)
    # Preserve just the ffprobe facts, not all transcoded files, in the evidence bundle.
    info = {}
    for file in sorted(root.iterdir()):
        if file.suffix not in (".webm", ".mp4"):
            continue
        summary = {"bytes": file.stat().st_size, "sha256": sha256(file.read_bytes()).hexdigest()}
        if file.stem not in ("empty", "broken", "truncated"):
            probe = subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_name,width,height,sample_aspect_ratio,start_time,duration,has_b_frames,nb_frames:stream_side_data=rotation",
                    "-of",
                    "json",
                    str(file),
                ]
            )
            summary["streams"] = json.loads(probe)["streams"]
        info[file.name] = summary
    return info
