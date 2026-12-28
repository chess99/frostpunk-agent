"""A single command language shared by CLI and MCP."""

import time

from .city import City
from .control import click, focus, key
from .memory import GameError
from .panel import OPEN, Panel, require_one

HELP = """turn 检查连接与局势 | unverified_client 先征求玩家同意，再用 probe <sha256> 只读核对
turn go 恢复 | turn 'research 工棚;build 帐篷 2' 下达并推进 | act '...' 只执行
play go 接续顺序计划 | forecast 24 [方案JSON] 比较煤与餐库存
map [x z] 城市路网 | blueprint x z 建筑 数量 [建筑 数量] [留空 x z 半径] | construct 方案编号
compare law 法律 法律 | compare research 科技 科技 | compare routes 秩序与信仰 | names 别名
play 'wait 6 arrival;explore 1' | act lots 建筑 | act site 建筑 x z | act upgrade 房舍 数量
brief | delta | panel | events | buildings [类型/施工/空岗/*] | deposits | techs [科技名] | laws | research | teams | ending
heating | act options needs/economy | act hub 枢纽ID 1/2/day/long/always | act overdrive on/off
act district 建筑 数量 x z [清障] | act outpost start/recall 地名 | act explore 队伍ID
open build/tech/law/economy/world/beacon/outpost | back | pick 名称或@编号 | hover 名称或@编号
select 建筑ID | staff 工人/工程师/儿童/机器人 +1/-1/max/zero | tab 1..4
tech 科技名 | research-start | law 格x,y | sign | build 建筑名 | sites [半径] | place x z
team 序号 | send 地名 | recruit | disband | choose @编号 | focus | pause | run 秒数 [1..3] | watch 秒数
操作前暂停。先 open 再用 panel 所列选项。科技/法典先看详情。霜地先选队，点击地点后按实际面板确认。"""


def changes(old, new):
    return {
        k: new.get(k)
        for k in old.keys() | new.keys()
        if k not in old or old.get(k) != new.get(k) or k not in new
    }


def number(value, low, high):
    n = int(value)
    if not low <= n <= high:
        raise GameError(f"范围 {low}..{high}")
    return n


