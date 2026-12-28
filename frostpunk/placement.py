"""World-space placement and camera controls. Input stays inside the game."""

from math import cos, hypot, radians, sin
from struct import unpack
from time import monotonic, sleep

from .control import click, key
from .memory import GameError


def pan(city, x, z, guard):
    for _ in range(10):
        guard()
        matrix = city.camera()
        pos = city.screen(matrix, x, z)
        if pos is None:
            # Off-axis camera can put the opposite crater rim behind the near
            # plane. Use the direction in view space before dividing by depth.
            right = x * matrix[0] + z * matrix[8] + matrix[12]
            up = x * matrix[1] + z * matrix[9] + matrix[13]
            pos = (640 + right * 6, 360 - up * 6)
        dx, dy = pos[0] - 640, pos[1] - 360
        if abs(dx) < 180 and abs(dy) < 135:
            return
        if abs(dx) > abs(dy):
            code = 68 if dx > 0 else 65
        else:
            code = 83 if dy > 0 else 87
        key(city.g, code, min(0.32, max(0.05, max(abs(dx), abs(dy)) / 1400)), 0.18)
    if not city.project(city.camera(), x, z):
        raise GameError("镜头未能到达目标")


def preview(city, pos, ghost, clear=False):
    if not ghost or city.ghost() != ghost:
        raise GameError("放置模式已变更")
    obj = city.g.value(ghost + 24)

    def location():
        x, _, z = unpack("<fff", city.g.require(obj + 256, 12))
        return x, z

    before = location()
    click(city.g, pos, True, settle=0)
    deadline = monotonic() + 0.24
    while True:
        coords = location()
        screen = city.screen(city.camera(), *coords)
        # Snap distance varies with footprint. Never accept the previous green tile
        # if the preview is still far from the requested cursor.
        if (
            screen
            and hypot(screen[0] - pos[0], screen[1] - pos[1]) < 70
            and (coords != before or monotonic() >= deadline - 0.15)
        ):
            sleep(0.022)
            if coords == location() and city.ghost() == ghost:
                return city.placement(clear) == 0
        if monotonic() >= deadline:
            return False
        sleep(0.013)


def candidates(city, radii):
    rows = list(city.buildings())
    center = next(
        ((x, z) for n, _, x, z, *_ in rows if n.startswith("Generator_")), None
    )
    if not center:
        raise GameError("未找到能量塔")
    matrix = city.camera()
    sites = []
    for radius in radii:
        for angle in range(0, 360, 20):
            x = round(center[0] + radius * cos(radians(angle)))
            z = round(center[1] + radius * sin(radians(angle)))
            pos = city.project(matrix, x, z)
            if not pos:
                continue
            dist = min(hypot(x - xx, z - zz) for _, _, xx, zz, *_ in rows)
            # Prefer proximity to the generator and existing development,
            # but penalise occupied centres and isolated locations.
            score = abs(dist - 13) + radius * 0.09 + max(0, 9 - dist) * 4
            sites.append((score, x, z, pos))
    return sorted(sites)


def search(city, radii, limit=1, guard=None):
    ghost = city.ghost()
    result = []
    for _, x, z, pos in candidates(city, radii):
        if guard:
            guard()
        if preview(city, pos, ghost):
            result.append([x, z])
            if len(result) == limit:
                break
    return result
