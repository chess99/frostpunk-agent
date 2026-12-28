"""Pure strategy parsing and decision edges. The game is never touched here."""

import json
import math

from .memory import GameError
from .signals import stamp

DEFAULTS = {
    "speed": 2,
    "hours": 6,
    "seconds": 180,
    "coal": 0,
    "food": 0,
    "coal_hours": 0,
    "food_hours": 0,
    "deaths": 1,
    "cross_day": False,
    "reserve": {},
    "maintain": [],
    "build_min": {},
}
LIMITS = {
    "speed": (1, 3),
    "hours": (0.01, 72),
    "seconds": (1, 900),
    "coal": (0, 100000),
    "food": (0, 100000),
    "deaths": (1, 999),
    "coal_hours": (0, 120),
    "food_hours": (0, 120),
}


def check(ok, message="计划参数有误"):
    if not ok:
        raise GameError(message)


def parse(text):
    if text.startswith("{"):
        config = json.loads(text)
        check(
            isinstance(config, dict)
            and config.keys()
            <= DEFAULTS.keys()
            | {"orders", "research", "route", "build", "law", "staff"}
        )
        lines = config.pop("orders", [])
        check(isinstance(lines, list))
        for op in ("research", "build", "law", "staff", "route"):
            group = config.pop(op, [])
            check(isinstance(group, list) and all(isinstance(x, str) for x in group))
            lines.extend(op + " " + item for item in group)
    else:
        config = {}
        lines = [s.strip() for s in text.split(";") if s.strip()]
    opts = {**DEFAULTS, **config}
    check(
        len(lines) <= 64
        and all(isinstance(x, str) and 0 < len(x) <= 160 for x in lines)
    )
    check(type(opts["cross_day"]) is bool)
    for k, (lo, hi) in LIMITS.items():
        v = opts[k]
        check(
            type(v) in (int, float)
            and lo <= v <= hi
            and (k not in ("speed", "deaths") or type(v) is int),
            k + " 范围错误",
        )
    reserve = opts["reserve"]
    check(
        isinstance(reserve, dict)
        and all(
            k in ("工人", "工程师", "儿童", "机器人")
            and type(v) is int
            and 0 <= v <= 2000
            for k, v in reserve.items()
        )
    )
    floors = opts["build_min"]
    check(
        isinstance(floors, dict)
        and all(
            k in ("钢", "木", "芯") and type(v) is int and 0 <= v <= 100000
            for k, v in floors.items()
        )
    )
    maintain = opts["maintain"]
    check(isinstance(maintain, list) and len(maintain) <= 12)
    for entry in maintain:
        check(isinstance(entry, str) and ";" not in entry and len(entry) <= 120)
        _, rows = parse("staff " + entry)
        check(rows[0][1] != "new" and rows[0][-1] != "0")
    jobs = []
    for line in lines:
        parts = line.split()
        check(parts)
        op, *args = parts
        check(
            op
            in (
                "build",
                "upgrade",
                "district",
                "staff",
                "research",
                "law",
                "send",
                "explore",
                "recruit",
                "route",
                "choose",
                "road",
                "shift",
                "heater",
                "hub",
                "overdrive",
                "lots",
                "petition",
                "heat",
                "produce",
                "cook",
                "ability",
                "depot",
                "outpost",
                "abilities",
                "site",
                "move",
                "disband",
                "inspect",
                "options",
            )
            and args,
            "未知或不完整的意图：" + line,
        )
        if op in ("send", "route"):
            check(
                len(args) == 2
                and ("*" in args[0] or args[0].isdigit() and 1 <= int(args[0]) <= 20)
            )
        elif op == "explore":
            check(
                len(args) == 1
                and ("*" in args[0] or args[0].isdigit() and 1 <= int(args[0]) <= 20)
            )
        elif op == "staff":
            check(
                len(args) >= 3
                and args[-2] in ("工人", "工程师", "儿童", "机器人")
                and (
                    args[-1] == "max" or args[-1].isdigit() and 0 <= int(args[-1]) <= 25
                )
            )
        elif op == "lots":
            check(len(args) == 1)
        elif op == "petition":
            check(len(args) == 1 and args[0].startswith("@"))
        elif op == "hub":
            check(
                len(args) == 2
                and args[0].startswith("SteamHub*")
                and args[1] in ("long", "day", "always", "1", "2")
            )
        elif op == "overdrive":
            check(args in (["on"], ["off"]))
        elif op == "heater":
            check(len(args) >= 2 and args[-1] in ("on", "off"))
        elif op == "shift":
            check(len(args) >= 2 and args[-1] in ("long", "normal"))
        elif op == "outpost":
            check(len(args) == 2 and args[0] in ("start", "recall"))
        elif op == "depot":
            check(
                len(args) == 2
                and args[0].startswith(("ResourceDepot*", "ResourceDepotBig*"))
                and args[1] in ("煤炭", "木材", "钢材", "生食材", "食物配给")
            )
        elif op == "ability":
            check(len(args) >= 2)
        elif op == "cook":
            check(
                len(args) == 2
                and args[0].startswith("FoodProcessing*")
                and args[1] in ("标准餐", "汤", "木屑餐")
            )
        elif op == "produce":
            check(
                len(args) == 3
                and args[0].startswith("PrefabFactory*")
                and args[1] in ("机器人", "义肢")
                and 1 <= int(args[2]) <= 30
            )
        elif op == "heat":
            check(len(args) == 1 and args[0] in ("0", "1", "2", "3", "4"))
        elif op == "site":
            check(
                (len(args) == 3 or len(args) == 4 and args[3] == "清障")
                and all(abs(int(v)) <= 400 for v in args[1:3])
            )
        elif op in ("move", "road"):
            check(
                len(args) == (2 if op == "move" else 4)
                and all(abs(int(x)) <= 400 for x in args)
            )
        elif op == "choose":
            check(len(args) == 1 and args[0].startswith("@"))
        elif op == "recruit":
            check(args[0] in ("beacon", "outpost") and len(args) <= 2)
        elif op == "disband":
            check(
                len(args) == 2
                and args[0] in ("beacon", "outpost")
                and 1 <= int(args[1]) <= 12
            )
        elif op == "inspect":
            check(len(args) >= 2 and args[0] in ("law", "research"))
        elif op == "options":
            check(
                len(args) == 1
                and args[0]
                in ("law", "research", "world", "build", "teams", "economy", "needs")
            )
        elif op == "district":
            check(
                (len(args) == 4 or len(args) == 5 and args[-1] == "清障")
                and 1 <= int(args[1]) <= 12
                and all(abs(int(v)) <= 400 for v in args[2:4])
            )
        elif op == "upgrade":
            check(
                len(args) == 2
                and args[0] in ("工棚", "房舍")
                and 1 <= int(args[1]) <= 24
            )
        elif op == "build":
            check(
                len(args) == 1
                or len(args) == 2
                and args[1].isdigit()
                and 1 <= int(args[1]) <= 24
            )
            jobs.extend(
                [
                    ["build", args[0]]
                    for _ in range(int(args[1]) if len(args) == 2 else 1)
                ]
            )
            continue
        if op in ("staff", "shift") and args[0] == "new":
            check(any(job[0] in ("site", "build") for job in jobs), "new 需要前置建造")
        jobs.append(parts)
    check(
        len(jobs) <= 64
        and (
            len(jobs) == 1
            or not any(j[0] in ("inspect", "options", "lots") for j in jobs)
        )
    )
    return opts, jobs


