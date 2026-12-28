"""Show alternatives while keeping irreversible choices with the player."""

from .actions import NAMES, LawMismatch, Navigator, resolve
from .layout import HOUSING, Layout, distance
from .policy import check
from .research import catalog
from .streets import network, streetside


def coverage(positions, homes, count, radius):
    """Greedy geometric upper-level sketch. No claim that a site can be bought."""
    remaining = set(homes)
    result = []
    for _ in range(count):
        if not remaining or not positions:
            break
        point = max(
            positions, key=lambda p: sum(distance(p, h) <= radius for h in remaining)
        )
        hit = {h for h in remaining if distance(point, h) <= radius}
        if not hit:
            break
        remaining -= hit
        result.append({"中心": point, "新增住宅": len(hit)})
    return result


def routes(city):
    rows = list(city.buildings())
    homes = [
        (x, z)
        for n, o, x, z, _, _, work in rows
        if not work and city.building_type(n, o) in HOUSING
    ]
    roads = network(city)
    points = [
        p
        for p in streetside(roads, Layout(rows).center, 135)
        if all(distance(p, (x, z)) >= 8 for _, _, x, z, *_ in rows)
    ]
    adopted = set(city.adopted(True))
    branches = {}
    for title, key, first, building, example in (
        (
            "秩序",
            "Order",
            "Neighborhood watch",
            "瞭望塔",
            "第二局建两座并配员，随后升级警卫站，用巡逻队提升希望。巡逻每次10份口粮。",
        ),
        (
            "信仰",
            "Faith",
            "House of Prayer",
            "祈祷室",
            "首局用祈祷室、神龛和圣殿恢复希望，拒绝公开忏悔。",
        ),
    ):
        laws = [n for n, _, _ in city.policy(True) if n.startswith("[" + key)]
        branches[title] = {
            "起始设施": building,
            "已选": first in adopted,
            "法典条目": laws,
            "战例": example,
        }
    return {
        "已建住宅": len(homes),
        "两处服务点示例": coverage(points, homes, 2, 23),
        "估计口径": "两路线共用距中心23的几何估算，未验证建筑尺寸、真实服务半径与可建性。条目为本局定义，不表示已解锁。",
        "路线": branches,
    }


def compare(bridge, args):
    if args == ["names"]:
        return NAMES
    if args == ["compare", "routes"]:
        return routes(bridge.city)
    check(
        4 <= len(args) <= 8 and args[1] in ("law", "research"),
        "compare law 或 compare research 后跟 2–6 个名称",
    )
    if args[1] == "research":
        records = catalog(bridge.city)
        return {name: records.get(resolve("科技", name), "未识别") for name in args[2:]}
    nav = Navigator(bridge)
    nav.city()
    result = {}
    for name in args[2:]:
        try:
            result[name] = nav.law(name, commit=False)
        except LawMismatch as exc:
            result[name] = {"未确认": str(exc)}
    return result