class Bridge:
    def __init__(self, game):
        self.game = game
        self.city = City(game)
        self.last = {}

    def frame(self):
        if self.game.system(4) != self.city.time:
            raise GameError("游戏已切换，请重新连接")
        return Panel(self.city)

    def press(self, node, hover=False, delay=0.45):
        if (
            self.game.name(node.ptr + 0x1D8) != node.name
            or not self.game.num(node.ptr + 0x270, "I") & 1
        ):
            raise GameError("目标已变更")
        click(self.game, node.center(), hover)
        time.sleep(delay)
        return self.frame()

    def pause(self):
        if not self.city.paused():
            p = self.frame()
            if p.mode in ("event", "dialog"):
                return {"等待事件": True, "手动暂停": False}
            if p.mode != "city":
                raise GameError("非城市视图，未发送暂停，检查游戏时间")
            self.press(p.named("BUTTON_PAUSE"), delay=0.05)
        if not self.city.paused():
            raise GameError("未确认暂停")
        return {"暂停": True}

    def start(self, speed, signals):
        p = self.frame()
        if p.mode != "city" or not self.city.paused():
            raise GameError("推进要求已暂停的城市主界面")
        signals.bind_text(p)

        def ready():
            if signals.guard() or not self.city.paused():
                raise GameError("时间或弹窗变化")

        button = p.named(("BUTTON_NORMAL", "BUTTON_FAST", "BUTTON_VERYFAST")[speed - 1])
        click(self.game, button.center(), settle=0.04, guard=ready)

    def stop(self, signals):
        try:
            return self._pause_after_run(signals)
        except (GameError, OSError) as exc:
            raise GameError(
                f"已停止自动输入，未确认暂停，游戏可能仍在走时。{exc}"
            ) from exc

    def _pause_after_run(self, signals):
        signals.check()
        if self.city.paused():
            return True
        if signals.guard():
            # A notification can briefly look modal while simulation time advances.
            # Do not toggle a truly frozen event, even when user-pause is false.
            before = self.game.value(self.city.time + 176)
            time.sleep(0.09)
            signals.check()
            if self.city.paused():
                return True
            if self.game.value(self.city.time + 176) == before:
                return False
        key(self.game, 32, settle=0.07)
        end = time.monotonic() + 0.5
        while not self.city.paused():
            if signals.guard():
                return False
            if time.monotonic() > end:
                # Space may be ignored while the opening camera animation runs.
                # Only use the idempotent HUD pause button as fallback.
                return bool(self.pause().get("暂停"))
            time.sleep(0.03)
        return True

    def after_event(self, monitor):
        """Scripted beacon and storm sequences may take us to the map with time frozen."""
        until = time.monotonic() + 16
        returned = False
        while not self.city.paused() and not monitor.guard():
            panel = self.frame()
            if panel.world and not returned and "ENTER_WORLD_MAP_BUTTON" in panel.names:
                time.sleep(0.55)
                if monitor.guard():
                    break
                self.press(self.frame().named("ENTER_WORLD_MAP_BUTTON"), delay=0.35)
                returned = True
            elif panel.mode == "city" and "BUTTON_PAUSE" in panel.names:
                self.stop(monitor)
                break
            elif time.monotonic() >= until:
                raise GameError("过场未结束，未确认暂停，请检查当前视图")
            else:
                time.sleep(0.16)

    def watch(self, seconds, speed):
        from .signals import Signals, stamp

        m = Signals(self.city)
        initial = m.sample()

        def edge(s):
            if s.modal:
                return "事件"
            if set(s.alerts) - set(initial.alerts):
                return "新通知"
            if s.project != initial.project:
                return "研究变化"
            if s.routes != initial.routes:
                return "队伍变化"
            if s.cooldown == 0 and initial.cooldown:
                return "法典可用"
            for name in ("煤", "餐"):
                if s.resources[name] == 0 and initial.resources[name] > 0:
                    return name + "耗尽"

        def view(s):
            return {
                "时间": stamp(s.hour),
                "资源": s.resources,
                "研究": s.research,
                "队伍": list(s.routes),
                "通知": list(s.alerts),
            }

        if speed and (not initial.paused or initial.modal):
            raise GameError("推进要求已暂停的城市主界面")
        if speed:
            self.start(speed, m)
        try:
            snap, reason = m.wait(seconds, edge, bool(speed), speed == 3)
        finally:
            if speed:
                self.stop(m)
        snap = m.sample()
        result = {
            "原因": reason,
            "变化": changes(view(initial), view(snap)),
            "暂停": snap.paused,
        }
        if snap.modal:
            result["待处理"] = self.frame().describe()
        return result

    def select(self, target):
        c = self.city
        name, obj, x, z, y, *_ = require_one(
            [row for row in c.buildings() if row[0] == target]
        )
        pos = c.project(c.camera(), x, z, y)
        if not pos:
            raise GameError("建筑在视野外或被界面遮挡")
        click(self.game, pos, True)
        if self.game.num(c.system(76) + 0x2298) != obj:
            raise GameError("预选建筑不匹配，未点击")
        click(self.game, pos)
        time.sleep(0.45)
        if c.selected() != obj:
            raise GameError("未选中请求的建筑")
        return {"建筑": name, **self.frame().describe()}

    def staff(self, p, role, action):
        c = self.city
        obj = c.selected()
        if p.mode != "building" or not obj:
            raise GameError("请先选中建筑")
        row = require_one(
            [
                n.parent
                for n in p.texts
                if n.name == "CITIZENS_NAME_TEXT" and n.text == role
            ]
        )
        btn = {"+1": "PLUS", "-1": "MINUS", "zero": "ZERO", "max": "MAX"}.get(action)
        if not btn:
            raise GameError("人手操作只接受 +1 -1 zero max")
        target = require_one(
            [
                n
                for n in p.buttons
                if n.name == "BUTTON_" + btn
                and any(a.ptr == row.ptr for a in n.lineage())
            ]
        )

        def assigned(panel):
            text = require_one(
                [
                    n.text
                    for n in panel.texts
                    if n.name == "TEXT_CITIZENS_COUNT"
                    and n.text.isdecimal()
                    and any(a.ptr == row.ptr for a in n.lineage())
                ]
            )
            return int(text)

        before = assigned(p)
        after = self.press(target)
        if c.selected() != obj:
            raise GameError("建筑选择已变化，请检查分配")
        count = assigned(after)
        return {
            "面板": after.values("EXT_EMPLOYMENT_MANAGEMENT", "TEXT_CITIZENS_COUNT"),
            "建筑": self.game.name(obj + 72),
            "人数": [before, count],
            "变化": count - before,
            "提示": after.values("SIMPLE_TOOLTIP"),
        }

    def sites(self, radius):
        from .placement import search

        return {"可建": search(self.city, [radius], 4)}

    def place(self, x, z, clear=False, expected=None):
        c = self.city
        pos = c.project(c.camera(), x, z)
        if not pos:
            raise GameError("位置不可见")
        from .placement import preview

        ghost = c.ghost()
        if not preview(c, pos, ghost, clear):
            return {
                "已下单": False,
                "原因": self.frame().values("SIMPLE_TOOLTIP") or ["位置有警告或无效"],
            }
        before = {n for n, _, _ in c.entities(139)}
        in_progress = {o for o, _ in c.components(141)}
        from .signals import Signals

        monitor = Signals(c)

        def validate():
            if expected is not None:
                from .layout import distance
                from .planning import snap

                if ghost != c.ghost() or distance(snap(c), expected) > 0.25:
                    raise GameError("实际吸附位置已改变，停止下单")
            if (
                not c.paused()
                or monitor.guard()
                or ghost != c.ghost()
                or c.placement(clear) != 0
            ):
                raise GameError("预览已变化")

        click(self.game, pos, guard=validate, settle=0.08)
        deadline = time.monotonic() + 2.0
        while True:
            added = sorted({n for n, _, _ in c.entities(139)} - before)
            upgrades = [
                n for n, o, _ in c.entities(141) if o not in in_progress and n in before
            ]
            if added or upgrades or time.monotonic() > deadline:
                break
            time.sleep(0.12)
        return {
            "新增": added,
            "升级": upgrades,
            "仍在放置": bool(c.ghost()),
            "提示": [] if added or upgrades else self.frame().values("SIMPLE_TOOLTIP"),
        }

    def execute(self, cmd):
        args = cmd.split()
        if args and args[0] in ("compare", "names"):
            from .compare import compare

            return compare(self, args)
        if args and args[0] in ("map", "blueprint", "construct"):
            from .planning import run

            return run(self, cmd)
        if args and args[0] == "forecast":
            from .forecast import forecast

            if len(cmd) > 16384:
                raise GameError("方案过长")
            return forecast(self, cmd.strip()[8:].strip())
        if args and args[0] == "play":
            from .campaign import schedule
            from .turn import Turn

            return schedule(self, cmd.strip()[4:].strip(), Turn(self))
        if args and args[0] in ("turn", "act"):
            from .turn import Turn

            if len(cmd) > 16384:
                raise GameError("计划过长")
            return Turn(self).run(
                cmd.strip()[len(args[0]) :].strip(), args[0] == "turn"
            )
        if not args or len(cmd) > 220:
            raise GameError("无效指令")
        op, *args = args
        target = " ".join(args)
        c = self.city
        if op == "help":
            return HELP
        if op == "heating":
            return c.heating()
        if op == "techs":
            from .actions import resolve
            from .research import options

            return options(c, resolve("科技", target))
        if op == "deposits":
            return [
                f"{k}{n if n < 2147483647 else '∞'} {name} {x},{z}"
                for name, k, n, x, z in c.deposits()
                if not target or k == target
            ]
        if op == "buildings":
            return c.list_buildings(target)
        if op == "laws":
            return c.adopted(True)
        if op == "research":
            return {"研究": c.research(), "完成": c.adopted()}
        if op == "teams":
            return c.teams()
        if op == "focus":
            return focus(self.game)
        if op == "pause":
            return self.pause()
        if op in ("run", "watch"):
            if len(args) not in (1, 2):
                raise GameError("需要秒数和可选速度档位")
            return self.watch(
                number(args[0], 1, 60),
                number(args[1] if len(args) == 2 else 1, 1, 3) if op == "run" else 0,
            )
        p = self.frame()
        if op in ("brief", "delta"):
            now = p.brief()
            result = changes(self.last, now) if op == "delta" else now
            self.last = now
            return result
        if op == "panel":
            return p.describe()
        if op == "events":
            return {
                "通知": p.alerts(),
                "任务": p.values("EXT_QUEST_PANEL"),
                "当前": p.describe() if p.mode in ("event", "dialog") else None,
            }
        if not c.paused() and p.mode not in ("dialog", "event"):
            raise GameError("请先 pause")
        if op == "back":
            if p.mode in ("city", "event", "dialog"):
                raise GameError("没有可安全退出的面板")
            if p.mode == "world":
                return self.press(p.named("ENTER_WORLD_MAP_BUTTON"), delay=1.1).brief()
            key(self.game, 27)
            time.sleep(0.8)
            return self.frame().brief()
        if (
            op == "open"
            and target in OPEN
            and (p.mode == "city" or p.world and target in ("beacon", "outpost"))
        ):
            after = self.press(p.named(OPEN[target]), delay=1.15)
            return after.describe()
        if op == "select" and p.mode == "city":
            return self.select(target)
        if op == "staff" and len(args) == 2:
            return self.staff(p, *args)
        if op == "sites" and p.mode == "place":
            return self.sites(number(target or 36, 10, 200))
        if op == "place" and p.mode == "place" and len(args) == 2:
            return self.place(*(number(v, -400, 400) for v in args))
        if op == "tab" and p.mode == "tech":
            tabs = sorted(
                [n for n in p.buttons if n.name == "TAB_BUTTON"],
                key=lambda x: x.center(),
            )
            return self.press(
                tabs[number(target, 1, len(tabs)) - 1], delay=0.85
            ).describe()
        if op in ("build", "tech", "law") and p.mode == op:
            n = p.find(target, "BUILDING_BUTTON" if op == "build" else "TECH_ENTRY")
            after = self.press(n, delay=1.05)
            if op == "build":
                return {"放置": bool(c.ghost()), "提示": after.values("SIMPLE_TOOLTIP")}
            return after.describe(detail=True)
        if op == "sign" and p.mode == "law":
            if p.first("COOLDOWN_ACTIVE_TEXT"):
                raise GameError(p.first("COOLDOWN_ACTIVE_TEXT"))
            before = set(c.adopted(True))
            q = self.press(p.named("ACTIVATE_SOCIOTECH_BUTTON"), delay=1)
            return {
                "新增法律": sorted(set(c.adopted(True)) - before),
                "面板": q.describe(),
            }
        if op == "research-start" and p.mode == "tech":
            before = c.research()
            q = self.press(p.named("START_RESEARCH_BUTTON"), delay=1)
            return {
                "研究": [before, c.research()],
                "界面": q.mode,
                "提示": q.values("SIMPLE_TOOLTIP"),
            }
        if op in ("recruit", "disband") and p.mode == "building":
            before = c.teams()
            buttons = [
                n
                for n in p.buttons
                if n.name
                == ("BUTTON_ADD_SLOT" if op == "recruit" else "BUTTON_DISBAND")
                and ("DEPLOY_PANEL" if op == "recruit" else "UNIT_SLOT") in n.path()
                and n.flags & 8
            ]
            if not buttons:
                raise GameError(
                    "没有可用的组队或解散按钮，请检查调度站、队伍位置和资源"
                )
            q = self.press(buttons[number(target or 1, 1, len(buttons)) - 1], delay=1.2)
            return {
                "原队": before,
                "现队": c.teams(),
                "界面": q.mode,
                "提示": q.values("SIMPLE_TOOLTIP"),
            }
        if op == "team" and p.mode in ("city", "world", "site"):
            teams = [n for n in p.buttons if "/EXT_EXPEDITION/BUTTON" in n.path()]
            return self.press(
                teams[number(target, 1, len(teams)) - 1], delay=1.2
            ).describe()
        if op == "send" and p.mode in ("world", "site"):
            if not c.teams():
                raise GameError("没有队伍")
            if not any(
                n.flags & 64 for n in p.buttons if "/EXT_EXPEDITION/BUTTON" in n.path()
            ):
                raise GameError("请先 team 选择队伍")
            n = p.find(target)
            if not any(v in n.path() for v in ("/SITE_SELECTOR/", "/CITY_SELECTOR/")):
                raise GameError("需要地图地点")
            q = self.press(n, delay=0.95)
            return {
                "待确认": "CONFIRM" in q.names
                and "EXT_EXPEDITION_CONFIRMATION_PANEL" in q.names,
                "行程": q.values("EXT_EXPEDITION_CONFIRMATION_PANEL"),
                "目标": target,
                "地点面板": q.values("EXT_WORLD_MAP_SELECTION_PANEL"),
                "提示": q.values("SIMPLE_TOOLTIP"),
                "界面": q.mode,
            }
        if op in ("pick", "hover", "choose"):
            n = p.find(target)
            if (
                p.mode in ("event", "dialog")
                and op != "hover"
                and (op != "choose" or not target.startswith("@"))
            ):
                raise GameError("事件选项需要 choose @编号")
            if op == "choose" and p.mode not in ("event", "dialog"):
                raise GameError("事件已失效")
            if op != "hover" and n.name in (
                "ACTIVATE_SOCIOTECH_BUTTON",
                "START_RESEARCH_BUTTON",
                "BUTTON_ADD_SLOT",
                "BUTTON_DISBAND",
            ):
                raise GameError("请使用 sign/research-start/recruit/disband")
            if op == "choose":
                if n.name == "CHOICE" and not n.flags & 8:
                    raise GameError("选项暂不可用")
                from .signals import Signals

                monitor = Signals(c)

                def same_event():
                    monitor.check()
                    if self.frame().find(target).ptr != n.ptr:
                        raise GameError("事件已改变")

                from .metrics import record_choice
                from .turn import event

                decision = event(p)
                click(self.game, n.center(), guard=same_event, settle=0.035)
                record_choice(target, decision)
                until = time.monotonic() + 1.8
                while monitor.guard() and time.monotonic() < until:
                    time.sleep(0.04)
                if not monitor.guard():
                    self.after_event(monitor)
                time.sleep(0.28)
                after = self.frame()
                return after.brief() if after.mode == "city" else after.describe()
            q = self.press(n, op == "hover", delay=0.9)
            if op == "hover":
                return unique_tooltips(q)
            return q.describe()
        raise GameError(f"{p.mode} 界面不支持此命令，请查看 help 或 panel")


def unique_tooltips(panel):
    return list(
        dict.fromkeys(
            n.text
            for n in panel.texts
            if "TOOLTIP" in n.path() and "TOOLTIP_DETAILS" not in n.path()
        )
    )
