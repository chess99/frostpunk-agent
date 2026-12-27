"""Frostpunk's live UI tree. No image capture or OCR."""

import struct
from dataclasses import dataclass


@dataclass(slots=True)
class Node:
    ptr: int
    kind: str
    name: str
    text: str
    flags: int
    x: float
    y: float
    w: float
    h: float
    parent: object

    def center(self):
        x, y = self.w / 2, self.h / 2
        for a in self.lineage():
            x = a.x + (x + a.dx) * a.sx
            y = a.y + (y + a.dy) * a.sy
        return round(x), round(y)

    dx: float = 0
    dy: float = 0
    sx: float = 1
    sy: float = 1

    def lineage(self):
        cur = self
        while cur:
            yield cur
            cur = cur.parent

    def path(self):
        return "/".join(reversed([n.name for n in self.lineage() if n.name]))


def wide(game, addr):
    # A short string may end just before an unmapped page. Do not request
    # the following page unless we still need it.
    if not addr:
        return ""
    take = min(1024, 4096 - (addr & 4095))
    data = game.read(addr, take)
    if (
        take < 1024
        and len(data) == take
        and "\0" not in data.decode("utf-16-le", "replace")
    ):
        data += game.read(addr + take, 1024 - take)
    return data.decode("utf-16-le", "replace").split("\0")[0]


def tree(game):
    # Follow the gameplay controller's time panel handle. The "last text"
    # global may point at an already detached notification between frames.
    controller = game.num(game.global_ptr(0x2B8D3B8) + 0x18)
    panel = game.num(controller + 0x2B0)
    root = game.num(game.num(panel + 0xA8))
    for _ in range(48):
        if game.classname(root) == "UIScreen":
            break
        root = game.num(root + 0x230)
    else:
        return
    yield from walk(game, game.num(root + 0x220))


def walk(game, root, subtree=False):
    seen = set()
    stack = [(root, None)]
    while stack and len(seen) < 30000:
        addr, parent = stack.pop()
        if not addr or addr in seen:
            continue
        seen.add(addr)
        data = game.read(addr, 0x280)
        if not data:
            continue

        def field(pos, fmt="Q", data=data):
            return struct.unpack_from("<" + fmt, data, pos)[0]

        if parent or not subtree:
            stack.append((field(0x240), parent))
        flags = field(0x270, "I")
        if not flags & 1:
            continue
        kind = game.classname(addr)
        name = game.string(field(0x1D8))
        text = (
            wide(game, game.num(addr + 0x3E0))
            if kind in ("UIText", "UITextBox")
            else ""
        )
        node = Node(
            addr,
            kind,
            name,
            text,
            flags,
            field(0x80, "f"),
            field(0x84, "f"),
            field(0x210, "f"),
            field(0x214, "f"),
            parent,
            field(208, "f"),
            field(212, "f"),
            field(240, "f"),
            field(244, "f"),
        )
        yield node
        stack.append((field(0x220), node))
