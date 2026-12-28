"""Create an optional, non-destructive PiP from one local recording session."""

import argparse
import json
import subprocess as sp
from pathlib import Path


def main():
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path, help="session.json 所在目录")
    p.add_argument("--crop", type=int, nargs=4, metavar=("X", "Y", "W", "H"))
    p.add_argument("--seconds", type=int, default=10)
    p.add_argument("--start", type=float, default=0)
    p.add_argument("--output", default="preview.mp4")
    args = p.parse_args()
    folder = args.folder.resolve()
    meta = json.loads((folder / "session.json").read_text(encoding="utf8"))
    if meta["status"] != "done":
        p.error("请等录制成功结束")
    if args.seconds <= 0 or not 0 <= args.start < meta["duration_ms"] / 1000:
        p.error("时间范围无效")
    track = meta["media"]["codex"]["files"][0]
    x, y, w, h = args.crop or (0, 0, track["width"], track["height"])
    if (
        min(x, y) < 0
        or min(w, h) < 2
        or x + w > track["width"]
        or y + h > track["height"]
    ):
        p.error("裁切范围超出 Codex 原始画面")
    if Path(args.output).name != args.output or not args.output.lower().endswith(
        ".mp4"
    ):
        p.error("请使用新的 MP4 文件名")
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-xerror", "-n"]
    for name in ("game", "codex", "audio"):
        cmd += [
            "-ss",
            str(args.start),
            "-f",
            "concat",
            "-safe",
            "1",
            "-i",
            name + ".ffconcat",
        ]
    cmd += [
        "-filter_complex",
        (
            "[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1[game];"
            f"[1:v]crop={w}:{h}:{x}:{y},scale=960:920:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            "setsar=1,pad=iw+6:ih+6:3:3:color=0x253647[notes];"
            "[game][notes]overlay=W-w-40:H-h-40:eof_action=repeat[out]"
        ),
        "-map",
        "[out]",
        "-map",
        "2:a",
        "-t",
        str(args.seconds),
        "-c:v",
        "h264_nvenc",
        "-preset",
        "p5",
        "-rc",
        "vbr",
        "-b:v",
        "8M",
        "-maxrate",
        "12M",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
        args.output,
    ]
    sp.run(cmd, cwd=folder, check=True)
    print(folder / args.output)


if __name__ == "__main__":
    main()
