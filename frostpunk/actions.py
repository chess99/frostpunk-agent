"""Semantic game commands. UI navigation never appears in the decision protocol."""

import time
from math import hypot

from .control import click, key
from .memory import GameError
from .panel import OPEN, clean, require_one
from .placement import pan
from .signals import Signals

BUILDINGS = {
    "People": "帐篷 工棚 房舍 决斗场 雪坑 墓园 儿童庇护所 酒馆",
    "Medical": "救护站 医务所 养护所",
    "Food": "伙房 猎人小屋 温室 工业温室 空中猎人小屋",
    "Resources": "采煤机 蒸汽采煤机 煤矿 蒸汽煤矿 高级煤矿 锯木场 蒸汽锯木厂 资源储备站 大型资源储备站 收集站 钢厂 冰墙钻机 蒸汽冰墙钻机 蒸汽钢厂 高级制钢厂",
    "Tech": "灯塔 前哨队调度站 工作站 工厂 蒸汽枢纽",
    "Faith": "神龛 圣殿 祈祷室 信仰守护者 野外厨房",
}
NAMES = {
    "建筑": {
        "空中猎人": "空中猎人小屋",
        "猎人飞艇": "空中猎人小屋",
        "医疗站": "救护站",
        "工作坊": "工作站",
        "猎人屋": "猎人小屋",
    },
    "法律": {
        "邻里守望": "邻里守望组织",
        "晨会": "晨间集会",
        "私酿酒": "私酿威士忌酒",
        "薄汤": "汤",
        "假肢": "义肢",
    },
    "技能": {"巡逻": "巡逻队"},
    "排产": {"假肢": "义肢"},
    "食谱": {"薄汤": "汤"},
    "科技": {"灯塔：瞭望镜": "灯塔：立体镜片"},
    "地点": {"冰隙": "冰窟", "雪洞": "雪穴", "深坑": "深谷"},
}


def resolve(kind, value):
    return NAMES[kind].get(value, value)


class LawMismatch(GameError):
    """The grid location exists but the requested branch is not visible."""


