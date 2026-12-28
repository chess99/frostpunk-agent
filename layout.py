"""New Home: rank lots in world space, separate spatial yield from legality."""

from dataclasses import dataclass
from math import cos, hypot, radians, sin

HOUSING = {"Tent", "Bunkhouse", "House"}
COLD = {
    "帐篷",
    "工棚",
    "房舍",
    "救护站",
    "医务所",
    "养护所",
    "伙房",
    "温室",
    "工业温室",
    "儿童庇护所",
}
OUTSIDE = {
    "猎人小屋",
    "猎人飞艇",
    "空中猎人",
    "空中猎人小屋",
    "资源储备站",
    "大型资源储备站",
    "灯塔",
    "雪坑",
}
SERVICES = {"祈祷室", "决斗场", "瞭望塔", "治安岗亭", "警卫站", "宣传中心", "教堂"}
WORK = {"工作站", "工厂", "伙房", "温室", "工业温室", "救护站", "医务所"}
JOBS = {
    "EngineersLab",
    "PrefabFactory",
    "FoodProcessing",
    "FoodPlantation",
    "MedicalPost",
    "Sawmill",
    "GatheringPost",
    "CoalMine",
    "Coal Thumper",
    "SteelMine",
}
COVER = {
    "神龛": "SocioTechShrine",
    "祈祷室": "HouseOfPrayer",
    "决斗场": "FightClube",
    "蒸汽枢纽": "SteamHub",
    "瞭望塔": "NeighborhoodWatch",
    "警卫站": "NeighborhoodWatch",
}
RINGS = (19, 31, 43, 55, 67, 79, 91)


def distance(a, b):
    return hypot(a[0] - b[0], a[1] - b[1])


@dataclass(frozen=True)
class Lot:
    x: int
    z: int
    score: float
    coverage: int
    warm: bool


class Layout:
    def __init__(self, rows):
        self.center = next(
            (x, z) for n, _, x, z, *_ in rows if n.startswith("Generator_")
        )
        self.places = [
            (n.split("*")[0], (x, z))
            for n, _, x, z, *_ in rows
            if not n.startswith("Generator_")
        ]
        self.hubs = [a for n, a in self.places if n == "SteamHub"]
        self.resources = [
            a for n, a in self.places if n.startswith(("Materials_", "RES_Pickable"))
        ]

    def warm(self, pos):
        # Proximity is an estimate, not a claim about an active steam network.
        return distance(self.center, pos) <= 24 or any(
            distance(h, pos) <= 22 for h in self.hubs
        )

    def targets(self, kind):
        if kind == "收集站":
            return self.resources
        same = [a for n, a in self.places if n == COVER.get(kind)]
        return [
            a
            for n, a in self.places
            if (
                (n in HOUSING and kind in SERVICES)
                or (n in JOBS and kind == "神龛")
                or (n in JOBS | HOUSING and kind == "蒸汽枢纽" and not self.warm(a))
            )
            and all(distance(a, b) > 23 for b in same)
        ]

    def explain(self, kind, pos):
        def nearby(types, radius):
            return sum(
                n in types and distance(point, pos) <= radius
                for n, point in self.places
            )

        hubs = [point for point in self.hubs if distance(point, pos) <= 22]
        heat = "塔" if distance(self.center, pos) <= 24 else "枢纽" if hubs else "外围"
        coverage = sum(
            distance(pos, p) <= (30 if kind == "收集站" else 23)
            for p in self.targets(kind)
        )
        return {
            "地块": list(pos),
            "热区估计": heat,
            "附近住宅": nearby(HOUSING, 23),
            "附近岗位建筑": nearby(JOBS, 23),
            "新增覆盖估计": coverage,
            "距塔": round(distance(pos, self.center)),
        }

    def rank(self, kind, radii=RINGS, anchor=None, extra=()):
        targets = self.targets(kind)
        result = []
        if anchor is not None:
            radii = range(19, 112, 5)
        probes = {}
        for r in radii:
            spacing = 6 if anchor is not None else 11.85
            step = 360 / max(10, round(2 * 3.14159 * r / spacing))
            for i in range(round(360 / step)):
                angle = radians(92 + i * step)
                x = round(self.center[0] + r * cos(angle))
                z = round(self.center[1] + r * sin(angle))
                xy = (x, z)
                probes.setdefault(xy, r)
        for x, z in extra:
            probes[(x, z)] = distance(self.center, (x, z))
        for xy, r in probes.items():
            x, z = xy
            nearest = min((distance(xy, a) for _, a in self.places), default=13)
            warm = self.warm(xy)
            count = sum(
                distance(xy, a) <= (30 if kind == "收集站" else 23) for a in targets
            )
            # Higher scores are better. Preserve the central residential belt.
            score = -abs(nearest - 12) * 0.55 - max(0, 10 - nearest) * 7 - r * 0.13
            if kind in COLD:
                score += 42 * warm
                if kind in ("帐篷", "工棚", "房舍", "救护站"):
                    score += 18 * (r <= 23)
                else:
                    score -= 25 * (r <= 23)
            elif kind in OUTSIDE:
                score -= 65 * warm + abs(r - 44) * 0.25
            elif r <= 23:
                score -= 32
            if kind in ("帐篷", "房舍", "工棚"):
                score += 3 * sum(
                    n in HOUSING and distance(a, xy) < 23 for n, a in self.places
                )
            if kind in WORK:
                score += 4 * sum(
                    n in JOBS and distance(a, xy) < 23 for n, a in self.places
                )
            if kind in SERVICES or kind in ("收集站", "神龛", "蒸汽枢纽"):
                score += 26 * count
            if anchor:
                score -= distance(xy, anchor) * 4
            result.append(Lot(x, z, score, count, warm))
        return sorted(result, key=lambda x: -x.score)
