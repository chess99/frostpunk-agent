from struct import pack
from unittest import TestCase
from unittest.mock import Mock

from frostpunk.city import City
from frostpunk.memory import GameError
from frostpunk.policy import parse
from frostpunk.research import options


class EconomyTests(TestCase):
    def test_read_definitions(self):
        g = Mock()
        city = Mock(g=g, materials={3000: "Wood"})
        city.resources.return_value = {"木": 3}
        city.policy.return_value = [
            ("F 2_MedPost Upgrade", 0, 1000),
            ("F 3_Steam healthcare", 0, 2000),
        ]
        names = {
            1104: "@Technologies/MedPostUpgrade/Name",
            2104: "@Technologies/SteamHealthcare/Name",
        }
        g.name.side_effect = names.__getitem__
        table = {
            1032: b"a" * 16,
            2032: b"b" * 16,
            3008: b"w" * 16,
            4048: b"a" * 16,
            5100: pack("<16si", b"w" * 16, 30),
        }
        g.require.side_effect = lambda addr, size: table[addr]
        g.array.side_effect = lambda addr, *args: {2056: [5000], 2160: [5100]}.get(
            addr, []
        )
        g.value.side_effect = lambda addr, *args: 4000 if addr == 5000 else 9
        g.classname.return_value = "FrostpunkTechnologyRequirement"
        info = options(city, "医务所")
        self.assertEqual(info["缺资源"], {"木": 27})
        self.assertEqual(info["缺前置"], ["救护站升级"])
        self.assertEqual(info["工时"], 9)

    def test_upgraded_entity(self):
        city = City.__new__(City)
        city.g = Mock()
        city.num = lambda addr: 101
        city.g.name.return_value = (
            "templates/GameEntities/Buildings/HousingHealthcare/Bunkhouse"
        )
        self.assertEqual(city.building_type("Tent*2", 42), "Bunkhouse")

    def test_schedule_validation(self):
        for cmd in (
            "cook FoodProcessing*1 汤",
            "depot ResourceDepot*2 煤炭",
            "produce PrefabFactory*3 义肢 5",
            "upgrade 工棚 3",
        ):
            self.assertTrue(parse(cmd)[1])
        for cmd in (
            "cook FoodProcessing*1 饭",
            "depot ResourceDepot*2 木头",
            "produce PrefabFactory*3 义肢 0",
            "upgrade 工作站 3",
        ):
            self.assertRaises(GameError, parse, cmd)
