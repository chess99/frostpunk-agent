"""Semantic game commands. UI navigation never appears in the decision protocol."""

import time
from math import hypot

from control import click, key
from memory import GameError
from panel import OPEN, require_one
from placement import pan, search
from signals import Signals

BUILDINGS = {
    "People": "帐篷 工棚 房舍 决斗场 雪坑 墓园 儿童庇护所 酒馆",
    "Medical": "救护站 医务所 养护所",
    "Food": "伙房 猎人小屋 温室 工业温室 空中猎人",
    "Resources": "采煤机 蒸汽采煤机 煤矿 蒸汽煤矿 高级煤矿 锯木场 蒸汽锯木厂 资源储备站 收集站 钢厂",
    "Tech": "灯塔 前哨队调度站 工作站 工厂 蒸汽枢纽",
    "Faith": "神龛 圣殿 祈祷室 信仰守护者 野外厨房",
}
ALIASES = {"医疗站": "救护站", "工作坊": "工作站", "猎人屋": "猎人小屋", "汤": "薄汤"}
LAW_GRID = {
    "决斗场": "-5,-2",
    "酒馆": "-8,-1",
    "应急班次": "0,-3",
    "延时班次": "0,-5",
    "私酿酒": "-11,0",
    "决斗法": "-7,-4",
    "器官移植": "8,4",
    "养护所": "0,7",
    "假肢": "0,9",
    "薄汤": "-6,2",
    "食品添加剂": "-6,2",
    "根治疗法": "0,3",
    "维持生命": "0,3",
    "双倍口粮": "-3,5",
    "人满为患": "-3,5",
    "儿童庇护所": "5,-2",
    "童工": "5,-2",
    "墓园": "6,2",
    "尸体处理": "6,2",
    "葬礼": "4,4",
}
TECH_TABS = {
    "工棚": 4,
    "房舍": 4,
    "医务所": 4,
    "温室": 4,
    "工业温室": 4,
    "猎人装备": 4,
    "煤矿": 3,
    "采煤机": 3,
    "加速收集": 3,
    "灯塔": 2,
    "前哨队调度站": 2,
    "加热器": 1,
    "蒸汽枢纽": 1,
}


def one(items, what):
    if len(items) != 1:
        raise GameError(f"{what}不可用或不唯一")
    return items[0]


def by_text(q, target, kind=None):
    return [
        n
        for n in q.buttons
        if (not kind or n.name == kind) and target in q.labels.get(n.ptr, [])
    ]


def wait_for(read, condition, seconds=1.6):
    until = time.monotonic() + seconds
    while True:
        value = read()
        if condition(value):
            return value
        if time.monotonic() >= until:
            raise GameError("界面未就绪或游戏拒绝操作")
        time.sleep(0.045)


