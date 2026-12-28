"""Deterministic acquisition, planning and controller tests without a game."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from frostpunk.memory import Game, GameError
from frostpunk.panel import Panel
from frostpunk.policy import Decisions, parse
from frostpunk.signals import Signals, Snapshot
from frostpunk.turn import Turn, confirmation
from frostpunk.ui import wide
from tests.test_bridge import node


def state(**kw):
    return replace(
        Snapshot(
            0,
            True,
            False,
            {"煤": 500, "餐": 60},
            "A 40%",
            12,
            {},
            (),
            (),
            "-20",
            80,
            (10, 5, 1, 0),
        ),
        **kw,
    )


class TestEdges(TestCase):
    def setUp(self):
        self.policy = Decisions(parse('{"coal":100,"coal_hours":3,"deaths":3}')[0], {})

    def test_cold_start(self):
        s = state(resources={"煤": 0, "餐": 0}, research="空闲", cooldown=0)
        self.assertEqual(
            self.policy.observe(s), ["煤耗尽", "餐耗尽", "研究空闲", "法典可用"]
        )
        self.assertFalse(self.policy.observe(s))

    def test_hysteresis(self):
        def feed(n):
            return self.policy.observe(state(resources={"煤": n, "餐": 100}))

        self.assertFalse(feed(200))
        self.assertEqual(feed(99), ["煤库存低"])
        self.assertFalse(feed(107))
        self.assertFalse(feed(99))
        self.assertEqual(feed(0), ["煤耗尽"])
        self.assertFalse(feed(200))
        self.assertEqual(feed(99), ["煤库存低"])

    def test_rolling_forecast(self):
        self.policy.observe(state())
        self.assertEqual(
            self.policy.observe(state(hour=1, resources={"煤": 300, "餐": 60})),
            ["煤预计短缺"],
        )
        self.assertEqual(self.policy.eta["煤"], 1.5)

    def test_alert_disappearing_and_progress(self):
        self.policy.observe(state(alerts=("旧通知",)))
        self.assertFalse(self.policy.observe(state(research="A 80%")))
        self.assertEqual(self.policy.observe(state(alerts=("新通知",))), ["新通知"])

    def test_net_loss(self):
        self.policy.observe(state())
        self.assertFalse(self.policy.observe(state(pop=78)))
        self.assertEqual(self.policy.observe(state(pop=77)), ["人口净减3"])

    def test_routes(self):
        self.policy.observe(state(routes={"b": 9, "a": 4}))
        self.assertEqual(
            self.policy.observe(state(routes={"a": None, "b": 9})), ["队伍待命 a"]
        )
        self.assertFalse(self.policy.observe(state(routes={"b": 9, "a": None})))

    def test_alarm_then_weather(self):
        self.policy.observe(state())
        self.assertEqual(
            self.policy.observe(state(temp="-40", cooldown=0)), ["法典可用", "气温下降"]
        )

    def test_ration_batches(self):
        def food(n):
            return self.policy.observe(state(resources={"餐": n, "煤": 500}))

        self.assertEqual(food(0), ["餐耗尽"])
        self.assertFalse(food(5))
        self.assertFalse(food(0))
        self.assertFalse(food(20))
        self.assertEqual(food(0), ["餐耗尽"])

    def test_temperature_animation(self):
        self.policy.observe(state(temp="-20°C"))
        for d in range(21, 30):
            self.assertFalse(self.policy.observe(state(temp=f"-{d}°C")))
        self.assertEqual(self.policy.observe(state(temp="-30°C")), ["气温下降"])
        self.assertFalse(self.policy.observe(state(temp="-20°C")))

    def test_day_replay(self):
        wakes = []
        for minute in range(1440):
            snap = state(
                hour=minute / 60,
                resources={"煤": max(0, 800 - minute), "餐": 60},
                alerts=("通知",) if 60 <= minute < 62 else (),
                cooldown=max(0, 12 - minute / 60),
                routes={"s": 6 if minute < 360 else None},
                research="A 80%" if minute < 950 else "空闲",
            )
            wakes += self.policy.observe(snap)
        self.assertEqual(
            wakes,
            [
                "通知",
                "队伍待命 s",
                "煤预计短缺",
                "煤库存低",
                "法典可用",
                "煤耗尽",
                "研究空闲",
            ],
        )


class TestProtocol(TestCase):
    def test_cost_change(self):
        main = node(1, "FRAME", "UIElement")
        dlg = node(2, "EXT_DILEMMA_PANEL", "UIElement", main)
        choice = node(3, "OPTION", parent=dlg)
        label = node(4, "TEXT", "UITextBox", choice, "同意")
        price = node(5, "PRICE", "UITextBox", dlg, "支付5钢")
        city = Mock(time=1)
        city.ghost.return_value = None
        with patch(
            "frostpunk.panel.tree", return_value=[main, dlg, choice, label, price]
        ):
            old = Panel(city).choices()[0][0]
            price.text = "支付50钢"
            p = Panel(city)
            self.assertRaises(GameError, p.find, old)
            self.assertIsNone(confirmation(p))

    def test_parse_whole_batch(self):
        _, jobs = parse("build 帐篷 2;research 工棚;staff new 工人 max")
        self.assertEqual(len(jobs), 4)
        for bad in [
            "build 帐篷;move 4",
            "staff new 工人 1",
            '{"maintain":["new 工人 1"]}',
            '{"build_min":{"木":-10}}',
            "choose bad",
            "route 0 地名",
            "build 帐篷 50",
            '{"orders":[1]}',
            '{"speed":4}',
            '{"cross_day":"yes"}',
        ]:
            self.assertRaises(GameError, parse, bad)

    def test_missing_read(self):
        g = Game.__new__(Game)
        g.read = Mock(return_value=b"")
        self.assertRaises(GameError, g.value, 999999)
        self.assertEqual(g.read.call_count, 2)

    def test_end_of_page(self):
        g = Mock()
        g.read.return_value = "工人\0".encode("utf-16-le")
        self.assertEqual(wide(g, 4096 - 6), "工人")
        g.read.assert_called_once_with(4090, 6)

    def test_stale_scene(self):
        turn = Turn.__new__(Turn)
        turn.key = "new"
        with TemporaryDirectory() as directory:
            turn.file = Path(directory) / "plan"
            turn.file.write_text('{"scene":"old","saved":0}')
            self.assertRaises(GameError, turn.load, state(), True)
            self.assertFalse(turn.load(state()))
            turn.file.write_text('{"scene":"new","saved":0,"executing":true}')
            self.assertRaises(GameError, turn.load, state(), True)

    def test_defer_staff(self):
        t = Turn.__new__(Turn)
        self.assertFalse(
            t.ready(["staff", "hut", "工人", "max"], state(works=("hut",)))
        )
        self.assertTrue(t.ready(["staff", "hut", "工人", "max"], state()))
        self.assertFalse(t.ready(["research", "工棚"], state()))

    def test_route_is_entity_not_order(self):
        t = Turn.__new__(Turn)
        jobs = ["route", "a", "家"]
        self.assertTrue(t.ready(jobs, state(routes={"b": 123, "a": None})))
        self.assertFalse(t.ready(jobs, state(routes={"a": 123, "b": None})))
        self.assertRaises(GameError, t.ready, jobs, state())

    def test_manual_pause_precedes_job(self):
        m = Signals.__new__(Signals)
        m.guard = Mock(return_value=False)
        m.g = Mock()
        m.sample = Mock(return_value=state())
        job = Mock(return_value="计划可执行")
        with patch("frostpunk.control.foreground"):
            self.assertEqual(m.wait(5, job, running=True)[1], "手动暂停")
        job.assert_not_called()

    def test_emergency_beats_queued_tech(self):
        t = Turn.__new__(Turn)
        t.jobs = [["research", "工棚"], ["route", "team", "家"]]
        d = Decisions(parse("")[0], {})
        result = t.interrupts(
            d,
            state(
                research="空闲", routes={"team": None}, resources={"煤": 0, "餐": 23}
            ),
        )
        self.assertEqual(result, ["煤耗尽"])

    def test_maintenance_edge(self):
        t = Turn.__new__(Turn)
        t.state = {"upkeep": [9, 80]}
        t.opts = {"maintain": ["a 工人 5"]}
        self.assertFalse(t.upkeep(state(hour=10)))
        self.assertTrue(t.upkeep(state(hour=10, pop=79)))
        self.assertTrue(t.upkeep(state(hour=15)))

    def test_build_threshold(self):
        t = Turn.__new__(Turn)
        t.opts = {"build_min": {"煤": 501}}
        self.assertFalse(t.ready(["build", "帐篷"], state()))
        t.opts = {"build_min": {"煤": 500}}
        self.assertTrue(t.ready(["build", "帐篷"], state()))

    def test_failed_batch_does_not_replay(self):
        with TemporaryDirectory() as path:
            t = Turn.__new__(Turn)
            t.file = Path(path) / "state.json"
            t.key = "game"
            t.m = Mock()
            t.m.sample.return_value = state()
            t.b = Mock()
            t.perform = Mock(side_effect=GameError("拒绝"))
            with self.assertRaises(GameError):
                t.run("build 猎人小屋;staff new 工人 10", True)
            with self.assertRaises(GameError):
                t.run("go", True)
            t.perform.assert_called_once()

    def test_queued_research_and_build_are_local(self):
        with TemporaryDirectory() as path:
            t = Turn.__new__(Turn)
            t.file = Path(path) / "state.json"
            t.key = "game"
            t.m = Mock()
            t.b = Mock()
            t.m.sample.return_value = state()

            def watch(seconds, wake, running, fast):
                t.m.sample.return_value = state(hour=1, research="空闲")
                v = t.m.sample()
                return v, wake(v)

            t.m.wait.side_effect = watch

            def perform(job, s):
                if job[0] == "research":
                    t.m.sample.return_value = state(
                        hour=2, research="B 3%", resources={"煤": 0, "餐": 24}
                    )

            t.perform = Mock(side_effect=perform)
            result = t.run("research 工棚;build 帐篷", True)
            self.assertEqual(
                [x.args[0] for x in t.perform.call_args_list],
                [["build", "帐篷"], ["research", "工棚"]],
            )
            self.assertEqual(result["决策"], ["煤耗尽"])
            t.b.stop.assert_called_once()

    def test_unpaused_does_not_replace_plan(self):
        t = Turn.__new__(Turn)
        t.b = t.m = Mock()
        t.m.sample.return_value = state(paused=False)
        t.load = Mock(return_value={})
        t.save = Mock()
        with self.assertRaises(GameError):
            t.run("build 帐篷", True)
        t.save.assert_not_called()

    def test_modal_keeps_simultaneous_risk(self):
        t = Turn.__new__(Turn)
        t.key = "test"
        t.b = Mock()
        t.m = Mock()
        t.auto = 0
        t.m.sample.return_value = state()
        t.load = Mock(return_value={})
        t.save = Mock()

        def trigger(sec, wake, running, fast):
            risk = state(resources={"煤": 0, "餐": 30})
            result = wake(risk)
            t.m.sample.return_value = replace(risk, modal=True)
            return risk, result

        t.m.wait.side_effect = trigger
        t.b.frame.return_value.mode = "event"
        t.b.frame.return_value.choices.return_value = [("@abc", Mock(), "同意")]
        t.b.frame.return_value.texts = []
        t.b.frame.return_value.describe.return_value = {"信息": ["事件"]}
        out = t.run("go", True)
        self.assertEqual(out["同时触发"], ["煤耗尽"])
        self.assertIn("@abc", out["选项"])

    def test_short_watch(self):
        m = Signals.__new__(Signals)
        m.guard = Mock(return_value=True)
        m.sample = Mock(return_value=state(modal=True))
        self.assertEqual(m.wait(5, lambda snap: None)[1], "事件")
