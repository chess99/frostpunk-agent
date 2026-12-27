"""A single command language shared by CLI and MCP."""

import time
from math import cos, radians, sin

from city import City
from control import click, focus, foreground, key
from memory import GameError
from panel import OPEN, Panel, require_one

HELP = """brief | delta | panel | events | buildings [类型/施工/空岗/*] | laws | research | teams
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

    def watch(self, seconds, speed):
        p = self.frame()
        start = p.brief()
        reason = "计时结束"
        if speed:
            if p.mode != "city" or not self.city.paused():
                raise GameError("run 要求已暂停的城市主界面")
            foreground(self.game)
        try:
            if speed:
                click(
                    self.game,
                    p.named(
                        ("BUTTON_NORMAL", "BUTTON_FAST", "BUTTON_VERYFAST")[speed - 1]
                    ).center(),
                )
            until = time.monotonic() + seconds
            while True:
                p = self.frame()
                if p.mode in ("dialog", "event"):
                    reason = "事件"
                    break
                if (
                    p.alerts() != start["通知"]
                    or self.city.research().rsplit(" ", 1)[0]
                    != start["研究"].rsplit(" ", 1)[0]
                ):
                    reason = "通知或研究变化"
                    break
                if speed and self.city.paused():
                    reason = "游戏已暂停"
                    break
                if time.monotonic() >= until:
                    break
                if speed:
                    foreground(self.game)
                time.sleep(0.18)
        finally:
            if speed and not self.city.paused():
                # Even if the last tree sample failed, the simulation clock is
                # independent. Never send the fallback hotkey outside the game.
                try:
                    self.pause()
                except GameError:
                    if self.game.system(4) == self.city.time and not self.city.paused():
                        key(self.game, 32)
                    if not self.city.paused():
                        raise GameError("未确认暂停，请立即检查游戏时间") from None
        now = self.frame().brief()
        self.last = now
        return {"原因": reason, "变化": changes(start, now), "暂停": now["暂停"]}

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
        before = c.staff_count(obj)
        after = self.press(target)
        if c.selected() != obj:
            raise GameError("建筑选择已变化，请检查分配")
        count = c.staff_count(obj)
        deadline = time.monotonic() + 1.2
        while count == before and time.monotonic() < deadline:
            time.sleep(0.12)
            count = c.staff_count(obj)
        return {
            "面板": after.values("EXT_EMPLOYMENT_MANAGEMENT", "TEXT_CITIZENS_COUNT"),
            "建筑": self.game.name(obj + 72),
            "人数": [before, count],
            "变化": count - before,
            "提示": after.values("SIMPLE_TOOLTIP"),
        }

    def sites(self, radius):
        c = self.city
        ghost = c.ghost()
        _, _, x, z, *_ = require_one(
            [b for b in c.buildings() if b[0].startswith("Generator_")]
        )
        candidates = []
        for angle in range(0, 360, 20):
            xx, zz = (
                round(x + radius * cos(radians(angle))),
                round(z + radius * sin(radians(angle))),
            )
            pos = c.project(c.camera(), xx, zz)
            if not pos:
                continue
            if c.ghost() != ghost:
                raise GameError("预览已变化")
            click(self.game, pos, True)
            if c.placement() == 0:
                candidates.append([xx, zz])
            if len(candidates) >= 4:
                break
        return {"可建": candidates}

    def place(self, x, z):
        c = self.city
        pos = c.project(c.camera(), x, z)
        if not pos:
            raise GameError("位置不可见")
        click(self.game, pos, True)
        if c.placement() != 0:
            return {
                "已下单": False,
                "原因": self.frame().values("SIMPLE_TOOLTIP") or ["位置有警告或无效"],
            }
        before = {n for n, _, _ in c.entities(139)}
        if c.placement() != 0:
            raise GameError("预览已变化")
        click(self.game, pos)
        deadline = time.monotonic() + 2.0
        while True:
            added = sorted({n for n, _, _ in c.entities(139)} - before)
            if added or time.monotonic() > deadline:
                break
            time.sleep(0.12)
        return {
            "新增": added,
            "仍在放置": bool(c.ghost()),
            "提示": [] if added else self.frame().values("SIMPLE_TOOLTIP"),
        }

    def execute(self, cmd):
        args = cmd.split()
        if not args or len(cmd) > 220:
            raise GameError("无效指令")
        op, *args = args
        target = " ".join(args)
        c = self.city
        if op == "help":
            return HELP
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
                and "DEPLOY_PANEL" in n.path()
            ]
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
            q = self.press(n, op == "hover", delay=0.9)
            if op == "hover":
                return unique_tooltips(q)
            if op == "choose" and q.mode == "city":
                self.pause()
                return self.frame().brief()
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