class Navigator:
    def __init__(self, bridge, sensor=None):
        self.b = bridge
        self.g = bridge.game
        self.c = bridge.city
        self.signals = sensor or Signals(self.c)

    def guard(self):
        if not self.c.paused() or self.signals.guard():
            raise GameError("游戏时间或弹窗已变化")

    def hit(self, node, *, event=False):
        def validate():
            self.signals.check()
            if not event and not self.c.paused():
                raise GameError("操作需要暂停")
            if (
                self.g.name(node.ptr + 472) != node.name
                or not self.g.value(node.ptr + 624, "B") & 1
            ):
                raise GameError("控件已失效")
            if not event and not any(
                s in node.path()
                for s in ("EXT_TECHNOLOGY_PANEL", "EXT_SOCIOTECH_PANEL")
            ):
                self.guard()

        click(self.g, node.center(), settle=0.12, guard=validate)

    def wait(self, condition, delay=0.08):
        time.sleep(delay)
        return wait_for(self.b.frame, condition, 2.3)

    def city(self):
        q = self.b.frame()
        if q.mode != "city" or self.street_mode():
            raise GameError("需要返回城市主界面")
        self.guard()
        return q

    def street_mode(self):
        return self.g.value(self.c.system(190) + 104, "B") == 1

    def close(self, q=None):
        q = q or self.b.frame()
        for _ in range(4):
            if q.mode in ("dialog", "event"):
                return q
            if q.mode == "city" and not self.street_mode():
                return q
            if q.mode == "world":
                self.hit(q.named(OPEN["world"]))
            elif q.mode in ("tech", "law"):
                self.hit(
                    q.named(
                        "CUSTOM_CLOSE_BUTTON" if q.mode == "law" else "CLOSE_BUTTON"
                    )
                )
            else:
                key(self.g, 27, settle=0.15)
            q = self.wait(
                lambda f: (
                    f.mode not in ("dialog",) or any("MESSAGE" in k for k in f.names)
                ),
                0.55,
            )
        if q.mode != "city":
            raise GameError("无法返回城市")
        return q

    def open(self, mode):
        q = self.city()
        self.hit(q.named(OPEN[mode]))
        expected = {"beacon": "building", "outpost": "building"}.get(mode, mode)
        return self.wait(lambda f: f.mode == expected and bool(f.choices()), 0.51)

    def tech(self, target, commit=True):
        if commit and self.c.research() != "空闲":
            raise GameError("研究进行中")
        q = self.open("tech")
        order = list(dict.fromkeys([TECH_TABS.get(target, 1), 1, 2, 3, 4]))
        for idx in order:
            hits = by_text(q, target, "TECH_ENTRY") + by_text(q, target, "GOAL_ENTRY")
            if hits:
                break
            tabs = sorted(
                [n for n in q.buttons if n.name == "TAB_BUTTON"],
                key=lambda n: n.center(),
            )
            if idx > len(tabs) or tabs[idx - 1].flags & 64:
                continue
            self.hit(tabs[idx - 1])
            q = self.wait(lambda f: f.mode == "tech" and "TECH_ENTRY" in f.names, 0.35)
        hits = by_text(q, target, "TECH_ENTRY") + by_text(q, target, "GOAL_ENTRY")
        button = one(hits, target)
        self.hit(button)
        q = self.wait(
            lambda f: (
                target in f.values("DETAILS_WINDOW", "TECH_NAME")
                and (not commit or "START_RESEARCH_BUTTON" in f.names)
            ),
            0.38,
        )
        if not commit:
            info = q.values("DETAILS_WINDOW")
            self.close(q)
            return info
        action = q.named("START_RESEARCH_BUTTON")
        if "开始" not in self.labels(q, action):
            raise GameError("科技未解锁、已完成或资源不足")
        self.hit(action)
        wait_for(self.c.research, lambda v: v != "空闲")
        # Research changes before the tech overlay finishes closing.
        self.wait(
            lambda p: (
                p.mode == "city" or p.mode in ("dialog", "event") and bool(p.choices())
            ),
            0.2,
        )
        return None

    @staticmethod
    def labels(q, n):
        return "".join(q.labels.get(n.ptr, []))

    def law(self, target, commit=True):
        if commit and self.signals.sample().cooldown:
            raise GameError("法典冷却中")
        # For entries outside the Chinese alias set, accept e.g. Shrine=神龛.
        # The final action always requires a matching localised detail title.
        target, _, expected = target.partition("=")
        expected = expected or target
        target = {
            "神龛": "Shrine",
            "圣殿": "Temple",
            "祈祷室": "House of Prayer",
            "信仰守护者": "Faith keepers",
            "野外厨房": "Field Kitchens",
            "治疗室": "House of Healing",
            "巡逻": "Patrol",
            "监狱": "Prison",
        }.get(target, target)
        cat = "调整"
        grid = LAW_GRID.get(
            target, target.removeprefix("格") if target.startswith("格") else ""
        )
        if not grid:
            matches = [
                (name, obj)
                for name, _, obj in self.c.policy(True)
                if name.startswith(("[Faith", "[Order", "[Adaptation", "[People"))
                and name.split("]")[-1].strip().lower() == target.lower()
            ]
            name, obj = one(matches, target)
            if name.startswith(("[Faith", "[Order")):
                cat = "目的"
            grid = f"{self.c.num(obj + 136, 'i')},{self.c.num(obj + 140, 'i')}"
        q = self.open("law")
        if "CATEGORY_BUTTON" in q.names:
            self.hit(one(by_text(q, cat, "CATEGORY_BUTTON"), cat))
            q = self.wait(lambda f: "TECH_ENTRY" in f.names, 0.57)
        grid_x, grid_y = map(int, grid.split(","))
        nodes = [
            n
            for n in q.buttons
            if n.name in ("TECH_ENTRY", "LEFT_OR_ENTRY", "RIGHT_OR_ENTRY")
        ]
        nodes = [
            n
            for n in nodes
            if abs(n.x - (1300 + grid_x * 40)) <= 55
            and abs(n.y - (1200 + grid_y * 50)) <= 15
        ]
        if not nodes:
            raise GameError("法律不在当前视野内或尚未解锁")
        nodes.sort(key=lambda n: abs(n.x - (1300 + grid_x * 40)))
        actual = ""
        for index, node in enumerate(nodes):
            if index:
                # Clicking a node can move the law tree. Re-resolve its live position.
                node = one([a for a in q.buttons if a.ptr == node.ptr], "互斥法律")
            self.hit(node)
            q = self.wait(lambda f: bool(f.first("TECH_NAME_TEXT")), 0.55)
            actual = q.first("TECH_NAME_TEXT")
            if actual == expected or not commit and len(nodes) == 1:
                break
        if not commit:
            result = q.describe(detail=True)["信息"]
            self.close(q)
            return result
        if actual != expected:
            raise GameError("请按实际法律名称签署，当前为" + actual)
        if q.first("COOLDOWN_ACTIVE_TEXT"):
            raise GameError("法典冷却中")
        self.hit(q.named("ACTIVATE_SOCIOTECH_BUTTON"))
        self.wait(
            lambda f: f.mode != "law" or bool(f.first("COOLDOWN_ACTIVE_TEXT")), 0.55
        )

    def prepare_build(self, target):
        q = self.open("build")
        names = [n.name for n in q.buttons if "BUILDING_TABS_PANEL" in n.path()]
        preferred = [tab for tab in names if target in BUILDINGS.get(tab, "").split()]
        for tab in [None, *dict.fromkeys(preferred + names)]:
            if tab:
                button = q.named(tab, "BUILDING_TABS_PANEL")
                if button.flags & 64:
                    continue
                self.hit(button)
                q = self.wait(
                    lambda f: f.mode == "build" and "BUILDING_BUTTON" in f.names, 0.27
                )
            hits = by_text(q, target, "BUILDING_BUTTON")
            if hits:
                self.hit(require_one(hits))
                wait_for(self.c.ghost, bool)
                time.sleep(0.2)
                return
        raise GameError("当前不可建造：" + target)

    def build(self, target, coords=None):
        self.prepare_build(target)
        if not coords:
            coords = one(
                search(self.c, [22, 33, 44, 56, 68], guard=self.guard), "安全地块"
            )
        self.guard()
        result = self.b.place(*coords)
        if not result.get("新增"):
            raise GameError("未确认施工，请查看地块")
        self.close()
        return result["新增"][0]

    def road(self, points):
        self.city()
        pos = [self.c.project(self.c.camera(), x, z) for x, z in points]
        if not all(pos) or hypot(pos[0][0] - pos[1][0], pos[0][1] - pos[1][1]) < 8:
            raise GameError("道路端点不可用")
        self.open("build")
        # The road control slides in after the tab contents.
        q = self.wait(
            lambda f: any(
                n.name == "BUILD_STREET_BUTTON" and n.center()[1] < 690 for n in f.nodes
            ),
            0.35,
        )
        self.hit(
            one(
                [
                    n
                    for n in q.nodes
                    if n.kind == "UIButton" and n.name == "BUILD_STREET_BUTTON"
                ],
                "道路",
            )
        )
        wait_for(self.street_mode, bool)
        time.sleep(0.4)

        def check():
            self.guard()
            if not self.street_mode():
                raise GameError("铺路模式已退出")

        before = self.c.resources()["木"]
        for xy in pos:
            click(self.g, xy, True, guard=check, settle=0.09)
            click(self.g, xy, guard=check, settle=0.24)
        if self.street_mode():
            key(self.g, 27)
        if self.c.resources()["木"] >= before:
            raise GameError("道路没有扣除木材，需检查路线")

    def select(self, name):
        self.city()
        _, obj, x, z, y, *_ = one([r for r in self.c.buildings() if r[0] == name], name)
        pan(self.c, x, z, self.guard)
        pos = self.c.project(self.c.camera(), x, z, y)
        if not pos:
            raise GameError("建筑被遮挡")
        for dy in (0, -10, 9, -20):
            xy = (pos[0], pos[1] + dy)
            click(self.g, xy, True, settle=0.05)

            def check():
                self.guard()
                if self.g.value(self.c.system(76) + 0x2298) != obj:
                    raise GameError("预选目标已改变")

            if self.g.value(self.c.system(76) + 0x2298) == obj:
                click(self.g, xy, guard=check, settle=0.15)
                return self.wait(
                    lambda f: f.mode == "building" and self.c.selected() == obj, 0.3
                )
        raise GameError("目标建筑被遮挡")

    def staff(self, name, role, count, reserve=0, maintain=False):
        q = self.select(name)
        obj = self.c.selected()
        for _ in range(26):
            row = one(
                [
                    n.parent
                    for n in q.texts
                    if n.name == "CITIZENS_NAME_TEXT" and n.text == role
                ],
                role,
            )

            def inside(n, row=row):
                return any(a.ptr == row.ptr for a in n.lineage())

            current = int(
                one(
                    [
                        n.text
                        for n in q.texts
                        if n.name == "TEXT_CITIZENS_COUNT"
                        and inside(n)
                        and n.text.isdecimal()
                    ],
                    "人数",
                )
            )
            if _ == 0:
                if maintain and count != "max" and current >= int(count):
                    break
                if reserve:
                    free = self.signals.sample().free[
                        ("工人", "工程师", "儿童", "机器人").index(role)
                    ]
                    if free is None:
                        raise GameError("缺少可用人手读数")
                    budget = current + max(0, free - reserve)
                    if count == "max":
                        caps = [
                            int(n.text.split("/")[1])
                            for n in q.texts
                            if n.name == "TEXT_CITIZENS_COUNT"
                            and "/" in n.text
                            and n.text.split("/")[1].isdigit()
                        ]
                        count = str(min([budget, *caps]))
                    if int(count) > budget:
                        if maintain:
                            count = str(budget)
                        else:
                            raise GameError("人手预留冲突")
            if count == str(current):
                break
            op = (
                "MAX"
                if count == "max"
                else "ZERO"
                if count == "0"
                else "PLUS"
                if int(count) > current
                else "MINUS"
            )
            if self.c.selected() != obj:
                raise GameError("所选建筑已变化")
            self.hit(
                one(
                    [n for n in q.buttons if n.name == "BUTTON_" + op and inside(n)],
                    role,
                )
            )
            if op in ("MAX", "ZERO"):
                break
            q = self.wait(
                lambda f, current=current, inside=inside: any(
                    n.name == "TEXT_CITIZENS_COUNT"
                    and inside(n)
                    and n.text.isdecimal()
                    and int(n.text) != current
                    for n in f.texts
                )
            )
        else:
            raise GameError("岗位调配超限")
        self.close()

    def deploy(self, identity, target):
        obj = one([o for n, o, _ in self.c.entities(104) if n == identity], "队伍")

        def button(q):
            return one(
                [
                    n
                    for n in q.buttons
                    if "/EXT_EXPEDITION/BUTTON" in n.path()
                    and self.g.value(self.g.value(n.parent.ptr + 0x280)) == obj
                ],
                identity,
            )

        q = self.b.frame()
        if not q.world or not button(q).flags & 64:
            self.hit(button(q))
            q = self.wait(lambda f: f.world, 0.95)
        if not button(q).flags & 64:
            raise GameError("未选中指定队伍")
        dest = q.find(target)
        if not any(s in dest.path() for s in ("/SITE_SELECTOR/", "/CITY_SELECTOR/")):
            raise GameError("目的地无效")
        self.hit(dest)
        q = self.wait(
            lambda f: "CONFIRM" in f.names or bool(f.values("SIMPLE_TOOLTIP")), 0.55
        )
        if target not in q.values("EXT_WORLD_MAP_SELECTION_PANEL", "TEXT_NAME"):
            raise GameError("目的地未匹配 " + " ".join(q.values("SIMPLE_TOOLTIP")))
        if not button(q).flags & 64:
            raise GameError("队伍选择已改变")
        self.hit(q.named("CONFIRM", "EXT_EXPEDITION_CONFIRMATION_PANEL"))
        self.wait(lambda f: "CONFIRM" not in f.names, 0.35)
        self.close()

    def recruit(self, kind, target):
        self.open(kind)
        before = set(self.c.teams())
        self.b.execute("recruit")
        if len(set(self.c.teams()) - before) != 1:
            raise GameError("未能组队")
        if target:
            self.deploy((set(self.c.teams()) - before).pop(), target)
        else:
            self.close()
