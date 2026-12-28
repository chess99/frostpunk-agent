"""One CLI invocation owns a bounded strategy until a decision is required."""

import json
import time
from contextlib import contextmanager
from pathlib import Path

from actions import ALIASES, LAW_GRID, Navigator, resolve, wait_for
from memory import GameError
from placement import pan
from policy import Decisions, check, parse
from signals import Signals

DATA = Path(__file__).resolve().parent / ".local"


@contextmanager
def exclusive(pid):
    import msvcrt

    DATA.mkdir(exist_ok=True)
    with (DATA / f"game-{pid}.lock").open("a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise GameError("游戏正在执行另一个指令") from exc
        yield


def event(q, bridge=None):
    effects = {}
    if bridge and q.mode == "event":
        from control import click

        for token, node, label in q.choices():
            if node.name != "CHOICE":
                continue
            try:
                click(bridge.game, node.center(), True, settle=0.19)
                current = bridge.frame()
                if current.context != q.context:
                    raise GameError("事件变化")
                effect = " ".join(
                    v
                    for v in (
                        current.first("CHOICE_DESCRIPTION"),
                        current.first("EFFECT_TEXT"),
                    )
                    if v
                )
                if effect:
                    effects[token] = " · " + effect
            except GameError:
                break
    unavailable = [
        label + effects.get(token, "")
        for token, node, label in q.choices()
        if node.name == "CHOICE" and not node.flags & 8
    ]
    return {
        **({"不可用": unavailable} if unavailable else {}),
        "事件": [
            n.text
            for n in q.texts
            if q.relevant(n)
            and n.name not in ("CHOICE_DESCRIPTION", "EFFECT_TEXT")
            and not any(a.kind == "UIButton" for a in n.lineage())
        ],
        "选项": {
            token: (
                label
                or (
                    "确认"
                    if n.name in ("BUTTON_CLOSE", "CLOSE_BUTTON")
                    else "选项" + str(i + 1)
                )
            )
            + effects.get(token, "")
            for i, (token, n, label) in enumerate(q.choices())
            if n.name != "CHOICE" or n.flags & 8
        },
    }


def confirmation(q):
    choices = q.choices()
    if q.mode == "dialog" and len(choices) == 1:
        _, node, _ = choices[0]
        if (
            node.name == "CLOSE_BUTTON"
            and "/EXT_MESSAGE_PANEL/" in node.path()
            and any(
                t.startswith(("建成", "已建成", "已研究")) for t in q.describe()["信息"]
            )
        ):
            return node
    return None


class Turn:
    def __init__(self, b):
        self.b = b
        self.c = b.city
        self.m = Signals(self.c)
        self.nav = Navigator(b, self.m)
        self.key = f"{b.game.pid}:{self.m.clock}:{self.m.controller}"
        self.file = DATA / "turn.json"
        self.auto = 0

    def load(self, s, strict=False):
        try:
            old = json.loads(self.file.read_text(encoding="utf8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as err:
            raise GameError("无法读取计划") from err
        if (
            old.get("scene") != self.key
            or s.hour + 0.001 < old["saved"]
            or s.hour - old["saved"] > 0.1
        ):
            if strict:
                raise GameError("存档或时间已变，请重新提交计划")
            return {}
        if old.get("executing"):
            if strict:
                raise GameError("上一指令中断，需重新提交计划，禁止自动重试")
            return {}
        return old

    def save(self, executing=False):
        self.state.update(
            saved=self.m.sample().hour, executing=executing, scene=self.key
        )
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf8")
        tmp.replace(self.file)

    def options(self, kind):
        nav = self.nav
        if kind == "economy":
            return nav.economy()
        if kind == "needs":
            return nav.needs()
        if kind == "teams":
            result = {}
            for host in ("beacon", "outpost"):
                q = nav.open(host)
                result[host] = q.describe()["信息"]
                nav.close()
            return result
        mode = {"research": "tech"}.get(kind, kind)
        q = nav.open(mode)
        if mode == "law":
            result = list(LAW_GRID)
        elif mode == "tech":
            result = []
            for idx in range(1, 5):
                q = nav.b.frame()
                tabs = sorted(
                    [n for n in q.buttons if n.name == "TAB_BUTTON"],
                    key=lambda n: n.center(),
                )
                if len(tabs) < idx:
                    continue
                if not tabs[idx - 1].flags & 64:
                    nav.hit(tabs[idx - 1])
                    q = nav.wait(lambda p: "TECH_ENTRY" in p.names, 0.45)
                result.extend(q.values("EXT_TECHNOLOGY_PANEL", "TECH_NAME"))
            result = list(dict.fromkeys(result))
        elif mode == "world":
            result = [
                label
                for _, n, label in q.choices()
                if "_SELECTOR/" in n.path() and label
            ]
        else:
            result = q.values("BUILDING_BUTTON", "TEXT")
            tabs = [n.name for n in q.buttons if "BUILDING_TABS_PANEL" in n.path()]
            for tab in tabs:
                n = q.named(tab, "BUILDING_TABS_PANEL")
                if not n.flags & 64:
                    nav.hit(n)
                    q = nav.wait(lambda f: "BUILDING_BUTTON" in f.names, 0.35)
                    result.extend(q.values("BUILDING_BUTTON", "TEXT"))
            result = list(dict.fromkeys(result))
        nav.close()
        return {"目录": result}

    def upkeep(self, s):
        """Revisit named workplaces in priority order only after losses or 6 game hours."""
        if not self.opts.get("maintain"):
            return False
        last = self.state.get("upkeep")
        return (
            last is None
            or s.hour - last[0] >= 6
            or s.pop is not None
            and last[1] is not None
            and s.pop < last[1]
        )

    def ready(self, job, s):
        op, *args = job
        if op == "research":
            return s.project == "空闲"
        if op == "law":
            return s.cooldown == 0
        if op in ("build", "site"):
            return all(
                s.resources[k] >= v for k, v in self.opts.get("build_min", {}).items()
            )
        if op in ("staff", "maintain", "shift"):
            return (
                args[0] != "new"
                and " ".join(args[:-1] if op == "shift" else args[:-2]) not in s.works
            )
        if op == "route":
            check(args[0] in s.routes, "队伍不存在")
            return s.routes[args[0]] is None
        return True

    def interrupts(self, decisions, s):
        covered = set()
        for op, *args in self.jobs:
            if op == "research":
                covered.add("研究空闲")
            if op == "law":
                covered.add("法典可用")
            if op in ("route", "send"):
                covered.add("队伍待命 " + args[0])
        return [v for v in decisions.observe(s) if v not in covered]

    def perform(self, job, s):
        nav = self.nav
        op, *args = job
        if op in ("district", "site", "build", "lots"):
            args[0] = resolve("建筑", args[0])
        name = " ".join(args)
        target = ALIASES.get(name, name)
        if op == "lots":
            return nav.lots(target)
        if op == "petition":
            q = nav.city()
            check(target in q.petitions(), "请求已变化")
            marker = q.find(target)
            x, y = marker.center()
            if x <= 65 or y >= 610 or x >= 1215 or y <= 90:
                from layout import Layout

                pan(self.c, *Layout(list(self.c.buildings())).center, nav.guard)
                q = nav.city()
                check(target in q.petitions(), "镜头移动后请求发生变化")
                marker = q.find(target)
            nav.hit(marker)
            return event(
                nav.wait(lambda f: f.mode == "event" and bool(f.choices()), 0.45),
                self.b,
            )
        if op == "options":
            return self.options(name)
        if op == "inspect":
            item = " ".join(args[1:])
            fn = nav.tech if args[0] == "research" else nav.law
            return {"详情": fn(ALIASES.get(item, item), False)}
        if op == "research":
            nav.tech(target)
        elif op == "law":
            nav.law(target)
        elif op in ("build", "site"):
            added = nav.build(
                ALIASES.get(args[0], args[0]),
                tuple(map(int, args[1:3])) if op == "site" else None,
                clear=op == "site" and args[-1] == "清障",
            )
            for queued in self.jobs:
                if queued[0] in ("build", "site"):
                    break
                if queued[0] in ("staff", "shift") and queued[1] == "new":
                    queued[1] = added
        elif op == "outpost":
            nav.outpost(args[1], args[0] == "recall")
        elif op == "depot":
            panel = nav.select(args[0])
            nav.hit(panel.find(args[1], "ITEM"))
            nav.close()
        elif op == "ability":
            nav.ability(" ".join(args[:-1]), args[-1])
        elif op == "abilities":
            return {"技能": nav.ability(name)}
        elif op == "cook":
            nav.cook(*args)
        elif op == "produce":
            nav.produce(args[0], args[1], int(args[2]))
        elif op == "district":
            nav.district(args[0], *map(int, args[1:4]), clear=args[-1] == "清障")
        elif op == "upgrade":
            nav.upgrade(args[0], int(args[1]))
        elif op == "heat":
            nav.heat(int(name))
        elif op == "hub":
            nav.hub(*args)
        elif op == "overdrive":
            nav.overdrive(name == "on")
        elif op == "heater":
            nav.heater(" ".join(args[:-1]), args[-1] == "on")
        elif op == "shift":
            nav.shift(" ".join(args[:-1]), args[-1] == "long")
        elif op in ("staff", "maintain"):
            building = " ".join(args[:-2])
            role, num = args[-2:]
            nav.staff(
                building, role, num, self.opts["reserve"].get(role, 0), op == "maintain"
            )
        elif op in ("send", "route"):
            nav.deploy(args[0], args[1])
        elif op == "explore":
            nav.explore(args[0])
        elif op == "recruit":
            nav.recruit(args[0], args[1] if len(args) > 1 else None)
        elif op == "disband":
            nav.open(args[0])
            result = self.b.execute("disband " + args[1])
            check(len(result["现队"]) < len(result["原队"]), "解散未生效")
            nav.close()
        elif op == "move":
            pan(self.c, *map(int, args), nav.guard)
        elif op == "road":
            nav.road([tuple(map(int, args[:2])), tuple(map(int, args[2:]))])
        elif op == "choose":
            self.b.execute("choose " + target)
            q = self.b.frame()
            if q.world and q.mode in ("world", "site") and self.c.paused():
                self.nav.close(q)
        else:
            raise GameError("未知动作")
        return None

    def run(self, cmd, advance):
        q = self.b.frame()
        self.m.bind_text(q)
        initial = self.m.sample()
        if not cmd:
            if q.mode in ("event", "dialog"):
                return event(q)
            mem = {}
            d = Decisions(parse("")[0], mem)
            reasons = d.observe(initial)
            result = d.packet(initial, reasons, True)
            result["任务"] = q.values("EXT_QUEST_PANEL")
            result["天气预报"] = self.c.forecast()
            result["前哨运输"] = self.c.incoming()
            result["仓容"] = {
                k: v
                for k, v in self.c.capacity.items()
                if k in ("煤", "木", "钢", "餐", "生食")
            }
            if q.petitions():
                result["市民请求"] = q.petitions()
            broken = self.c.isolated()
            if broken:
                result["断路"] = broken
            result["暂停"] = initial.paused
            previous = self.load(initial)
            if previous.get("jobs"):
                result["计划"] = previous["jobs"]
            if q.mode != "city":
                result["界面"] = q.mode
            self.file = DATA / "play.json"
            saved = self.load(initial)
            if saved.get("steps"):
                result["顺序计划"] = saved["steps"]
            return result
        resume = cmd == "go"
        old = self.load(initial, resume) if advance else {}
        if resume:
            check(advance, "act 需要明确的指令")
            self.opts, self.jobs = (old["opts"], old["jobs"]) if old else parse("")
        else:
            self.opts, self.jobs = parse(cmd)
            for job in self.jobs:
                if job[0] in ("route", "send", "explore"):
                    if job[1].isdigit():
                        check(int(job[1]) <= len(initial.routes), "队伍不存在")
                        job[1] = list(initial.routes)[int(job[1]) - 1]
                    check(job[1] in initial.routes, "队伍不存在")
            check(self.jobs or advance, "空指令")
        if (
            old
            and len(self.jobs) == 1
            and self.jobs[0][0] == "choose"
            and cmd.startswith("choose ")
        ):
            self.jobs.extend(old["jobs"])
            self.opts = old["opts"]
            resume = True
        if not advance:
            check(not self.opts.get("maintain"), "持续补员请用 turn")
        self.state = {
            "upkeep": old.get("upkeep") if resume else None,
            "opts": self.opts,
            "jobs": self.jobs,
            "memory": old.get("memory", {}),
        }
        if (
            not resume
            and old
            and any(
                self.opts[k] != old["opts"].get(k)
                for k in ("coal", "food", "coal_hours", "food_hours")
            )
        ):
            self.state["memory"].pop("bands", None)
        decisions = Decisions(self.opts, self.state["memory"])
        if not initial.paused and not initial.modal:
            raise GameError("请先 pause")
        if (
            initial.paused
            and q.mode
            in ("tech", "economy", "world", "site", "building", "build", "law")
            and not (q.mode == "law" and self.jobs and self.jobs[0][0] == "law")
        ):
            self.nav.city()
            initial = self.m.sample()
        if initial.modal and q.mode not in ("event", "dialog", "law"):
            raise GameError("请先退出菜单")
        if advance:
            self.save()
        started = time.monotonic()
        limit = initial.hour + self.opts["hours"]
        if not self.opts["cross_day"]:
            limit = min(limit, int(initial.hour // 24) * 24 + 23.85)

        def wake(s):
            if s.modal:
                return "事件"
            if s.hour >= limit:
                return "复盘"
            issues = self.interrupts(decisions, s)
            if issues:
                pending.extend(issues)
                return "风险或选择"
            if self.upkeep(s) or any(self.ready(j, s) for j in self.jobs):
                return "计划可执行"
            if speed > 1 and (limit - s.hour < 0.65 or decisions.speed(s) < speed):
                return "减速"

        pending = []
        while True:
            snap = self.m.sample()
            if snap.modal:
                # Modal root flags are set before the transition has populated choices.
                q = wait_for(
                    self.b.frame,
                    lambda panel: (
                        (panel.mode == "city" and not self.m.guard())
                        or panel.mode == "law"
                        or (
                            panel.mode in ("dialog", "event")
                            and bool(panel.choices())
                            and bool(panel.describe()["信息"])
                        )
                    ),
                    2,
                )
                if q.mode == "city":
                    self.b.stop(self.m)
                    continue
                if q.mode == "law":
                    if self.jobs and self.jobs[0][0] == "law":
                        job = self.jobs.pop(0)
                        if advance:
                            self.save(True)
                        self.nav.law(" ".join(job[1:]), opened=q)
                        self.b.stop(self.m)
                        if advance:
                            self.save()
                        continue
                    if advance:
                        self.save()
                    return {
                        "决策": ["剧情已打开法典"],
                        "法典": q.first("MAIN_CATEGORY_NAME_TEXT"),
                        "可选": q.law_names(),
                    }
                if self.jobs and self.jobs[0][0] == "choose":
                    job = self.jobs.pop(0)
                    if advance:
                        self.save(True)
                    self.perform(job, snap)
                elif advance and confirmation(q) and self.auto < 6:
                    self.auto += 1
                    self.b.execute("choose " + q.choices()[0][0])
                else:
                    if advance:
                        self.save()
                    output = event(q, self.b)
                    if pending:
                        output["同时触发"] = pending
                    return output
                continue
            if not snap.paused:
                raise GameError("请先 pause")
            if (
                advance
                and not pending
                and (
                    snap.hour >= limit
                    or time.monotonic() - started >= self.opts["seconds"]
                )
            ):
                pending.append("复盘")
            if advance and not pending:
                pending.extend(self.interrupts(decisions, snap))
            if pending:
                break
            if self.upkeep(snap):
                self.state["upkeep"] = [snap.hour, snap.pop]
                for row in self.opts["maintain"]:
                    maintenance = ["maintain", *row.split()]
                    if maintenance not in self.jobs:
                        self.jobs.append(maintenance)
            ready = next(
                (i for i, j in enumerate(self.jobs) if self.ready(j, snap)), None
            )
            if ready is not None:
                job = self.jobs.pop(ready)
                if advance:
                    self.save(True)
                try:
                    response = self.perform(job, snap)
                except GameError as err:
                    raise GameError(
                        f"{' '.join(job)}：{err}，未自动重试，需重新提交计划"
                    ) from err
                if advance:
                    self.save()
                if response is not None:
                    return response
                continue
            if not advance:
                check(not self.jobs, "动作条件未满足，请使用 turn 安排延后执行")
                return {}
            speed = decisions.speed(snap)
            if limit - snap.hour < 1:
                speed = 1
            self.b.start(speed, self.m)
            try:
                left = self.opts["seconds"] - (time.monotonic() - started)
                _, reason = self.m.wait(max(0.05, left), wake, True, speed == 3)
            finally:
                self.b.stop(self.m)
            if reason == "手动暂停":
                pending.append("手动暂停")
            if reason == "计时结束":
                pending.append("现实时间上限")
        self.save()
        result = decisions.packet(
            snap,
            list(dict.fromkeys(pending)),
            any("复盘" in x or "上限" in x for x in pending),
        )
        if self.jobs:
            result["待执行"] = len(self.jobs)
        return result