def estimate(history, snap):
    # In-game hours, not wall time. No extrapolation from a single production tick.
    times = [x for x in history if 0.5 <= snap.hour - x[0] <= 4]
    if not times:
        return {}
    result = {}
    for k in ("煤", "餐"):
        rates = [(v[k] - snap.resources[k]) / (snap.hour - h) for h, v in times]
        loss = sum(rates) / len(rates)
        if loss > 0 and min(rates) > 0:
            result[k] = round(snap.resources[k] / loss, 1)
    return result


class Decisions:
    def __init__(self, opts, memory):
        self.opts = opts
        self.mem = memory
        self.history = memory.setdefault("history", [])
        self.bands = memory.setdefault("bands", {})
        self.eta = {}

    def observe(self, s):
        m = self.mem
        self.eta = estimate(self.history, s)
        if not self.history or s.hour - self.history[-1][0] >= 0.2:
            self.history.append([s.hour, s.resources])
            del self.history[:-22]
        out = []
        if s.stress is not None and s.stress >= 85 and s.stress >= m.get("stress", 0):
            out.append(f"能量塔压力{s.stress:g}%")
        if s.stress is not None:
            m["stress"] = s.stress
        for k, key in (("煤", "coal"), ("餐", "food")):
            n = s.resources[k]
            level = self.opts[key]
            hours = self.opts[key + "_hours"]
            prior = self.bands.get(k, 0)
            margin = max(1, level * 0.15) if prior else 0
            low = n <= level + margin
            forecast = hours > 0 and self.eta.get(k, math.inf) <= hours * (
                1.2 if prior else 1
            )
            band = 3 if n == 0 else 2 if low else 1 if forecast else 0
            # Kitchens may deliver a handful of meals which are consumed in
            # the same hour. A brief refill must not re-arm the same alarm.
            if (
                prior == 3
                and band < 3
                and n <= max(level + margin, (s.pop or 80) * 0.1 if k == "餐" else 10)
            ):
                band = 3
            if band > prior:
                out.append(
                    k + ("耗尽" if band == 3 else "库存低" if band == 2 else "预计短缺")
                )
            self.bands[k] = band
        if s.pop is not None:
            base = m.setdefault("pop", s.pop)
            if s.pop > base:
                m["pop"] = s.pop
            if base - s.pop >= self.opts["deaths"]:
                out.append(f"人口净减{base - s.pop}")
                m["pop"] = s.pop
        if s.project == "空闲" and m.get("project") != s.project:
            out.append("研究空闲")
        if s.cooldown == 0 and not m.get("ready"):
            out.append("法典可用")
        # HUD interpolates in 1°C increments, even across pauses.
        if s.temp:
            try:
                degrees = int(s.temp.removesuffix("°C"))
            except ValueError:
                degrees = None
            if degrees is not None and degrees % 10 == 0:
                if degrees < m.get("temperature", degrees):
                    out.append("气温下降")
                m["temperature"] = degrees
        for name, end in s.routes.items():
            previous = m.get("routes", {})
            if end is None and (name not in previous or previous[name] is not None):
                out.append("队伍待命 " + name)
        for alert in s.alerts:
            if s.pop is not None and alert.startswith("我们已有") and "死亡" in alert:
                continue
            if alert not in m.get("alerts", []) and not alert.startswith(
                ("已研究", "已建成")
            ):
                out.append(alert)
        m.update(
            project=s.project,
            ready=s.cooldown == 0,
            routes=s.routes,
            alerts=list(s.alerts),
            temp=s.temp,
            hour=s.hour,
        )
        return out

    def speed(self, s):
        # Slow down near a deadline, a dangerous edge or a team's arrival.
        times = [v - s.hour for v in s.routes.values() if v]
        if s.cooldown:
            times.append(s.cooldown)
        if min(times, default=99) < 0.5:
            return 1
        return (
            min(self.opts["speed"], 2)
            if any(self.bands.values())
            else self.opts["speed"]
        )

    def packet(self, s, issues, full=False):
        packet = {"时": stamp(s.hour), "决策": issues}
        if full or any(
            x.startswith(("煤", "餐", "研究", "法典", "人口", "气温")) for x in issues
        ):
            packet["库存"] = s.resources
            if s.temp:
                packet["气温"] = s.temp
            if self.eta:
                packet["按近期净耗估计余时"] = self.eta
        if full or any(x.startswith(("人口", "餐", "煤", "岗位")) for x in issues):
            packet["人口"] = s.pop
            packet["空闲工技童机"] = s.free
        if full:
            packet["研究"] = s.research
            packet["能量塔压力%"] = s.stress
            packet["法典剩余时"] = (
                round(s.cooldown, 1) if s.cooldown is not None else None
            )
            packet["队伍剩余时"] = {
                n: round(t - s.hour, 1) if t else "待命" for n, t in s.routes.items()
            }
        return packet
