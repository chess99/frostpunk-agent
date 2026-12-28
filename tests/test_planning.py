"""Offline planning regressions. No game, private saves or recordings required."""

import json
import math
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from frostpunk.compare import coverage
from frostpunk.forecast import parse_spec, rates, simulate
from frostpunk.memory import GameError
from frostpunk.planning import apply, cost, draw, free, identifier, quote_summary, spec
from frostpunk.streets import approach, network, segment, streetside
from tests.test_layout import row


class ForecastTests(TestCase):
    def setUp(self):
        self.stock = {"煤": 1890, "餐": 0}
        self.cap = {"煤": 5400, "餐": 300}
        self.panel = {
            "煤": [
                "煤煤炭获得+956/天",
                "煤煤炭消耗-1482/天",
                "-576/天",
                "-768/天",
                "-138/天",
                "1日 6时",
            ],
            "食物": [
                "口粮获得食物配给 +0/天",
                "|Citizens|消耗食物配给 -251/天",
                "+42/天",
            ],
        }
        self.base = rates(self.panel, 800)

    def test_measured_d26(self):
        result = simulate(
            610.62,
            self.stock,
            self.cap,
            self.base,
            [{"剩余时": 8.2, "运输": {"煤": 800}}, {"未在途": {"煤": 800}}],
            24,
            {},
        )
        self.assertEqual(self.base["煤产"], 156)
        self.assertEqual(result["库存"]["D27 10:37"]["煤"], 1364)
        self.assertEqual(result["累计缺口"]["餐"], 251)
        self.assertEqual(result["运输"], [["D26 18:49", "入库", 800]])
        self.assertRaises(GameError, rates, self.panel, 1000)

    def test_capacity_and_late_shipment(self):
        result = simulate(
            0,
            {"煤": 200, "餐": 0},
            {"煤": 900, "餐": 300},
            self.base,
            [{"剩余时": 0.5, "运输": {"煤": 800}}],
            6,
            {"煤耗": 1200, "煤产": 0},
        )
        self.assertEqual(
            result["运输"], [["D1 00:30", "仓容不足", 800], ["D1 02:00", "入库", 800]]
        )
        self.assertEqual(result["库存"]["D1 06:00"]["煤"], 700)
        self.assertFalse(result["待卸煤"])

    def test_night_and_automaton(self):
        base = {"煤耗": 240, "煤产": 240, "餐产": 0, "餐耗": 0}
        night = simulate(20, {"煤": 20, "餐": 0}, self.cap, base, [], 12, {})
        self.assertEqual(night["首次短缺"]["煤"], "D1 22:00")
        auto = simulate(
            20, {"煤": 20, "餐": 0}, self.cap, base, [], 12, {"连续煤产": 240}
        )
        self.assertEqual(auto["最低"]["煤"], 20)

    def test_changes_and_safety(self):
        _, plans = parse_spec(
            '12 {"降温":{"基准档":2,"每时压力":4,"调整":[{"时":6,"塔档":3,"每时压力":-2}]}}'
        )
        result = simulate(0, self.stock, self.cap, self.base, [], 12, plans["降温"], 65)
        self.assertEqual(result["压力估算"], {"峰值%": 89, "触线": "D1 05:00"})
        self.assertEqual(
            result["库存"]["D1 12:00"]["煤"],
            round(1890 - 1482 / 2 - 1344 / 8 + 156 * 4 / 10),
        )
        for arg in [
            "73",
            '12 {"a":{"塔档":3}}',
            '12 {"a":{"煤耗":-1}}',
            '12 {"a":{"调整":[{"时":12}]}}',
            '2 {"a":{"班次":[9,9]}}',
            '24 {"a":{"基准档":1,"煤耗":50}}',
        ]:
            self.assertRaises(GameError, parse_spec, arg)


