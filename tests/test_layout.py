"""Spatial ranking tests for New Home. No UI automation."""

import unittest
from unittest.mock import Mock

from frostpunk.campaign import schedule
from frostpunk.city import City
from frostpunk.layout import Layout
from frostpunk.memory import GameError
from frostpunk.panel import clean
from frostpunk.policy import parse


def row(name, x, z):
    return (name, 42, x, z, 0, None, False)


class TestLayout(unittest.TestCase):
    def setUp(self):
        self.rows = [
            row("Generator_000", 0, 0),
            row("Tent*1", 0, 19),
            row("Tent*2", 15, 19),
            row("Tent*3", 68, 62),
            row("SteamHub*1", 68, 55),
            row("HuntersHut*4", 50, 50),
            row("RES_Pickable_Coal_001", 85, 61),
        ]
        self.model = Layout(self.rows)

    def test_houses_before_industry(self):
        self.assertTrue(self.model.rank("救护站")[0].warm)
        self.assertFalse(self.model.rank("猎人小屋")[0].warm)
        self.assertGreater(
            self.model.rank("灯塔")[0].z ** 2 + self.model.rank("灯塔")[0].x ** 2, 24**2
        )

    def test_count_and_overlap(self):
        self.assertEqual(self.model.explain("决斗场", (10, 25))["新增覆盖估计"], 2)
        self.assertEqual(
            Layout([*self.rows, row("FightClube*1", 8, 29)]).explain(
                "决斗场", (10, 25)
            )["新增覆盖估计"],
            0,
        )
        self.assertEqual(self.model.explain("收集站", (74, 55))["新增覆盖估计"], 1)
        self.assertEqual(self.model.explain("蒸汽枢纽", (65, 55))["新增覆盖估计"], 0)

    def test_clear_only_on_explicit_action(self):
        c = City.__new__(City)
        c.g = Mock()
        c.ghost = Mock(return_value=22)
        data = bytearray(44)
        data[0] = data[40] = 1
        c.g.read.return_value = data
        c.g.name.return_value = "@Errors/Buildings/PlacementWillDestroyResourceSource"
        self.assertEqual(c.placement(), 1)
        self.assertEqual(c.placement(True), 0)
        c.g.name.return_value = "@Errors/Streets/NotAdjacentToNormalStreet"
        self.assertEqual(c.placement(True), 1)
        c.g.name.return_value = "@Errors/Streets/AdjacentNormalStreetNotConstructed"
        self.assertEqual(c.placement(), 0)
        data[0] = 2
        self.assertEqual(c.placement(True), 2)

    def test_commands(self):
        for text in [
            "site 帐篷 34 22",
            "site 钢厂 55 -38 清障",
            "shift 站 long",
            "heat 2",
            "heater 站 on",
            "lots 祈祷室",
            "explore 1",
        ]:
            self.assertTrue(parse(text)[1])
        for text in [
            "site 帐篷 1 3 强建",
            "heat 5",
            "staff new 工人 2",
            "explore 0",
            "lots",
        ]:
            self.assertRaises(GameError, parse, text)

    def test_validate_before_action(self):
        bridge = Mock()
        self.assertRaises(GameError, schedule, bridge, "build 帐篷;wait 99")
        bridge.execute.assert_not_called()

    def test_event_effect(self):
        self.assertEqual(clean("|Workers| 22|_4||SteamCores| 1"), "工人 22 蒸汽核心 1")
