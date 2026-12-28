"""Timed schedules with explicit game-time limits; no model polling."""

import time

from .control import key
from .memory import GameError
from .policy import parse
from .signals import Signals, stamp
from .turn import event


def reached(s, until, start):
    if until == "research":
        return s.project == "空闲"
    if until == "built":
        return not s.works
    if until == "law":
        return s.cooldown == 0
    if until == "arrival":
        return any(
            end is not None and s.routes.get(name) is None
            for name, end in start.routes.items()
        )
    return False


def report(bridge):
    q = bridge.frame()
    if q.mode in ("event", "dialog"):
        return event(q, bridge)
    sensor = Signals(bridge.city)
    sensor.bind_text(q)
    s = sensor.sample()
    hud = q.brief()
    if q.world:
        return {
            "界面": q.mode,
            "队伍": s.routes,
            "目标": q.values("EXT_WORLD_MAP_SELECTION_PANEL"),
            "地点": [
                label for _, n, label in q.choices() if "/SITE_SELECTOR/" in n.path()
            ],
        }
    streets = sum(n.startswith("StreetWorkPoint") for n in s.works)
    works = [n for n in s.works if not n.startswith("StreetWorkPoint")]
    if streets:
        works.append(f"街道×{streets}")
    return {
        "时": stamp(s.hour),
        "界面": q.mode,
        "暂停": s.paused,
        "温度": s.temp,
        "能量塔压力%": s.stress,
        "预报": bridge.city.forecast(),
        "断路": bridge.city.isolated(),
        "人口": s.pop,
        "空闲": s.free,
        "库存": s.resources,
        "前哨运输": bridge.city.incoming(),
        "研究": s.research,
        "在建": works,
        "请求": q.petitions(),
        "法典": round(s.cooldown, 1) if s.cooldown is not None else "?",
        "队伍": {k: round(v - s.hour, 1) if v else "待命" for k, v in s.routes.items()},
        "通知": [v for v in s.alerts if len(v) > 6 and not v.startswith("已研究")],
        "不满/希望": [hud.get("不满%"), hud.get("希望%")],
    }


def advance(bridge, hours, until="", speed=3, *, original_routes=None):
    """Advance at most hours. Handle informational close buttons, never a dilemma."""
    city = bridge.city
    sensor = Signals(city)
    start = sensor.sample()
    if original_routes is not None:
        from dataclasses import replace

        start = replace(start, routes=original_routes)
    target = start.hour + hours
    limit = time.monotonic() + min(900, 30 + hours * 26)

    def done(s):
        return s.hour >= target or time.monotonic() >= limit or reached(s, until, start)

    def fulfilled(s):
        return reached(s, until, start) if until else s.hour >= target

    for _ in range(20):
        if sensor.guard():
            time.sleep(0.45)
            q = bridge.frame()
            if not sensor.guard():
                bridge.stop(sensor)
                continue
            choices = q.choices()
            if (
                q.mode == "dialog"
                and len(choices) == 1
                and choices[0][1].name == "CLOSE_BUTTON"
                and "/EXT_MESSAGE_PANEL/" in choices[0][1].path()
            ):
                bridge.execute("choose " + choices[0][0])
                continue
            return False
        snap = sensor.sample()
        if done(snap):
            return fulfilled(snap)
        if not city.paused():
            raise GameError("请先暂停")
        from .actions import Navigator

        Navigator(bridge, sensor).city()
        bridge.start(speed, sensor)
        last_change = time.monotonic()

        def sample(s):
            nonlocal last_change
            if (
                s.stress is not None
                and s.stress >= 85
                and s.stress >= (start.stress or 0)
            ):
                return "过载风险"
            if done(s):
                return "到点"
            if speed == 3 and time.monotonic() - last_change > 1.5 and not s.paused:
                rate = city.g.value(city.g.global_ptr(0x2B8D390) + 208, "f")
                if 0 < rate < 4 and not sensor.guard() and not city.paused():
                    key(city.g, ord("3"), settle=0.05)
                    last_change = time.monotonic()
            return None

        try:
            _, reason = sensor.wait(
                max(0.1, limit - time.monotonic()), sample, True, True
            )
        finally:
            bridge.stop(sensor)
        if reason in ("手动暂停", "过载风险"):
            return False
        if reason == "到点" and not sensor.guard():
            return fulfilled(sensor.sample())
    return False


