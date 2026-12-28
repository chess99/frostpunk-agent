"""Hourly, auditable stock estimates, without changing the city."""

import json
import math
import re

from .policy import check
from .signals import stamp

GOODS = ("煤", "餐")


def rates(panel, outpost):
    values = {}
    for k, tab in zip(GOODS, ("煤", "食物"), strict=True):
        rows = panel.get(tab, [])
        check(len(rows) >= 2, tab + "面板信息不足")
        for label, row, sign in zip(("产", "耗"), rows[:2], ("+", "-"), strict=True):
            hit = re.search(re.escape(sign) + r"([\d,]+)/天", row)
            check(hit is not None, tab + "日收支格式未知：" + row)
            values[k + label] = int(hit[1].replace(",", ""))
    check(0 <= outpost <= values["煤产"], "前哨产量异常")
    values["煤产"] -= outpost
    parts = [
        int(hit[1]) for s in panel["煤"][2:] if (hit := re.fullmatch(r"-(\d+)/天", s))
    ]
    if len(parts) == 3 and abs(sum(parts) - values["煤耗"]) <= 2:
        values["塔和枢纽"] = sum(parts[:2])
    return values


def parse_spec(text):
    arg, *tail = text.split(maxsplit=1) or ["24"]
    hours = int(arg)
    check(1 <= hours <= 72, "预测范围 1–72 小时")
    plans = json.loads(tail[0]) if tail else {"基线": {}}
    check(isinstance(plans, dict) and 1 <= len(plans) <= 6, "需要 1–6 个命名方案")
    keys = {
        "煤产",
        "煤耗",
        "餐产",
        "餐耗",
        "连续煤产",
        "班次",
        "调整",
        "每时压力",
        "基准档",
        "塔档",
    }
    for name, plan in plans.items():
        check(0 < len(name) <= 32 and isinstance(plan, dict), "方案名或内容无效")
        changes = plan.get("调整", [])
        check(isinstance(changes, list) and len(changes) <= 24)
        prev = 0
        for i, entry in enumerate([plan, *changes]):
            check(
                isinstance(entry, dict)
                and entry.keys()
                <= (keys if not i else (keys - {"调整", "基准档"}) | {"时"}),
                "未知预测参数",
            )
            if i:
                at = entry.get("时")
                check(
                    type(at) is int and prev < at < hours, "调整按距现在的整点小时递增"
                )
                prev = at
            for k, v in entry.items():
                if k == "班次":
                    check(
                        isinstance(v, list)
                        and len(v) == 2
                        and all(type(h) is int for h in v)
                        and 0 <= v[0] < v[1] <= 24,
                        "班次需要起止小时",
                    )
                elif k in ("基准档", "塔档"):
                    check(
                        type(v) is int and 1 <= v <= 4 and "基准档" in plan,
                        "基准档与塔档均为1–4档",
                    )
                elif k == "每时压力":
                    check(
                        type(v) in (int, float) and -100 <= v <= 100,
                        "每时压力需要百分点评估值",
                    )
                elif k not in ("调整", "时"):
                    check(
                        type(v) in (int, float) and 0 <= v <= 100000, "日收支应为非负数"
                    )
        if "基准档" in plan:
            check(
                not any("煤耗" in e for e in [plan, *changes]),
                "不要同时指定塔档和总煤耗",
            )
    return hours, plans


