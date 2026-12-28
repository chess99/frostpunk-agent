"""Regression cases from the first end-to-end A New Home run."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from frostpunk.campaign import schedule
from frostpunk.ending import decode
from frostpunk.memory import GameError
from frostpunk.policy import Decisions, parse
from frostpunk.turn import event
from tests.test_turn import state


class ScenarioTests(unittest.TestCase):
    def test_final_captions(self):
        # Recorded from the closing text controls, not the last paused HUD.
        self.assertEqual(
            decode(
                [
                    "但是我们并没有越界",
                    "我们熬过来了",
                    "1887",
                    "新伦敦",
                    "408人",
                    "-30 °C",
                ]
            ),
            {
                "结局": "生还",
                "年份": 1887,
                "评价": "没有越界",
                "城市": "新伦敦",
                "人数": 408,
                "气温": "-30°C",
            },
        )

    def test_no_invented_ending(self):
        self.assertEqual(decode(["新家", "停止工作", "愿他们安息"]), {})

    def test_expired_wait_never_purchases(self):
        b = Mock()
        with (
            patch("frostpunk.campaign.advance", return_value=False),
            patch("frostpunk.campaign.report", return_value={}),
        ):
            packet = schedule(b, "wait 2 research;research 医务所")
        self.assertEqual(packet["未执行"], ["research 医务所"])
        b.execute.assert_not_called()

    def test_locked_option_informs_without_action(self):
        q = Mock(texts=[])
        q.choices.return_value = [
            ("@1", SimpleNamespace(name="CHOICE", flags=9), "允许"),
            ("@2", SimpleNamespace(name="CHOICE", flags=1), "装备不足"),
        ]
        result = event(q)
        self.assertEqual(result["选项"], {"@1": "允许"})
        self.assertEqual(result["不可用"], ["装备不足"])

    def test_generator_risk(self):
        d = Decisions(parse("")[0], {})
        self.assertFalse(d.observe(state(stress=68)))
        self.assertEqual(d.observe(state(stress=85)), ["能量塔压力85%"])
        self.assertFalse(d.observe(state(stress=84)))

    def test_directives(self):
        for action in [
            "district 房舍 3 22 54",
            "district 猎人小屋 4 12 120 清障",
            "hub SteamHub*7 long",
            "hub SteamHub*7 1",
            "outpost recall 煤矿",
            "overdrive off",
            "depot ResourceDepotBig*4 食物配给",
            "options needs",
            "options economy",
        ]:
            self.assertTrue(parse(action)[1])
        for action in [
            "district 工棚 3 44",
            "district 工棚 40 45 78",
            "hub SteamHub*1 5",
            "district 房舍 3 22 54 强建",
            "overdrive max",
        ]:
            self.assertRaises(GameError, parse, action)
