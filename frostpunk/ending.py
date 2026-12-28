"""Read the live Chinese New Home closing sequence, without sending any input."""

import re
import time

from .ui import walk


def captions(game):
    # The time panel disappears before the epilogue, so start from the last
    # text control, and accept it only if attached to a live cinematic screen.
    ptr = game.global_ptr(0x2A8ADE8)
    for _ in range(48):
        if not ptr:
            return []
        if game.classname(ptr) == "UIScreen":
            return [
                n.text.strip()
                for n in walk(game, game.num(ptr + 0x220))
                if n.text and "/EXT_CINEMATICS_PANEL/" in n.path()
            ]
        ptr = game.num(ptr + 0x230)
    return []


def decode(lines):
    result = {}
    for line in lines:
        if line == "我们熬过来了":
            result["结局"] = "生还"
        elif line == "但是我们并没有越界":
            result["评价"] = "没有越界"
        elif line == "新伦敦":
            result["城市"] = line
        elif re.fullmatch(r"18\d{2}", line):
            result["年份"] = int(line)
        elif re.fullmatch(r"\d+人", line):
            result["人数"] = int(line[:-1])
        elif re.fullmatch(r"-?\d+\s*°C", line):
            result["气温"] = line.replace(" ", "")
    return result


def collect(game, timeout=115):
    first = time.monotonic()
    last = first
    seen = []
    while time.monotonic() - first < timeout:
        now = time.monotonic()
        lines = captions(game)
        if lines:
            last = now
            seen.extend(v for v in lines if v not in seen)
            result = decode(seen)
            if {"人数", "气温", "城市"} <= result.keys():
                return {"阶段": "结算", **result}
        elif not seen and now - first > 5:
            return None
        elif seen and now - last > 8:
            break
        time.sleep(0.35)
    if seen:
        return {"阶段": "回顾", **decode(seen), "末段": seen[-3:]}
    return None
