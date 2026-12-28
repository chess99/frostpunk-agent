"""Pause-only construction surveys. Proposed lots never grant permission to clear."""

import hashlib
import json
import re
from collections import Counter
from html import escape
from pathlib import Path

from actions import resolve
from layout import HOUSING, Layout, distance
from memory import GameError
from placement import pan, preview
from policy import check
from streets import approach, nearest, network, streetside
from turn import Turn

FOLDER = Path(__file__).resolve().parent / ".local" / "plans"


def cost(text):
    prices = {}
    for item in text.replace("|_|", "").split(","):
        hit = re.fullmatch(r"\s*(\d+)\s*(木材|钢材|蒸汽核心)\s*", item)
        if not hit:
            return None
        prices[{"木材": "木", "钢材": "钢", "蒸汽核心": "芯"}[hit[2]]] = int(hit[1])
    return prices


def identifier(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()[:16]


def signature(city, scene, roads):
    return identifier(
        [
            scene,
            roads,
            sorted(
                (n, city.building_type(n, o), x, z, w)
                for n, o, x, z, _, _, w in city.buildings()
            ),
        ]
    )


def snap(city):
    pointer = city.g.value(city.ghost() + 24)
    return [round(city.g.value(pointer + i, "f"), 2) for i in (256, 264)]


def spec(args):
    check(
        len(args) >= 4 and all(abs(int(k)) <= 400 for k in args[:2]),
        "blueprint x z 建筑 数量 [建筑 数量] [留空 x z 半径]",
    )
    center = tuple(map(int, args[:2]))
    orders = []
    reserve = []
    rest = args[2:]
    while rest:
        if rest[0] == "留空":
            check(
                len(rest) >= 4
                and all(abs(int(k)) <= 400 for k in rest[1:4])
                and 1 <= int(rest[3]) <= 100
            )
            reserve.append(tuple(map(int, rest[1:4])))
            rest = rest[4:]
        else:
            check(len(rest) >= 2 and 1 <= int(rest[1]) <= 12)
            orders.append((resolve("建筑", rest[0]), int(rest[1])))
            rest = rest[2:]
    check(1 <= sum(n for _, n in orders) <= 12, "单次预览 1–12 栋")
    return center, orders, reserve


def free(point, occupied, reserve, margin):
    return all(distance(point, a) >= margin for a in occupied) and all(
        distance(point, a) > a[2] for a in reserve
    )


def quote_summary(slots, missing, prices):
    total = Counter()
    for item in slots:
        total.update(prices[item["建筑"]] or {})
    planned = total.copy()
    for kind, count in missing.items():
        for k, v in (prices[kind] or {}).items():
            planned[k] += count * v
    return {"预选造价": dict(total), "已知总价": dict(planned)}


def candidates(layout, roads, center, kind):
    """Probe next to streets first; retain the old radial search as fallback."""
    sides = streetside(roads, center, 36, kind == "蒸汽枢纽")
    points = [
        (a.x, a.z)
        for a in layout.rank(kind, anchor=center)
        if distance((a.x, a.z), center) <= 39
    ]
    if kind in (
        "煤矿",
        "蒸汽煤矿",
        "高级煤矿",
        "钢厂",
        "蒸汽钢厂",
        "高级制钢厂",
        "冰墙钻机",
        "蒸汽冰墙钻机",
    ):
        # Large fixed deposits snap inwards from the rim.
        sides = sorted(set(sides + points), key=lambda p: distance(p, center))
    return list(dict.fromkeys(sides + points))


def survey(nav, roads, center, orders, reserve):
    city = nav.c
    rows = list(city.buildings())
    occupied = [(x, z) for _, _, x, z, *_ in rows]
    layout = Layout(rows)
    slots = []
    rejected = Counter()
    prices = {}
    missing = Counter()
    for kind, count in orders:
        nav.city()
        pan(city, *center, nav.guard)
        tooltip = nav.prepare_build(kind, quote=True)
        prices[kind] = cost(tooltip)
        ghost = city.ghost()
        try:
            probes = 0
            for point in candidates(layout, roads, center, kind):
                if count == 0 or probes >= 90:
                    break
                if not free(point, occupied, reserve, 3):
                    continue
                pos = city.project(city.camera(), *point)
                if not pos:
                    continue
                nav.guard()
                probes += 1
                if not preview(city, pos, ghost):
                    if probes <= 10:
                        tips = nav.b.frame().values("SIMPLE_TOOLTIP")
                        rejected.update(tips or ["预览无效或未稳定"])
                    continue
                xy = snap(city)
                if distance(xy, center) > 36 or not free(xy, occupied, reserve, 7):
                    continue
                if not free(
                    xy, [a["落点"] for a in slots], [], 13 if kind != "蒸汽枢纽" else 7
                ):
                    continue
                slots.append(
                    {
                        "建筑": kind,
                        "指向": list(point),
                        "落点": xy,
                        "临近路网": round(distance(xy, nearest(roads, xy)), 1),
                        "覆盖估计": layout.explain(kind, xy)["新增覆盖估计"],
                    }
                )
                occupied.append(xy)
                count -= 1
            if count:
                missing[kind] += count
        finally:
            if city.ghost() == ghost and city.paused():
                nav.close()
    return {
        "地块": slots,
        "缺位": dict(missing),
        "单价": prices,
        **quote_summary(slots, missing, prices),
        "预览警告抽样": dict(rejected.most_common(4)),
    }


def apply(bridge, token):
    check(re.fullmatch("[0-9a-f]{16}", token), "无效方案编号")
    plan = json.loads((FOLDER / f"{token}.json").read_text(encoding="utf8"))
    check(
        identifier(plan) == token and not plan["缺位"] and plan["地块"],
        "方案缺位或已改变，请重新预览",
    )
    turn = Turn(bridge)
    city = turn.c
    nav = turn.nav
    nav.city()
    check(
        signature(city, turn.key, network(city)) == plan["场景"],
        "城市或路网已变化，请重新预览",
    )
    check(all(plan["单价"].values()), "未完整读到造价，请逐块确认")
    stock = city.resources()
    check(all(stock[k] >= v for k, v in plan["已知总价"].items()), "总预算不足")
    done = []
    for i, item in enumerate(plan["地块"]):
        try:
            nav.city()
            pan(city, *item["指向"], nav.guard)
            kind = item["建筑"]
            price = cost(nav.prepare_build(kind, quote=True))
            try:
                check(price == plan["单价"][kind], "造价已变化")
                result = bridge.place(*item["指向"], expected=item["落点"])
                check(len(result.get("新增", [])) == 1, "未确认单栋新增，请核对现场")
                done.extend(result["新增"])
            finally:
                if city.ghost() and city.paused() and not nav.signals.guard():
                    nav.close()
        except (GameError, OSError) as exc:
            raise GameError(
                f"方案已确认{len(done)}座 {done}，第{i + 1}处停止：{exc}。核对后重做剩余预览"
            ) from exc
    return {"新增": done}


def run(bridge, cmd):
    op, *args = cmd.split()
    if op == "construct":
        check(len(args) == 1)
        return apply(bridge, args[0])
    city = bridge.city
    if op == "blueprint":
        center, orders, reserve = spec(args)
        turn = Turn(bridge)
        turn.nav.city()
    else:
        check(len(args) in (0, 2), "map [x z]")
        center = tuple(map(int, args)) if args else None
        reserve = []
    roads = network(city)
    rows = list(city.buildings())
    tower = Layout(rows).center
    packet = {"路段": len(roads), "断路": city.isolated()}
    if center:
        packet["接路参考"] = approach(roads, tower, center)
    FOLDER.mkdir(parents=True, exist_ok=True)
    name = "city"
    slots = []
    if op == "blueprint":
        sig = signature(city, turn.key, roads)
        data = survey(turn.nav, roads, center, orders, reserve)
        turn.nav.guard()
        check(signature(city, turn.key, network(city)) == sig, "城市变化，请重新预览")
        slots = data["地块"]
        data.update(场景=sig, 中心=center, 留空=reserve)
        name = identifier(data)
        (FOLDER / f"{name}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8"
        )
        packet.update({k: v for k, v in data.items() if k != "场景"})
        stock = city.resources()
        packet["缺料"] = {
            k: v - stock[k] for k, v in data["已知总价"].items() if v > stock[k]
        }
        if not data["缺位"] and not packet["缺料"] and all(data["单价"].values()):
            packet["可提交"] = "construct " + name
    path = FOLDER / f"{name}.svg"
    draw(path, city, roads, rows, slots, reserve, center)
    packet["地图"] = str(path)
    return packet


def draw(path, city, roads, rows, slots, reserve, center):
    """World coordinates with north at negative z. Every feature gets a tooltip."""
    from math import floor

    x, z = Layout(rows).center
    left, top = x - 146, z - 146
    height = 308 + 10 * ((len(slots) + 3) // 4)
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{left:.2f} {top:.2f} 292 {height}" width="1460" height="{height * 5}" style="background:#0b1926;font-family:Microsoft YaHei,sans-serif">',
        f'<rect x="{left:.2f}" y="{top:.2f}" width="292" height="{height}" fill="#0b1926"/>',
        "<style>text{fill:#deedf2;font-size:3px}circle:hover{stroke:white;stroke-width:1}</style>",
    ]

    def dot(p, r, fill, title, style=""):
        svg.append(
            f'<circle cx="{p[0]:.2f}" cy="{p[1]:.2f}" r="{r:.2f}" fill="{fill}" {style}><title>{escape(title)}</title></circle>'
        )

    def label(a, b, text):
        svg.append(f'<text x="{a:.2f}" y="{b:.2f}">{escape(text)}</text>')

    for i in range(floor((left + 6) / 25) * 25 + 25, int(left + 286), 25):
        svg.append(
            f'<path d="M{i} {top + 9}v275" stroke="#223746" stroke-width=".22"/>'
        )
        label(i - 2, top + 7, str(i))
    for j in range(floor(top / 25) * 25 + 25, int(top + 292), 25):
        svg.append(
            f'<path d="M{left + 9} {j}h275" stroke="#223746" stroke-width=".22"/>'
        )
        label(left + 2, j + 1, str(j))
    for n, o, a in city.entities(150):
        r = city.g.value(a + 48, "f")
        if 0 < r < 500:
            dot(
                (city.g.value(o + 256, "f"), city.g.value(o + 264, "f")),
                r,
                "#de974c",
                n + " 热区",
                'fill-opacity=".16" stroke="#d7aa65" stroke-width=".24"',
            )
    for line in roads:
        points = " ".join(f"{px:.1f},{pz:.1f}" for px, pz in line)
        svg.append(
            f'<polyline points="{points}" stroke="#93afba" stroke-width=".85" fill="none"/>'
        )
    for n, k, num, a, b in city.deposits():
        dot((a, b), 3.2, "#79ce91", f"{n} {k} {num} · {a},{b}")
        label(a + 3.6, b + 1, k)
    isolated = set(city.isolated())
    for n, o, a, b, _, _, w in rows:
        kind = city.building_type(n, o)
        if n.startswith(("RES_", "Materials_")):
            continue
        fill = (
            "#fc6554" if n in isolated else "#85d9e9" if kind in HOUSING else "#ebedf5"
        )
        if n.startswith(("Generator_", "SteamHub")):
            fill = "#f6b550"
        dot(
            (a, b),
            2.4,
            fill,
            f"{n} · {kind} · {a:.0f},{b:.0f}" + (" 施工" if w else ""),
            'fill-opacity=".55"' if w else "",
        )
    if center:
        dot(
            center,
            36,
            "none",
            "36 单位范围",
            'stroke="#cbb1ff" stroke-width=".5" stroke-dasharray="2 1"',
        )
    for a, b, r in reserve:
        dot(
            (a, b),
            r,
            "#402736",
            "预留",
            'fill-opacity=".4" stroke="#f294ae" stroke-width=".5"',
        )
    for i, s in enumerate(slots, 1):
        a, b = s["落点"]
        dot(
            (a, b),
            4,
            "#7847bb",
            s["建筑"] + f" {a},{b}",
            'stroke="#ede1ff" stroke-width=".5"',
        )
        label(a - 1.2, b + 1, str(i))
        label(
            left + 8 + (i - 1) % 4 * 69,
            top + 311 + 10 * ((i - 1) // 4),
            f"{i}  {s['建筑']}   {a:.0f}, {b:.0f}",
        )
    label(
        left + 8,
        top + 290,
        "城市规划     横轴 X    纵轴 Z     圆点表示中心位置，悬停查看编号与坐标",
    )
    for i, (name, col) in enumerate(
        zip(
            ("住宅", "设施", "热源", "资源", "断路", "拟建", "预留"),
            (
                "#85d9e9",
                "#ebedf5",
                "#f6b550",
                "#79ce91",
                "#fc6554",
                "#7847bb",
                "#f294ae",
            ),
            strict=True,
        )
    ):
        a = left + 10 + i * 38
        dot((a, top + 300), 2, col, name)
        label(a + 4, top + 301, name)
    path.write_text("".join(svg) + "</svg>", encoding="utf8")
