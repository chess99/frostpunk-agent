"""Recording defaults shared by preflight and the live FFmpeg workers."""

import subprocess as sp


def game_size(window):
    """Fit inside 1080p without upscaling or cropping the HUD."""
    w, h = window["width"], window["height"]
    scale = min(1, 1920 / w, 1080 / h)
    return dict(window, width=round(w * scale / 2) * 2, height=round(h * scale / 2) * 2)


def video_options(track, fps, codec):
    if track == "codex":
        # Spend bits on text updates without filling a bitrate budget on still frames.
        codec = "h264"
        rate = ["-cq", "21", "-b:v", "0", "-maxrate", "4M"]
    else:
        # A CQ target overrides average bitrate control in NVENC VBR mode.
        avg, peak = {
            ("av1", 30): (5, 8),
            ("av1", 60): (8, 12),
            ("h264", 30): (7, 11),
            ("h264", 60): (10, 16),
        }[codec, fps]
        rate = ["-b:v", f"{avg}M", "-maxrate", f"{peak}M"]
    return [
        "-c:v",
        codec + "_nvenc",
        "-preset",
        "p5",
        "-rc",
        "vbr",
        *rate,
        "-bf",
        "0",
        "-g",
        str(2 * fps),
        "-forced-idr",
        "1",
    ]


def choose_codec(requested, fps, windows):
    """Exercise the driver with synthetic frames at the actual output sizes."""

    def test(window, rate, codec):
        size = f"{window['width']}x{window['height']}"
        result = sp.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-f",
                "lavfi",
                "-i",
                f"color=s={size}:r={rate},format=nv12",
                "-frames:v",
                "2",
                *video_options(window["track"], rate, codec),
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            check=False,
            creationflags=getattr(sp, "CREATE_NO_WINDOW", 0),
            timeout=8,
        )
        if result.returncode:
            error = result.stderr.decode("utf8", "replace").strip().splitlines()
            return f"{window['track']} {codec} {size} 编码失败 " + (
                error[0] if error else ""
            )

    game, codex = windows
    error = test(codex, 15, "h264")
    if error:
        raise ValueError(error)
    for codec in ("av1", "h264") if requested == "auto" else (requested,):
        error = test(game, fps, codec)
        if not error:
            return codec
    raise ValueError(error)


def audio_options():
    # Keep the negative AAC priming timestamp for the first M4A edit list.
    # Segment boundaries fall on 1024-sample packets. Avoid per-file ms rounding.
    return [
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-avoid_negative_ts",
        "disabled",
        "-segment_format_options",
        "movie_timescale=48000",
    ]
