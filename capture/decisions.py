"""Render only public, authored notes. ASS is an editable transparent overlay."""

import csv
import json
from pathlib import Path


def clock(ms, ass=False):
    seconds, frac = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if ass:
        return f"{hours}:{minutes:02}:{seconds:02}.{frac // 10:02}"
    return f"{hours:02}:{minutes:02}:{seconds:02},{frac:03}"


HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Note,Microsoft YaHei,32,&H00F8F7ED,&H00000000,&H00170E08,&H64000000,0,0,0,0,100,100,0,0,1,1,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def plain(value):
    return (
        " ".join(str(value).split())
        .replace("\\", "＼")
        .replace("{", "｛")
        .replace("}", "｝")
    )


def wrap(text, width, limit):
    """Balance Chinese lines and prefer clause boundaries over arbitrary breaks."""
    from math import ceil

    if len(text) > width * limit:
        text = text[: width * limit - 1] + "…"
    rows = []
    while len(text) > width:
        lines = ceil(len(text) / width)
        mid = ceil(len(text) / lines)
        lo = max(1, len(text) - width * (lines - 1), mid - 4)
        split = min(
            range(lo, width + 1),
            key=lambda i: (
                abs(i - mid)
                + (8 if text[i] in "。，、！？；”" else 0)
                - (5 if text[i - 1] in "。，、 ·" else 0)
            ),
        )
        rows.append(text[:split].strip())
        text = text[split:].strip()
    return rows + ([text] if text else [])


def export(folder, entries, duration):
    notes = [e for e in entries if e.get("type") == "decision"]
    ass = [HEADER]
    srt = []
    with (folder / "decisions.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["时间", "选择", "依据", "局势", "记录时的结果"])
        for i, n in enumerate(notes):
            start = n["ms"]
            end = min(
                start + 10000,
                duration,
                notes[i + 1]["ms"] if i + 1 < len(notes) else duration,
            )
            title, reason, context, result = [
                plain(n.get(k, "")) for k in ("text", "reason", "situation", "outcome")
            ]
            writer.writerow(
                [
                    clock(start),
                    *[
                        ("'" + x) if x.startswith(("=", "+", "-", "@")) else x
                        for x in (title, reason, context, result)
                    ],
                ]
            )
            if end - start < 10:
                continue
            srt.append(
                f"{len(srt) + 1}\n{clock(start)} --> {clock(end)}\n{title}\n{reason}".rstrip()
                + "\n\n"
            )
            # Keep a fixed safe zone above the Frostpunk build menu.
            heading = wrap(title, 20, 2)
            body = wrap(reason, 24, 4)
            h = 52 + len(heading) * 49 + len(body) * 39

            def line(layer, style, txt, start=start, end=end):
                ass.append(
                    f"Dialogue: {layer},{clock(start, True)},{clock(end, True)},Note,,0,0,0,,{{\\fad(140,180){style}}}{txt}\n"
                )

            line(
                0,
                rf"\pos(72,{878 - h})\p1\bord0\1c&H241910&\1a&H22&",
                f"m 0 0 l 838 0 838 {h} 0 {h}",
            )
            line(
                1,
                rf"\pos(72,{878 - h})\p1\bord0\1c&H80CCF2&",
                f"m 0 0 l 5 0 5 {h} 0 {h}",
            )
            for j, t in enumerate(heading):
                line(2, rf"\pos(101,{898 - h + j * 49})\fs38\b1\1c&H9BDFFA&", t)
            for j, t in enumerate(body):
                line(2, rf"\pos(101,{910 - h + len(heading) * 49 + j * 39})", t)
    (folder / "decisions.ass").write_text("".join(ass), encoding="utf-8-sig")
    (folder / "decisions.srt").write_text("".join(srt), encoding="utf-8-sig")


if __name__ == "__main__":
    import sys

    folder = Path(sys.argv[1])
    state = json.loads((folder / "session.json").read_text(encoding="utf8"))
    if state["status"] != "done":
        raise SystemExit("请先完成录制")
    export(
        folder,
        [
            json.loads(s)
            for s in (folder / "events.jsonl").read_text(encoding="utf8").splitlines()
        ],
        state["duration_ms"],
    )