LAW_GRID = {
    "决斗场": "-5,-2",
    "酒馆": "-8,-1",
    "应急班次": "0,-3",
    "延时班次": "0,-5",
    "私酿威士忌酒": "-11,0",
    "决斗法": "-7,-4",
    "器官移植": "8,4",
    "养护所": "0,7",
    "义肢": "0,9",
    "汤": "-6,2",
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
                for s in (
                    "EXT_TECHNOLOGY_PANEL",
                    "EXT_SOCIOTECH_PANEL",
                    "EXT_ECONOMY_PANEL",
                )
            ):
                self.guard()

        click(self.g, node.center(), settle=0.12, guard=validate)

    def wait(self, condition, delay=0.08):
        time.sleep(delay)
        return wait_for(self.b.frame, condition, 2.3)

    def city(self):
        q = self.b.frame()
        if q.mode != "city":
            if not self.c.paused() or q.mode not in (
                "site",
                "world",
                "building",
                "build",
                "tech",
                "economy",
                "law",
            ):
                raise GameError("无法自动返回城市，当前界面：" + q.mode)
            q = self.close(q)
        if q.mode != "city" or self.street_mode() or self.c.ghost():
            raise GameError("请先结束放置或处理事件")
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
        target = resolve("科技", target)
        if commit and self.c.research() != "空闲":
            raise GameError("研究进行中")
        from .research import catalog

        item = catalog(self.c).get(target)
        if commit and item:
            if item["状态"] != "待研究":
                raise GameError(item["状态"])
            if item["缺前置"]:
                raise GameError("前置：" + "/".join(item["缺前置"]))
            if item["缺资源"]:
                raise GameError("缺资源：" + str(item["缺资源"]))
        q = self.open("tech")
        tab = {"H": 1, "E": 2, "R": 3, "F": 4}.get(item["分支"] if item else "", 1)
        order = list(dict.fromkeys([TECH_TABS.get(target, tab), 1, 2, 3, 4]))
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
        if self.labels(q, action) not in ("开始", "升级") or not action.flags & 8:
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

    def law(self, target, commit=True, opened=None):
        target = resolve("法律", target)
        if commit and self.signals.sample().cooldown:
            raise GameError("法典冷却中")
        # For entries outside the Chinese alias set, accept e.g. Shrine=神龛.
        # The final action always requires a matching localised detail title.
        target, _, expected = target.partition("=")
        expected = expected or target
        target = {
            "神龛": "Shrine",
            "晚间祈祷": "Evening of Prayers",
            "圣殿": "Temple",
            "祈祷室": "House of Prayer",
            "信仰守护者": "Faith keepers",
            "野外厨房": "Field Kitchens",
            "治疗室": "House of Healing",
            "巡逻": "Patrol",
            "邻里守望组织": "Neighborhood watch",
            "晨间集会": "Morning gathering",
            "警卫站": "Guardpost unlock",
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
        q = opened or self.open("law")
        if not opened:
            time.sleep(0.46)
            q = self.b.frame()
        if "CATEGORY_BUTTON" in q.names:
            self.hit(
                one(by_text(q, cat, "CATEGORY_BUTTON"), cat), event=opened is not None
            )
            q = self.wait(lambda f: "TECH_ENTRY" in f.names, 0.57)
        grid_x, grid_y = map(int, grid.split(","))
        from .control import drag

        # Some entries (notably prostheses) are below the initial viewport.
        for _ in range(3):
            raw = [
                n
                for n in q.nodes
                if n.name in ("TECH_ENTRY", "LEFT_OR_ENTRY", "RIGHT_OR_ENTRY")
                and abs(n.x - (1300 + grid_x * 40)) <= 55
                and abs(n.y - (1200 + grid_y * 50)) <= 15
            ]
            if not raw:
                break
            x, y = raw[0].center()
            if 110 < x < 1160 and 85 < y < 660:
                break
            drag(
                self.g,
                (745, 480),
                (
                    745 + max(-350, min(350, 640 - x)),
                    480 + max(-280, min(175, 360 - y)),
                ),
            )
            q = self.b.frame()
            if q.mode != "law":
                raise GameError("法典已关闭")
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
            self.hit(node, event=opened is not None)
            q = self.wait(lambda f: bool(f.first("TECH_NAME_TEXT")), 0.55)
            actual = q.first("TECH_NAME_TEXT")
            if actual == expected or len(nodes) == 1:
                break
        if not commit:
            result = q.describe(detail=True)["信息"]
            self.close(q)
            if actual != expected:
                raise LawMismatch(
                    f"未找到{expected}，该格显示{actual}，请核对互斥项或名称"
                )
            return result
        if actual != expected:
            raise GameError("请按实际法律名称签署，当前为" + actual)
        if q.first("COOLDOWN_ACTIVE_TEXT"):
            raise GameError("法典冷却中")
        self.hit(q.named("ACTIVATE_SOCIOTECH_BUTTON"), event=opened is not None)
        self.wait(
            lambda f: f.mode != "law" or bool(f.first("COOLDOWN_ACTIVE_TEXT")), 0.55
        )

    def prepare_build(self, target, quote=False):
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
                button = require_one(hits)
                if not button.flags & 8:
                    self.close(q)
                    raise GameError(target + "不可用，请检查库存或前置条件")
                price = None
                if quote:
                    click(self.g, button.center(), True, guard=self.guard)
                    tooltip = self.b.frame()
                    price = tooltip.first("CONSTRUCTION_COST_TEXT") or ""
                self.hit(button)
                wait_for(self.c.ghost, bool)
                time.sleep(0.2)
                return price
        self.close(q)
        raise GameError("当前不可建造：" + target)

    def ranked(self, layout, target, anchor=None):
        from .streets import network, streetside

        try:
            roads = network(self.c)
        except GameError:
            return layout.rank(target, anchor=anchor)
        extra = streetside(
            roads, anchor or layout.center, 36 if anchor else 125, target == "蒸汽枢纽"
        )
        ranked = layout.rank(target, anchor=anchor, extra=extra)
        if anchor:
            return [
                lot
                for lot in ranked
                if hypot(lot.x - anchor[0], lot.z - anchor[1]) <= 40
            ][:160]
        # Spread samples across distinct lots before retrying near the same snap.
        diverse = []
        for lot in ranked:
            if all(hypot(lot.x - other.x, lot.z - other.z) >= 6 for other in diverse):
                diverse.append(lot)
            if len(diverse) >= 240:
                break
        return diverse

    def lots(self, target):
        """Offer separated buildable lots without buying any building."""
        from .layout import Layout, distance
        from .placement import preview

        layout = Layout(list(self.c.buildings()))
        pan(self.c, *layout.center, self.guard)
        self.prepare_build(target)
        ghost = self.c.ghost()
        matrix = self.c.camera()
        candidates = []
        try:
            for lot in self.ranked(layout, target):
                xz = (lot.x, lot.z)
                if any(distance(xz, other["地块"]) < 19 for other in candidates):
                    continue
                point = self.c.project(matrix, *xz)
                if not point:
                    continue
                self.guard()
                if not preview(self.c, point, ghost):
                    continue
                obj = self.g.value(ghost + 24)
                pos = tuple(round(self.g.value(obj + i, "f")) for i in (256, 264))
                if any(distance(pos, other["地块"]) < 16 for other in candidates):
                    continue
                item = layout.explain(target, pos)
                item["指令"] = f"site {target} {lot.x} {lot.z}"
                candidates.append(item)
                if len(candidates) == 4:
                    break
        finally:
            if self.c.ghost() == ghost and self.c.paused():
                self.close()
        return {"建筑": target, "可选位置": candidates}

    def build(self, target, coords=None, clear=False):
        from .layout import Layout
        from .placement import preview

        layout = Layout(list(self.c.buildings()))
        pan(self.c, *(coords or layout.center), self.guard)
        self.prepare_build(target)
        if not coords:
            matrix = self.c.camera()
            ghost = self.c.ghost()
            for lot in self.ranked(layout, target):
                pos = self.c.project(matrix, lot.x, lot.z)
                if not pos:
                    continue
                self.guard()
                if preview(self.c, pos, ghost):
                    coords = (lot.x, lot.z)
                    break
            if not coords:
                self.close()
                raise GameError("没有安全地块，请延伸街道")
        self.guard()
        result = self.b.place(*coords, clear=clear)
        placed = result.get("新增") or result.get("升级")
        self.close()
        if not placed:
            raise GameError(
                "地块不可用 "
                + " ".join(result.get("原因", []) or result.get("提示", []))
            )
        return placed[0]

    def district(self, kind, count, x, z, clear=False):
        """Delegate placement only in a 36-unit circle. Never replace an existing lot."""
        from .layout import Layout, distance
        from .placement import preview

        rows = list(self.c.buildings())
        plan = Layout(rows)
        pan(self.c, x, z, self.guard)
        self.prepare_build(kind)
        matrix = self.c.camera()
        occupied = [(xx, zz) for _, _, xx, zz, *_ in rows]
        used = []
        issues = set()
        samples = 0
        try:
            for lot in self.ranked(plan, kind, anchor=(x, z)):
                if len(used) >= count or not self.c.ghost():
                    break
                chosen = lot.x, lot.z
                if distance((x, z), chosen) > 40 or any(
                    distance(chosen, a) < 7 for a in occupied
                ):
                    continue
                pos = self.c.project(matrix, *chosen)
                self.guard()
                if not pos:
                    continue
                if not preview(self.c, pos, self.c.ghost(), clear):
                    if len(issues) < 3 and samples < 10:
                        samples += 1
                        issues.update(self.b.frame().values("SIMPLE_TOOLTIP"))
                    continue
                ghost = self.g.value(self.c.ghost() + 24)
                snap = tuple(self.g.value(ghost + j, "f") for j in (256, 264))
                if distance((x, z), snap) > 36 or any(
                    distance(snap, a) < 7 for a in occupied
                ):
                    continue
                result = self.b.place(*chosen, clear=clear, expected=snap)
                if not result.get("新增"):
                    break
                used.extend(result["新增"])
                occupied.append(snap)
        finally:
            if self.c.ghost():
                self.close()
        if len(used) != count:
            raise GameError(
                f"指定区内已安排{len(used)}/{count}座 {used}，余下可先预览 blueprint {x} {z} {kind} {count - len(used)}。抽样："
                + " ".join(sorted(issues)[:3])
            )

    def upgrade(self, kind, amount):
        """Use one menu visit to upgrade existing dwellings, cold periphery first."""
        from .layout import Layout, distance

        buildings = list(self.c.buildings())
        plan = Layout(buildings)
        eligible = {"Tent", "Bunkhouse"} if kind == "房舍" else {"Tent"}
        houses = [
            (n, (x, z))
            for n, o, x, z, _, _, busy in buildings
            if not busy and self.c.building_type(n, o) in eligible
        ]
        houses.sort(
            key=lambda pair: (plan.warm(pair[1]), -distance(plan.center, pair[1]))
        )
        if len(houses) < amount:
            raise GameError(f"可升级住宅只剩 {len(houses)} 栋")
        pan(self.c, *plan.center, self.guard)
        self.prepare_build(kind)
        done = 0
        try:
            for name, coords in houses:
                if not self.c.ghost():
                    break
                pos = self.c.project(self.c.camera(), *coords)
                if not pos:
                    continue
                from .placement import preview

                if not preview(self.c, pos, self.c.ghost()):
                    continue
                ghost_entity = self.g.value(self.c.ghost() + 24)
                snap = tuple(self.g.value(ghost_entity + i, "f") for i in (256, 264))
                if distance(coords, snap) > 4:
                    continue
                result = self.b.place(*coords)
                if name not in result.get("升级", []):
                    break
                done += 1
                if done == amount:
                    break
        finally:
            if self.c.ghost():
                self.close()
        if done != amount:
            raise GameError(f"已下单 {done}/{amount} 栋，余下住宅需要资源或调整镜头")

    def road(self, points):
        self.city()
        pos = [self.c.project(self.c.camera(), x, z) for x, z in points]
        if not all(pos):
            pan(
                self.c, *((a + b) / 2 for a, b in zip(*points, strict=True)), self.guard
            )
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
        for dx, dy in (
            (0, 0),
            (0, -10),
            (0, 9),
            (-10, 0),
            (10, 0),
            (0, -20),
            (-14, 9),
            (14, 9),
        ):
            pos = self.c.project(self.c.camera(), x, z, y)
            if not pos:
                break
            xy = (pos[0] + dx, pos[1] + dy)
            click(self.g, xy, True, settle=0.05)

            def check():
                self.guard()
                if self.g.value(self.c.system(76) + 0x2298) != obj:
                    raise GameError("预选目标已改变")

            if self.g.value(self.c.system(76) + 0x2298) == obj:
                try:
                    click(self.g, xy, guard=check, settle=0.15)
                except GameError as error:
                    if str(error) != "预选目标已改变":
                        raise
                    continue
                time.sleep(0.38)
                q = self.b.frame()
                if q.mode == "building" and self.c.selected() == obj:
                    return q
                if q.mode == "city" and self.c.selected() == 0:
                    continue
                if (
                    q.mode == "building"
                    and self.c.paused()
                    and not self.signals.guard()
                ):
                    self.close(q)
                    continue
                raise GameError("未选中指定建筑，已停止")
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

    def cook(self, kitchen, item):
        q = self.select(kitchen)
        for entry in q.nodes:
            if entry.name != "BLUEPRINT_ENTRY":
                continue
            click(self.g, entry.center(), True)
            if item not in self.b.frame().values("TOOLTIP", "TITLE_TEXT"):
                continue
            if not entry.flags & 64:
                self.hit(entry)
            self.close()
            return
        raise GameError("当前伙房无此配方")

    def produce(self, factory, item, amount):
        q = self.select(factory)
        for entry in q.nodes:
            if entry.name != "BLUEPRINT_ENTRY":
                continue
            click(self.g, entry.center(), True)
            if item not in self.b.frame().values("TOOLTIP", "TITLE_TEXT"):
                continue
            if not entry.flags & 64:
                self.hit(entry)
            q = self.wait(
                lambda f, ptr=entry.ptr: any(
                    n.ptr == ptr and n.flags & 64 for n in f.nodes
                )
            )
            for _ in range(amount):
                increase = q.named("INCREASE_BUTTON", "BLUEPRINT_ENTRY")
                if (
                    entry.ptr not in {a.ptr for a in increase.lineage()}
                    or not increase.flags & 8
                ):
                    raise GameError("生产队列不可用")
                self.hit(increase)
            self.close()
            return
        raise GameError("工厂尚不能生产" + item)

    def ability(self, name, label=None):
        label = resolve("技能", label)
        q = self.select(name)
        options = {}
        for item in q.buttons:
            if item.name != "ABILITY":
                continue
            click(self.g, item.center(), True, settle=0.46)
            hud = self.b.frame()
            titles = hud.values("TOOLTIP", "TITLE_TEXT")
            if len(titles) != 1:
                continue
            title = titles[0]
            options[title] = {
                "可用": bool(item.flags & 8),
                "说明": hud.values("TOOLTIP", "DESCRIPTION_TEXT"),
            }
            if label and title == label and item.flags & 8:
                self.hit(item)
                after = self.b.frame()
                if after.mode == "building":
                    self.close(after)
                return None
        self.close()
        if label:
            raise GameError("技能不可用或冷却中：" + label)
        return options

    def heat(self, level):
        q = self.select("Generator_000")
        control = q.find(
            f"蒸汽等级{level}" if level else "停止运转", "STEAM_LEVEL_BUTTON"
        )
        if not control.flags & 8:
            raise GameError("蒸汽等级尚未解锁")
        self.hit(control)
        self.close()

    def hub(self, name, mode):
        q = self.select(name)
        try:
            if mode in ("1", "2"):
                node = q.find(mode, "HEAT_LEVEL_BUTTON")
            else:
                node = q.find(
                    {"day": "08:00–18:00", "long": "06:00–20:00", "always": "24h"}[
                        mode
                    ],
                    "BUTTON_RIGOR",
                )
            if not node.flags & 64:
                if not node.flags & 8:
                    raise GameError("枢纽设定不可用，请检查供煤和科技")
                self.hit(node)
        finally:
            self.close()

    def needs(self):
        q = self.city()
        result = []
        for n in q.buttons:
            if n.name != "DANGER_BUTTON":
                continue
            click(self.g, n.center(), True, settle=0.38, guard=self.guard)
            values = self.b.frame().values("SIMPLE_TOOLTIP")
            if values:
                result.extend(values)
        return {"市民": list(dict.fromkeys(result))}

    def overdrive(self, on):
        stress = self.c.stress()
        if on and (stress is None or stress >= 85):
            raise GameError("能量塔压力过高或不可用")
        q = self.select("Generator_000")
        try:
            n = q.named("ABILITY", "OVERDRIVE_ABILITIES")
            click(self.g, n.center(), True)
            title = self.b.frame().values("TOOLTIP", "TITLE_TEXT")
            if len(title) != 1 or title[0] not in (
                "能量塔过载运作开启",
                "能量塔过载运作关闭",
            ):
                raise GameError("无法识别过载状态")
            if title[0].endswith("开启") != on:
                if not n.flags & 8:
                    raise GameError("不能切换过载")
                self.hit(n)
        finally:
            self.close()

    def economy(self, detail=False):
        q = self.open("economy")
        result = {}
        outpost = 0
        try:
            for i, tab in enumerate(("煤", "木", "钢", "食物", "住宿", "医疗")):
                buttons = sorted(
                    [n for n in q.buttons if n.name == "SWITCH_SUBPANEL_BUTTON"],
                    key=lambda n: n.center()[1],
                )
                if i >= len(buttons):
                    break
                if not buttons[i].flags & 64:
                    self.hit(buttons[i])
                    time.sleep(0.25)
                    q = self.b.frame()
                main = [
                    n
                    for n in q.texts
                    if "EXT_ECONOMY_PANEL" in n.path()
                    and n.name
                    in (
                        "INCOME_TEXT",
                        "UPKEEP_TEXT",
                        "COUNT_PER_DAY_TEXT",
                        "DURATION_TEXT",
                    )
                ]
                if main:
                    result[tab] = [clean(n.text) for n in main]
                if detail and tab == "煤":
                    from .policy import check

                    pending = False
                    for node in q.texts:
                        if "EXT_ECONOMY_PANEL" not in node.path():
                            continue
                        if node.name == "PLACE_NAME":
                            check(not pending, "缺少前哨产量")
                            pending = node.text == "前哨队调度站"
                        elif pending and node.name == "CUSTOM_COUNT_TEXT":
                            outpost += int(clean(node.text).replace(",", ""))
                            pending = False
                    check(not pending, "缺少前哨产量")
        finally:
            self.close(q)
        return (result, outpost) if detail else result

    def heater(self, name, on=True):
        q = self.select(name)
        button = q.named("ABILITY", "BOILER_ABILITIES")
        if bool(button.flags & 64) != on:
            if not button.flags & 8:
                raise GameError("加热器不可用")
            self.hit(button)
        self.close()

    def shift(self, name, long=True):
        q = self.select(name)
        node = q.named("TOGGLE_BUTTON_RIGOR")
        if not node.flags & 8:
            raise GameError("当前班次锁定")
        if bool(node.flags & 64) != long:
            self.hit(node)
        self.close()

    def team_site(self, identity):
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
        return q, button

    def explore(self, identity):
        q, _ = self.team_site(identity)
        n = q.named("REVEAL_BUTTON", "EXT_WORLD_MAP_SELECTION_PANEL")
        if not n.flags & 8:
            raise GameError("目前无法探索")
        self.hit(n)
        self.wait(lambda f: f.mode == "event" or "REVEAL_BUTTON" not in f.names, 0.5)

    def outpost(self, target, recall):
        q = self.open("world")
        q = self.locate(q, target)
        self.hit(q.find(target))
        q = self.wait(
            lambda f: target in f.values("EXT_WORLD_MAP_SELECTION_PANEL", "TEXT_NAME"),
            0.56,
        )
        control = q.named(
            "LEAVE_OUTPOST_BUTTON" if recall else "BUILD_OUTPOST_BUTTON",
            "EXT_WORLD_MAP_SELECTION_PANEL",
        )
        if not control.flags & 8:
            raise GameError("前哨队未就绪")
        old = set(self.c.teams())
        self.hit(control)
        if recall:
            after = wait_for(self.c.teams, lambda teams: len(set(teams) - old) == 1)
            self.deploy((set(after) - old).pop(), "我们的城市")
        else:
            self.wait(lambda f: "LEAVE_OUTPOST_BUTTON" in f.names)
            self.close()

    def locate(self, q, target, button=None):
        from .control import drag

        for _ in range(5):
            candidate = one(
                [
                    n
                    for n in q.nodes
                    if n.kind == "UIButton"
                    and any(
                        k in n.path() for k in ("/CITY_SELECTOR/", "/SITE_SELECTOR/")
                    )
                    and target in q.labels.get(n.ptr, [])
                ],
                target,
            )
            x, y = candidate.center()
            if 65 < x < 820 and 90 < y < 620:
                break
            drag(
                self.g,
                (550, 386),
                (
                    550 + max(-300, min(300, 530 - x)),
                    386 + max(-265, min(230, 355 - y)),
                ),
            )
            q = self.b.frame()
            if not q.world or button and not button(q).flags & 64:
                raise GameError("地图已切换")
        else:
            raise GameError("地点仍在视野外")
        return q

    def deploy(self, identity, target):
        q, button = self.team_site(identity)
        labels = {
            v
            for n in q.nodes
            if "/SITE_SELECTOR/" in n.path()
            for v in q.labels.get(n.ptr, [])
        }
        alias = resolve("地点", target)
        if alias != target and alias in labels:
            if target in labels:
                raise GameError(
                    "地图同时存在两个地点，请核对：" + target + "、" + alias
                )
            target = alias
        q = self.locate(q, target, button)
        dest = q.find(target)
        if not any(s in dest.path() for s in ("/SITE_SELECTOR/", "/CITY_SELECTOR/")):
            raise GameError("目的地无效")
        self.hit(dest)
        q = self.wait(
            lambda f: "CONFIRM" in f.names or bool(f.values("SIMPLE_TOOLTIP")), 0.55
        )
        for dx, dy in ((10, -14), (-10, -10), (0, 9)):
            if target in q.values("EXT_WORLD_MAP_SELECTION_PANEL", "TEXT_NAME"):
                break
            if not button(q).flags & 64 or "CONFIRM" not in q.names:
                break
            # Hit boxes overlap on crowded maps. Re-target only the preview;
            # confirmation stays gated by both the team and the displayed name.
            dest = q.find(target)
            x, y = dest.center()
            if not (40 < x < 820 and 90 < y < 635):
                break
            click(self.g, (x + dx, y + dy), guard=self.guard, settle=0.58)
            q = self.b.frame()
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
