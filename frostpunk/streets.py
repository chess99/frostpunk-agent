"""Read the radial street network. Returns geometry only, never process addresses."""

import itertools
import math
from struct import iter_unpack, unpack

from .layout import distance
from .memory import GameError


def network(city):
    g = city.g
    roots = list(city.entities(189))
    if (
        len(roots) != 1
        or g.classname(roots[0][2]) != "FrostpunkRadialStreetNetComponent"
    ):
        raise GameError("没有可验证的环形路网")
    net = roots[0][2]
    cx, _, cz = unpack("<3f", g.require(net + 80, 12))

    def pointers(addr, limit):
        ptr, n = unpack("<QI", g.require(addr, 12))
        if n > limit:
            raise GameError("街道数组异常")
        return [v[0] for v in iter_unpack("<Q", g.require(ptr, n * 8))] if n else []

    nodes = {}
    edges = set()
    for index, ring in enumerate(pointers(net + 96, 100)):
        for node in pointers(ring, 512):
            angle, i, r, x, z, *links = unpack(
                "<fIf12x f4x f4x 4Q", g.require(node + 8, 72)
            )
            if (
                i != index
                or not 0 < r < 500
                or not math.isfinite(angle)
                or not abs(distance((cx, cz), (x, z)) - r) < 0.2
            ):
                raise GameError("街道节点未通过几何校验")
            nodes[node] = (x, z)
            edges.update(v for v in links if v)
    result = []
    for link in sorted(edges):
        kind = g.classname(link)
        a, b = unpack("<QQ", g.require(link + 32, 16))
        if (
            a not in nodes
            or b not in nodes
            or kind
            not in (
                "FrostpunkRadialStreetNetSegment",
                "FrostpunkRadialStreetNetArcSegment",
            )
        ):
            raise GameError("街道连接已变化")
        result.append(
            segment((cx, cz), nodes[a], nodes[b], kind.endswith("ArcSegment"))
        )
    if not result:
        raise GameError("路网为空")
    return sorted(result)


def segment(center, a, b, arc):
    """Densify the actual positive-angle arc, including wraparound at zero."""
    length = distance(a, b)
    if arc:
        x, z = center
        start, end = (math.atan2(p[1] - z, p[0] - x) for p in (a, b))
        span = (end - start) % math.tau
        r = distance(center, a)
        length = r * span
    steps = max(1, math.ceil(length / 4))
    pts = [a]
    for j in range(1, steps):
        f = j / steps
        if arc:
            angle = start + span * f
            pts.append((x + r * math.cos(angle), z + r * math.sin(angle)))
        else:
            pts.append((a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])))
    return pts + [b]


def streetside(roads, anchor, radius, hub=False):
    """Cursor probes on either side of each street, ordered by distance to the district."""
    result = set()
    for path in roads:
        for a, b in itertools.pairwise(path):
            length = distance(a, b)
            if length < 0.1:
                continue
            for d in [0] if hub else [6, -6, 10, -10, 14, -14]:
                p = (
                    round(a[0] + d * (a[1] - b[1]) / length),
                    round(a[1] + d * (b[0] - a[0]) / length),
                )
                if distance(p, anchor) <= radius:
                    result.add(p)
    return sorted(result, key=lambda p: (distance(p, anchor), p))


def nearest(roads, point):
    return min((p for path in roads for p in path), key=lambda p: distance(p, point))


def approach(roads, center, point):
    """Compare a radial extension to an arc. Leave final legality to game previews."""
    x, z = center
    r = distance(point, center)
    angle = math.atan2(point[1] - z, point[0] - x)
    paths = []
    for path in roads:
        for a in path:
            base = distance(center, a)
            start = math.atan2(a[1] - z, a[0] - x)
            span = math.remainder(angle - start, math.tau)
            if abs(span) > 1.4:
                continue
            for arc_first in (True, False):
                radius = base if arc_first else r
                bearing = angle if arc_first else start
                corner = (
                    x + radius * math.cos(bearing),
                    z + radius * math.sin(bearing),
                )
                route = [a, corner, point]
                cost = abs(base - r) + radius * abs(span)
                paths.append((cost, route))
    out = []
    for cost, route in sorted(paths):
        if any(distance(route[0], item["起点"]) < 16 for item in out):
            continue
        pts = [tuple(map(round, p)) for p in route]
        if distance(pts[0], pts[1]) < 2 or distance(pts[1], pts[2]) < 2:
            pts.pop(1)
        orders = [
            f"road {a[0]} {a[1]} {b[0]} {b[1]}"
            for a, b in itertools.pairwise(pts)
            if distance(a, b) >= 2
        ]
        out.append({"起点": pts[0], "估计长度": round(cost, 1), "建议路段": orders})
        if len(out) == 2:
            break
    return out