class SurveyTests(TestCase):
    def test_road_reader(self):
        city = Mock()
        city.entities.return_value = [("gen", 1, 100)]
        city.g.classname.side_effect = {
            100: "FrostpunkRadialStreetNetComponent",
            900: "FrostpunkRadialStreetNetSegment",
        }.__getitem__
        data = {
            180: pack("<3f", 0, 0, 0),
            196: pack("<QI", 300, 2),
            300: pack("<QQ", 400, 500),
            400: pack("<QI", 600, 1),
            500: pack("<QI", 650, 1),
            600: pack("<Q", 700),
            650: pack("<Q", 800),
            708: pack("<fIf12xf4xf4x4Q", 0, 0, 14, 14, 0, 0, 900, 0, 0),
            808: pack("<fIf12xf4xf4x4Q", 0, 1, 19, 19, 0, 0, 0, 0, 900),
            932: pack("<QQ", 700, 800),
        }
        city.g.require.side_effect = lambda ptr, n: data[ptr]
        self.assertEqual(network(city), [[(14, 0), (16.5, 0), (19, 0)]])
        data[932] = pack("<QQ", 700, 810)
        self.assertRaises(GameError, network, city)

    def test_arc_wrap_and_road_candidates(self):
        arc = segment((0, 0), (20, -4), (20, 4), True)
        self.assertLess(len(arc), 6)
        for xy in arc:
            self.assertAlmostEqual(math.hypot(*xy), math.hypot(20, 4))
        roads = [[(20, 0), (20, 4)]]
        self.assertIn((14, 0), streetside(roads, (20, 0), 36))
        self.assertEqual(streetside(roads, (20, 0), 36, True), [(20, 0)])
        self.assertEqual(
            approach(roads, (0, 0), (40, 0))[0]["建议路段"], ["road 20 0 40 0"]
        )

    def test_quote_and_reserved_centers(self):
        center, orders, keep = spec(
            ["0", "5", "空中猎人", "1", "收集站", "2", "留空", "1", "1", "8"]
        )
        self.assertEqual(orders, [("空中猎人小屋", 1), ("收集站", 2)])
        self.assertFalse(free(center, [], keep, 7))
        self.assertTrue(free((12, 1), [], keep, 7))
        self.assertEqual(
            cost("15|_|木材, 5|_|钢材, 1|_|蒸汽核心"), {"木": 15, "钢": 5, "芯": 1}
        )
        self.assertIsNone(cost("未知材料"))
        self.assertEqual(
            quote_summary([{"建筑": "帐篷"}], {"帐篷": 2}, {"帐篷": {"木": 10}}),
            {"预选造价": {"木": 10}, "已知总价": {"木": 30}},
        )
        for order in ("1 2 留空 4 4 2", "1 2 帐篷 13", "1 2 帐篷 1 留空 3 4 -1"):
            self.assertRaises(GameError, spec, order.split())

    def test_stale_never_places(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        plan = {"地块": [{"建筑": "帐篷"}], "缺位": {}, "场景": "old"}
        k = identifier(plan)
        (tmp / f"{k}.json").write_text(json.dumps(plan), encoding="utf8")
        b = Mock()
        with (
            patch("frostpunk.planning.Turn"),
            patch("frostpunk.planning.FOLDER", tmp),
            patch("frostpunk.planning.network"),
            patch("frostpunk.planning.signature", return_value="new"),
        ):
            self.assertRaises(GameError, apply, b, k)
            self.assertRaises(GameError, apply, b, "../test")
        b.place.assert_not_called()

    def test_map_escapes_names_and_distinct_coverage(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "test.svg"
        c = Mock()
        c.deposits.return_value = []
        c.entities.return_value = []
        c.isolated.return_value = []
        c.building_type.return_value = "Tent"
        draw(
            path,
            c,
            [[(0, 1), (1, 0)]],
            [row("Generator_0", 0, 0), row("Tent<&", 1, 0)],
            [],
            [],
            None,
        )
        self.assertTrue(ElementTree.parse(path).getroot().tag.endswith("svg"))
        plan = coverage([(1, 0), (2, 0)], [(0, 0), (3, 0)], 2, 3)
        self.assertEqual(sum(x["新增住宅"] for x in plan), 2)
