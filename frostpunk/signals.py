"""Fast read-only sampling for Steam 20303936. No full HUD walk on a tick."""

import time
from dataclasses import dataclass
from struct import unpack, unpack_from

from .memory import GameError
from .panel import clean
from .ui import wide


def stamp(h):
    minutes = int(h * 60)
    return f"D{minutes // 1440 + 1} {minutes // 60 % 24:02}:{minutes % 60:02}"


@dataclass(frozen=True)
class Snapshot:
    hour: float
    paused: bool
    modal: bool
    resources: dict
    research: str
    cooldown: float
    routes: dict
    alerts: tuple
    works: tuple
    temp: str
    pop: int
    free: tuple
    stress: float | None = None

    @property
    def project(self):
        return self.research.rsplit(" ", 1)[0]


class Signals:
    def __init__(self, city):
        self.city = city
        g = self.g = city.g
        self.scale = g.value(g.base + 0x2B95B80, "I") * 2**31
        if not self.scale:
            raise GameError("时钟无效")
        self.controller = self.current_controller()
        self.clock = city.time
        self.law = city.system(34)
        self.roots = {}
        self.labels = {}
        self.text_targets = {}
        self.deadline = 0
        self.bind()

    def current_controller(self):
        return self.g.value(self.g.global_ptr(0x2B8D3B8) + 24)

    def check(self):
        if (
            self.city.system(4) != self.clock
            or self.controller != self.current_controller()
        ):
            raise GameError("场景已切换，计划失效")

    def bind(self):
        self.check()
        g = self.g
        slots = g.require(self.controller + 0xF0, 0x210)
        offsets = (
            *range(0xF0, 0x138, 8),
            *range(0x1A0, 0x1D8, 8),
            0x1E8,
            0x1F0,
            # Research completion is an animated banner, not a time-blocking dialog.
            0x2B0,
            0x2F8,
        )
        roots = {}
        for i in offsets:
            obj = unpack_from("<Q", slots, i - 0xF0)[0]
            if obj:
                handle = g.value(obj + 168)
                if handle:
                    roots[i] = g.value(handle)
        if not all(roots.get(i) for i in (0x1E8, 0x1F0, 0x2B0)):
            raise GameError("面板尚未就绪")
        frame = roots[0x2B0]
        for _ in range(32):
            if (
                g.name(frame + 472) == "FRAME"
                and g.classname(g.num(frame + 560)) == "UIScreen"
            ):
                break
            frame = g.value(frame + 560)
        else:
            raise GameError("界面根节点已变更")
        self.frame = frame
        self.roots = roots
        self.messages = [
            a for off, a in roots.items() if off not in (0x1E8, 0x1F0, 0x2B0) and a
        ]
        self.notice_cache = None
        self.deadline = time.monotonic() + 2

    def bind_text(self, panel):
        self.text_targets = {
            n.path(): n.ptr
            for n in panel.texts
            if n.name == "OUTSIDE_VALUE"
            or n.name == "PROGRESS_TEXT"
            and "TECHNOLOGY_BUTTON" in n.path()
            or n.name == "TEXT"
            and any(
                s in n.path()
                for s in (
                    "/BUTTON_TOTAL/",
                    "/BUTTON_WORKERS/",
                    "/BUTTON_SPECIALISTS/",
                    "/BUTTON_EMPLOYABLE_CHILDREN/",
                    "/BUTTON_AUTOMATONS/",
                )
            )
        }

    def text(self, addr):
        pointer = self.g.value(addr + 0x3E0)
        if not pointer:
            return ""
        data = self.g.read(pointer, min(128, 4096 - (pointer & 4095)))
        if data:
            text, separator, _ = data.decode("utf-16-le", "replace").partition("\0")
            if separator:
                return clean(text)
        return clean(wide(self.g, pointer))

    def population(self):
        values = {k: self.text(a) for k, a in self.text_targets.items()}

        def find(token):
            return next((v for k, v in values.items() if token in k), "")

        def amount(token):
            digits = "".join(
                ch for ch in find("/BUTTON_" + token + "/") if ch.isdecimal()
            )
            return int(digits) if digits else None

        return (
            find("OUTSIDE_VALUE"),
            amount("TOTAL"),
            find("PROGRESS_TEXT"),
            tuple(
                amount(job)
                for job in (
                    "WORKERS",
                    "SPECIALISTS",
                    "EMPLOYABLE_CHILDREN",
                    "AUTOMATONS",
                )
            ),
        )

    def guard(self):
        self.check()
        if time.monotonic() >= self.deadline:
            self.bind()
        if any(self.g.value(a + 624, "B") & 1 for a in self.messages):
            return True
        a = self.g.value(self.frame + 544)
        for _ in range(96):
            if not a:
                return False
            data = self.g.require(a + 576, 49)
            if data[-1] & 1:
                name = self.g.value(a + 472)
                if name not in self.labels:
                    self.labels[name] = self.g.string(name)
                if self.labels[name] == "MODAL_GUARD":
                    return True
            a = unpack_from("<Q", data)[0]
        raise GameError("面板列表异常")

    def notifications(self):
        # The layout owns a linked list of banners. Rebuild when a list,
        # parent chain or visibility changes, or on the periodic root refresh.
        if self.notice_cache:
            links, texts = self.notice_cache
            for addr, prior in links.items():
                if self.g.read(addr + 544, 81) != prior:
                    break
            else:
                return tuple(dict.fromkeys(v for a in texts if (v := self.text(a))))
        roots = (self.roots[0x1E8], self.roots[0x1F0])
        stack = [(a, ()) for a in roots]
        links = {}
        texts = []
        seen = set()
        while stack:
            a, parents = stack.pop()
            if a in seen:
                continue
            if len(seen) >= 1024:
                raise GameError("通知树异常")
            seen.add(a)
            data = self.g.require(a + 544, 81)
            child, other = unpack_from("<Q24xQ", data)
            if other and a not in roots:
                stack.append((other, parents))
            path = parents + ((a, data),)
            if a in roots or self.g.name(a + 472) in (
                "NOTIFICATION",
                "NOTIFICATIONS",
                "NOTIFICATION_PANEL",
            ):
                links.update(path)
            if not data[-1] & 1:
                continue
            if child:
                stack.append((child, path))
            if self.g.classname(a) in ("UITextBox", "UIText"):
                links.update(path)
                texts.append(a)
        self.notice_cache = links, texts
        return tuple(dict.fromkeys(v for a in texts if (v := self.text(a))))

    def moves(self, h):
        moving = {o: a for o, a in self.city.components(72)}
        result = {}
        for name, obj, _ in self.city.entities(104):
            if not name:
                raise GameError("队伍标识不可用")
            component = moving.get(obj)
            if component:
                end = self.g.value(component + 88) / self.scale
                result[name] = round(end, 4) if h < end < h + 2400 else None
            else:
                result[name] = None
        return result

    def sample(self, modal=None):
        if modal is None:
            modal = self.guard()
        now, paused = unpack("<Q40xB", self.g.require(self.clock + 176, 49))
        if paused > 1:
            raise GameError("时间状态不可用")
        h = now / self.scale
        # A new game uses INT64_MIN for "no law signed".
        start, duration = unpack("<qQ", self.g.require(self.law + 240, 16))
        cooldown = (
            max(0, (start + duration) / self.scale - h)
            if duration < self.scale * 2400
            else None
        )
        temp, pop, progress, free = self.population()
        tech = self.city.research()
        if progress.endswith("%") and tech != "空闲":
            tech = tech.rsplit(" ", 1)[0] + " " + progress
        return Snapshot(
            h,
            bool(paused),
            modal,
            self.city.resources(),
            tech,
            cooldown,
            self.moves(h),
            self.notifications(),
            tuple(name for name, _, _ in self.city.entities(141)),
            temp,
            pop,
            free,
            self.city.stress(),
        )

    def wait(self, seconds, callback, running=False, fast=False):
        from .control import foreground

        deadline = time.monotonic() + seconds
        next_slow = 0
        while True:
            if running:
                foreground(self.g)
            modal = self.guard()
            now = time.monotonic()
            if (
                modal
                or now >= next_slow
                or now >= deadline
                or running
                and self.city.paused()
            ):
                snap = self.sample(modal)
                if modal:
                    return snap, "事件"
                if running and snap.paused:
                    return snap, "手动暂停"
                reason = callback(snap)
                if reason or now >= deadline:
                    return snap, reason or "计时结束"
                next_slow = now + (0.16 if fast else 0.45)
            time.sleep(
                min(0.06 if fast else 0.095, max(0, deadline - time.monotonic()))
            )