def validate_steps(text):
    steps = [part.strip() for part in text.split(";") if part.strip()]
    if len(steps) > 40:
        raise GameError("最多 40 步")
    for step in steps:
        op, *args = step.split()
        if op == "wait":
            if (
                len(args) not in (1, 2)
                or not 0 < float(args[0]) <= 24
                or len(args) == 2
                and args[1] not in ("research", "law", "arrival", "built")
            ):
                raise GameError("wait 参数无效")
        elif step != "back":
            if op.startswith("{"):
                raise GameError("策略 JSON 用 turn 提交")
            parse(step)
    return steps


def schedule(bridge, text, plan=None):
    """Only an explicit go can consume a checkpoint. Never replay ambiguous actions."""
    waiting = None
    if plan:
        plan.file = plan.file.with_name("play.json")
    if text == "go":
        saved = plan.load(plan.m.sample(), strict=True)
        if not saved.get("steps"):
            raise GameError("没有可恢复的顺序计划")
        steps = validate_steps(";".join(saved["steps"]))
        waiting = saved.get("waiting")
    else:
        steps = validate_steps(text)
        if plan and steps:
            routes = list(plan.m.sample().routes)
            for i, step in enumerate(steps):
                fields = step.split()
                if fields[0] in ("send", "explore", "route") and fields[1].isdigit():
                    if int(fields[1]) > len(routes):
                        raise GameError("请用已存在的队伍或分步组队")
                    fields[1] = routes[int(fields[1]) - 1]
                    steps[i] = " ".join(fields)
    if not steps:
        return report(bridge)
    if plan:
        plan.state = {"steps": []}
        plan.save(executing=True)

    def stop(packet, remaining, wait=None):
        if plan:
            plan.state = {"steps": remaining, "waiting": wait}
            plan.save()
            if remaining:
                packet["接续"] = "play go"
        return packet

    for index, step in enumerate(steps):
        op, *args = step.split()
        if plan:
            q = bridge.frame()
            if q.mode in ("event", "dialog") and op != "choose":
                return stop(report(bridge), steps[index:], waiting)
            if op == "wait" and q.mode != "city":
                plan.nav.city()
        if op == "wait":
            duration = float(args[0])
            condition = args[1] if len(args) > 1 else ""
            if plan:
                now = plan.m.sample()
                if waiting is None:
                    waiting = {"end": now.hour + duration, "routes": now.routes}
                duration = max(0, min(duration, waiting["end"] - now.hour))
            if not advance(
                bridge,
                duration,
                condition,
                original_routes=waiting["routes"] if waiting else None,
            ):
                packet = report(bridge)
                packet["中断于"] = step
                if index + 1 < len(steps):
                    packet["未执行"] = steps[index + 1 :]
                if (
                    plan
                    and plan.m.sample().hour >= waiting["end"]
                    and condition
                    and "事件" not in packet
                ):
                    # At the deadline the condition may have fired together with a modal.
                    packet["条件超时"] = condition
                    return stop(packet, [])
                return stop(packet, steps[index:], waiting)
            waiting = None
        elif step == "back":
            bridge.execute("back")
        else:
            result = bridge.execute("act " + step)
            if result:
                if "事件" in result and op not in ("choose", "explore", "petition"):
                    result["需核实"] = step
                    result["未执行"] = steps[index + 1 :]
                    return stop(result, [])
                return stop(result, steps[index + 1 :])
            if bridge.frame().mode in ("event", "dialog"):
                return stop(report(bridge), steps[index + 1 :])
    return stop(report(bridge), [])
