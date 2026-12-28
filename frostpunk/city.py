"""Read the running simulation. IDs use the game's entity names."""

from collections import Counter
from math import isfinite
from struct import unpack

from .memory import ClientIssue, GameError

MATERIALS = {
    "Coal": "煤",
    "Wood": "木",
    "Steel": "钢",
    "Steam Cores": "芯",
    "Raw Food": "生食",
    "Food Rations": "餐",
    "Augmentation parts": "义肢",
}


class City:
    def __init__(self, game):
        self.g = game
        self.num = game.num
        self.system = game.system
        self.time = self.system(4)
        self.materials = {}
        self.capacity = {}
        if not self.time or not self.system(63):
            raise ClientIssue(
                "city_unavailable", "未读到城市状态，请确认已进入城市且读档完成"
            )

    def paused(self):
        data = self.g.read(self.time + 224, 1)
        if data not in (b"\x00", b"\x01"):
            raise GameError("时间状态不可用")
        return bool(data[0])

    def resources(self):
        items = {}
        ptr, count = unpack("<QI", self.g.require(self.system(63) + 0x2240, 12))
        if not 1 <= count <= 64:
            raise GameError("资源表暂不可用")
        rows = self.g.require(ptr, 112 * count)
        for i in range(0, len(rows), 112):
            obj, amount, capacity = unpack("<Qii", rows[i : i + 16])
            if obj not in self.materials:
                name = self.g.name(obj)
                if name:
                    self.materials[obj] = name
            name = self.materials.get(obj)
            if name in MATERIALS:
                items[MATERIALS[name]] = amount
                self.capacity[MATERIALS[name]] = capacity
        if not {"煤", "木", "钢", "芯", "生食", "餐"} <= items.keys():
            raise GameError("资源表暂不可用")
        return items

    def deposits(self, trees=False):
        """Match source template GUIDs to the current economy definitions."""
        self.resources()
        kinds = {
            self.g.require(o + 8, 16): MATERIALS[name]
            for o, name in self.materials.items()
            if name in MATERIALS
        }
        for n, o, a in self.entities(184):
            if n.startswith("RES_Wood_") and not trees:
                continue
            kind = kinds.get(self.g.read(self.num(a + 32) + 40, 16))
            if not kind:
                continue
            x, _, z = unpack("<3f", self.g.require(o + 256, 12))
            yield n, kind, self.g.value(a + 88, "i"), round(x), round(z)

    def incoming(self):
        """Only count cargo currently on its way. Do not credit future supplies."""
        self.resources()
        defs = {
            self.g.require(k + 8, 16): MATERIALS.get(v, v)
            for k, v in self.materials.items()
        }
        scale = self.g.value(self.g.base + 0x2B95B80, "I") * 2**31
        now = self.g.value(self.time + 176)
        moving = dict(self.components(72))
        result = []
        for o, transport in self.components(107):
            if o not in moving:
                continue
            end = self.g.value(moving[o] + 88)
            eta = (
                round((end - now) / scale, 1) if 0 < end - now < scale * 2400 else None
            )
            cargo = {}
            for a in self.g.array(transport + 48, 20, 16):
                guid, count = unpack("<16si", self.g.require(a, 20))
                cargo[defs.get(guid, "物资")] = count
            if cargo:
                result.append(
                    {"剩余时": eta, "运输": cargo}
                    if eta is not None
                    else {"未在途": cargo, "状态": "未确认卸货，请检查仓容"}
                )
        return result

    def forecast(self):
        """Expose only the forecast window shown to the player in A New Home."""
        units = self.g.value(self.g.base + 0x2B95B80, "I") * 2**31
        if not units:
            return []
        now = self.g.value(self.time + 176) / units
        result = []
        for cell in self.g.array(self.system(14) + 0x118, 16, 128):
            date = self.g.value(cell) / units
            if now < date < (int(now // 24) + 6) * 24:
                weather = self.g.value(cell + 8)
                degrees = -20 + 10 * self.g.value(weather + 84, "i")
                if -200 <= degrees <= 0:
                    result.append(
                        f"D{int(date // 24) + 1} {int(date % 24):02}时 {degrees}°C"
                    )
        return result

    def stress(self):
        generator = next(self.components(143), None)
        if not generator:
            return None
        ratio = self.g.value(generator[1] + 0x148, "f")
        if not 0 <= ratio <= 1.001:
            return None
        return round(100 * ratio, 1)

    def heating(self):
        """Live heat-zone membership; separate from insulation and local heaters."""
        from .layout import HOUSING

        zones = {o: a for o, a in self.components(151)}
        emitters = []
        for name, obj, source in self.entities(150):
            radius = self.g.value(source + 48, "f")
            if not isfinite(radius) or not 0 <= radius < 500:
                raise GameError("热区半径不可用")
            emitters.append(
                (
                    name,
                    self.g.value(obj + 256, "f"),
                    self.g.value(obj + 264, "f"),
                    radius,
                )
            )
        cold = []
        warm = 0
        outside = []
        for name, obj, x, z, _, jobs, work in self.buildings():
            if obj not in zones or work:
                continue
            active = self.g.value(zones[obj] + 49, "B")
            if active not in (0, 1):
                raise GameError("热区标志异常")
            if self.building_type(name, obj) in HOUSING:
                if active:
                    warm += 1
                else:
                    cold.append(f"{name} {x:.0f},{z:.0f}")
            elif (
                not active
                and jobs is not None
                and not name.startswith(("RES_", "HuntersHut", "Materials_"))
            ):
                outside.append(f"{name} {x:.0f},{z:.0f}")
        return {
            "热源": [f"{n} {x:.0f},{z:.0f} r{r:g}" for n, x, z, r in emitters],
            "入区住宅": warm,
            "区外住宅": cold,
            "区外工作场所": outside,
        }

    def isolated(self):
        # Byte 0x32 distinguishes a route to the generator from a local street.
        works = {o for o, _ in self.components(141)}
        return [
            name
            for name, o, a in self.entities(192)
            if o not in works and not self.g.value(a + 50, "B")
        ]

    def policy(self, law=False):
        table = self.system(34) + 216 if law else self.system(65) + 0x2248
        stride = 24 if law else 16
        for a in self.g.array(table, stride):
            obj = self.num(a)
            yield self.g.name(obj + 24), self.num(a + stride - 8, "I"), obj

    def adopted(self, law=False):
        return [
            name.split("]")[-1].strip() if law else name
            for name, state, _ in self.policy(law)
            if state == 2
        ]

    def research(self):
        sys = self.system(65)
        active, progress = unpack("<Q8xf", self.g.require(sys + 0x2260, 20))
        if active:
            name = self.g.name(active + 24)
            if not name or not 0 <= progress <= 1.01:
                raise GameError("研究状态不可用")
            return f"{name} {int(progress * 100)}%"
        return "空闲"

    def entities(self, index):
        for obj, component in self.components(index):
            yield self.g.name(obj + 72), obj, component

    def components(self, index):
        from struct import iter_unpack

        table, n = unpack("<QI", self.g.require(self.system(index) + 0x2078, 12))
        if n > 8192:
            raise GameError("实体表异常")
        if n:
            yield from iter_unpack("<QQ", self.g.require(table, n * 16))

    def teams(self):
        return [name for name, _, _ in self.entities(104)]

    def selected(self):
        t = self.system(76) + 0x2250
        return self.num(self.num(t)) if self.num(t + 8, "I") == 1 else 0

    def ghost(self):
        for _, _, comp in self.entities(140):
            if self.g.classname(comp) == "FrostpunkBuildingGhostComponent":
                return comp
        return None

    def placement(self, clear=False):
        c = self.ghost()
        if not c:
            raise GameError("未进入建筑放置模式")
        data = self.g.read(c + 48, 44)
        if not data:
            raise GameError("预览已失效")
        if (
            data[0] == 1
            and unpack("<I", data[16:20])[0] == 0
            and 1 <= unpack("<I", data[40:44])[0] <= 4
        ):
            allowed = {"@Errors/Streets/AdjacentNormalStreetNotConstructed"}
            if clear:
                allowed.add("@Errors/Buildings/PlacementWillDestroyResourceSource")
            warnings = [
                self.g.name(unpack("<Q", data[32:40])[0] + i * 8)
                for i in range(data[40])
            ]
            if all(w in allowed for w in warnings):
                return 0
        return max(data[0], 2 if data[16] else 0, 1 if data[40] else 0)

    def camera(self):
        addr = self.num(self.system(8) + 168)
        data = self.g.read(addr + 528, 64)
        if not data:
            raise GameError("相机不可用")
        return unpack("<16f", data)

    @staticmethod
    def screen(matrix, x, z, y=0):
        v = (x, y, z, 1)
        a, b, w = [sum(v[k] * matrix[k * 4 + j] for k in range(4)) for j in (0, 1, 3)]
        if w <= 0 or not all(map(isfinite, (a, b, w))):
            return None
        px, py = round(640 * (1 + a / w)), round(360 * (1 - b / w))
        return px, py

    @staticmethod
    def project(matrix, x, z, y=0):
        screen = City.screen(matrix, x, z, y)
        if screen is None:
            return None
        px, py = screen
        if 45 < px < 1220 and 88 < py < 610 and not (px < 285 and py > 380):
            return px, py
        return None

    def buildings(self):
        rows = {o: name for name, o, _ in self.entities(139)}
        jobs = {o for _, o, _ in self.entities(124)}
        construction = {o for _, o, _ in self.entities(141)}
        workers = {}
        for name, obj, c in self.entities(125):
            if obj in jobs:
                rows.setdefault(obj, name)
                workers[obj] = self.num(c + 64, "I")
        for obj, name in rows.items():
            data = self.g.read(obj + 256, 12)
            if name and data:
                x, y, z = unpack("<3f", data)
                yield name, obj, x, z, y, workers.get(obj), obj in construction

    def building_type(self, name, entity):
        # The entity name survives an upgrade; the template is replaced.
        path = self.g.name(self.num(entity + 40) + 32)
        return path.rsplit("/", 1)[-1] if "/Buildings/" in path else name.split("*")[0]

    def list_buildings(self, query):
        buildings = list(self.buildings())
        types = {n: self.building_type(n, o) for n, o, *_ in buildings}
        if not query:
            return dict(Counter(types.values()))
        matrix = self.camera()
        return [
            f"{n} {x:.0f},{z:.0f}"
            + (f" →{types[n]}" if types[n] != n.split("*")[0] else "")
            + (f" 在岗{count}" if count is not None else "")
            + (" 施工" if work else "")
            + ("" if self.project(matrix, x, z, y) else " 屏外或遮挡")
            for n, _, x, z, y, count, work in buildings
            if query.lower() in n.lower()
            or query.lower() in types[n].lower()
            or query == "*"
            or query == "施工"
            and work
            or query in ("空岗", "未在岗")
            and count == 0
        ]

    def staff_count(self, entity):
        for _, obj, c in self.entities(125):
            if obj == entity:
                return self.num(c + 64, "I")
        raise GameError("所选建筑无劳动力数据")