def simulate(start, stock, capacity, base, shipments, hours, scenario, stress=None):
    """Integrate stock at every shift, hour, arrival and policy change boundary."""
    cfg = {"班次": [8, 18], "连续煤产": 0, **base, **scenario}
    changes = {e["时"]: e for e in cfg.pop("调整", [])}
    if "基准档" in cfg:
        check(base.get("塔和枢纽", 0) > 0, "缺少可验证的分项煤耗，请直接指定日煤耗")
    inbound = sorted(
        (r["剩余时"], i, r["运输"])
        for i, r in enumerate(shipments)
        if "剩余时" in r and 0 <= r["剩余时"] <= hours
    )
    points = {0, hours, *(t for t, _, _ in inbound), *range(1, hours)}
    points.update(
        i - start for i in range(math.floor(start) + 1, math.ceil(start + hours))
    )
    # A blocked shipment can unload as soon as enough storage becomes available.
    balance = {k: stock[k] for k in GOODS}
    minimum = balance.copy()
    deficit = dict.fromkeys(GOODS, 0.0)
    empty = {}
    pending = []
    log = []
    timeline = {}
    previous = 0.0
    pressure = {}
    if "每时压力" in cfg:
        check(stress is not None, "当前压力未知，不能估算")
        pressure["峰值%"] = stress
        if stress >= 85:
            pressure["触线"] = stamp(start)
    else:
        check(not any("每时压力" in e for e in changes.values()), "先指定初始每时压力")

    def unload(t):
        for item in pending[:]:
            amount = item[1]
            if balance["煤"] + amount <= capacity["煤"] + 1e-6:
                balance["煤"] += amount
                pending.remove(item)
                log.append([stamp(start + t), "入库", amount])

    for t in sorted(points):
        on, off = cfg["班次"]
        working = on <= (start + (previous + t) / 2) % 24 < off
        if "塔档" in cfg:
            cfg["煤耗"] = base["煤耗"] + base["塔和枢纽"] * (
                cfg["塔档"] / cfg["基准档"] - 1
            )
        check(cfg["连续煤产"] <= cfg["煤产"], "连续煤产已包含在本地煤产内")
        if pressure:
            rate = cfg["每时压力"]
            current = max(0, stress + rate * (t - previous))
            if stress < 85 <= current:
                pressure.setdefault(
                    "触线", stamp(start + previous + (85 - stress) / rate)
                )
            pressure["峰值%"] = max(pressure["峰值%"], round(current, 1))
            stress = current
        for k in GOODS:
            continuous = cfg["连续煤产"] if k == "煤" else 0
            flow = (continuous - cfg[k + "耗"]) / 24
            if working:
                flow += (cfg[k + "产"] - continuous) / (off - on)
            raw = balance[k] + flow * (t - previous)
            if flow < 0 and raw < -1e-7:
                empty.setdefault(k, stamp(start + previous + balance[k] / -flow))
            deficit[k] += max(0, -raw)
            balance[k] = max(0, min(raw, capacity[k]))
            minimum[k] = min(minimum[k], balance[k])
        cfg.update(changes.get(t, {}))
        for at, i, cargo in inbound:
            if at == t and cargo.get("煤", 0) > 0:
                pending.append((i, cargo["煤"]))
                if balance["煤"] + cargo["煤"] > capacity["煤"]:
                    log.append([stamp(start + t), "仓容不足", cargo["煤"]])
        unload(t)
        previous = t
        if t and (t % 6 == 0 or t == hours):
            timeline[stamp(start + t)] = {k: round(v) for k, v in balance.items()}
    return {
        **({"压力估算": pressure} if pressure else {}),
        "库存": timeline,
        "最低": {k: round(v) for k, v in minimum.items()},
        "首次短缺": empty,
        "累计缺口": {k: round(v) for k, v in deficit.items()},
        "运输": log,
        "待卸煤": sum(x for _, x in pending),
    }


def forecast(bridge, text):
    from .actions import Navigator
    from .signals import Signals

    hours, plans = parse_spec(text)
    sensor = Signals(bridge.city)
    nav = Navigator(bridge, sensor)
    nav.city()
    start = sensor.sample()
    panel, outpost = nav.economy(detail=True)
    nav.guard()
    base = rates(panel, outpost)
    incoming = bridge.city.incoming()
    return {
        "起点": stamp(start.hour),
        "库存": {k: start.resources[k] for k in GOODS},
        "本地日收支": base,
        "已剔除前哨日产煤": outpost,
        "在途及待核实": incoming,
        "天气": bridge.city.forecast(),
        "当前压力%": start.stress,
        "假设": "默认8–18时生产、全天均耗。塔与枢纽按档位等比估算。只计已在途煤，整批卸货，积压逐小时复查。天气、停机、压力及后续运输依方案参数。",
        "方案": {
            name: simulate(
                start.hour,
                start.resources,
                bridge.city.capacity,
                base,
                incoming,
                hours,
                plan,
                start.stress,
            )
            for name, plan in plans.items()
        },
    }
