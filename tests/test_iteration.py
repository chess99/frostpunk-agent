"""Offline regressions from new-home-002, with private state in temporary directories."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import handoff
import rec
from capture.decisions import export, wrap
from frostpunk import metrics, planning, turn
from frostpunk.actions import Navigator, resolve
from frostpunk.campaign import schedule
from frostpunk.memory import GameError
from frostpunk.turn import Turn
from tests.test_turn import state


class WorkspaceTests(TestCase):
    def test_shared_campaign_data(self):
        local = handoff.ROOT / ".local"
        self.assertEqual(turn.DATA, local)
        self.assertEqual(planning.FOLDER, local / "plans")
        self.assertEqual(metrics.LOG, local / "calls.jsonl")
        self.assertEqual(rec.LOG, metrics.LOG)


class ResumeTests(TestCase):
    def setUp(self):
        self.b = Mock()
        self.b.frame.return_value.mode = "city"
        self.b.execute.return_value = {}
        self.t = Turn.__new__(Turn)
        self.t.nav = Mock()
        self.t.file = Path(self.enterContext(TemporaryDirectory())) / "turn.json"
        self.t.key = "scene1"
        self.t.m = Mock()
        self.t.m.sample.return_value = state(hour=10, routes={"Scouts*1": 20})
        self.wait = self.enterContext(
            patch("frostpunk.campaign.advance", return_value=False)
        )
        self.report = self.enterContext(
            patch("frostpunk.campaign.report", return_value={"事件": ["中断"]})
        )

    def run_plan(self, s):
        return schedule(self.b, s, self.t)

    def test_resume_original_deadline_and_team(self):
        result = self.run_plan("heat 2;wait 8 arrival;explore 1")
        self.assertEqual(result["接续"], "play go")
        self.t.m.sample.return_value = state(
            hour=12, routes={"Scouts*99": 22, "Scouts*1": None}
        )
        # Model a stop two hours into the original eight-hour wait.
        self.t.save()
        self.wait.return_value = True
        self.run_plan("go")
        self.wait.assert_called_with(
            self.b, 6, "arrival", original_routes={"Scouts*1": 20}
        )
        self.assertEqual(
            [c.args[0] for c in self.b.execute.call_args_list],
            ["act heat 2", "act explore Scouts*1"],
        )
        self.assertRaises(GameError, self.run_plan, "go")

    def test_no_resuming_after_switch_or_external_time(self):
        self.run_plan("wait 3;heat 1")
        self.t.key = "scene2"
        self.assertRaises(GameError, self.run_plan, "go")
        self.t.key = "scene1"
        self.t.m.sample.return_value = state(hour=15)
        self.assertRaises(GameError, self.run_plan, "go")
        self.b.execute.assert_not_called()

    def test_ambiguous_action_never_replayed(self):
        self.b.execute.side_effect = GameError("未确认")
        self.assertRaises(GameError, self.run_plan, "build 帐篷;wait 1")
        self.assertRaises(GameError, self.run_plan, "go")
        self.b.execute.assert_called_once()

    def test_event_before_action_and_expired_condition(self):
        self.b.frame.return_value.mode = "event"
        self.run_plan("wait 2 built;heat 3")
        self.b.execute.assert_not_called()
        self.b.frame.return_value.mode = "city"

        def elapsed(*a, **kw):
            self.t.m.sample.return_value = state(hour=12)
            return False

        self.wait.side_effect = elapsed
        self.report.return_value = {}
        self.assertEqual(self.run_plan("go")["条件超时"], "built")
        self.assertRaises(GameError, self.run_plan, "go")
        self.b.execute.assert_not_called()

    def test_decision_wait_does_not_skip_modal(self):
        nav = Navigator(self.b, sensor=Mock())
        nav.close = Mock()
        for mode in ("dialog", "event", "place", "unknown"):
            self.b.frame.return_value.mode = mode
            self.assertRaises(GameError, nav.city)
        nav.close.assert_not_called()

    def test_namespace(self):
        self.assertEqual(resolve("法律", "巡逻"), "巡逻")
        self.assertEqual(resolve("技能", "巡逻"), "巡逻队")
        self.assertEqual(resolve("建筑", "空中猎人"), "空中猎人小屋")
        self.assertEqual(resolve("科技", "空中猎人"), "空中猎人")


class AuditTests(TestCase):
    def test_audit(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        with patch.object(handoff, "ROOT", folder):
            run = handoff.start("new-home")
            log = folder / ".local/calls.jsonl"
            with patch.object(metrics, "LOG", log), patch.object(rec, "LOG", log):
                metrics.record_choice(
                    "@aa", {"事件": ["危机"], "选项": {"@aa": "救人"}}
                )
                metrics.record("choose @aa", 0, '{"error":"目标建筑被遮挡"}')
                rec.timeline(folder, {"offset": 0, "qpc_ns": 0, "duration_ms": 10**17})
            result = json.loads(handoff.review(handoff.load_active()))
            self.assertEqual(result["操作统计"]["已点击选项"], 1)
            self.assertEqual(result["日志片段"]["记录"], 1)
            self.assertEqual(result["问题分布"][0]["类别"], "建筑遮挡")
            self.assertIn(
                '"choice": "救人"', (folder / "events.jsonl").read_text(encoding="utf8")
            )
            handoff.main(
                [
                    "finish",
                    run,
                    "测试",
                    *[s for k in handoff.LESSONS for s in ("--" + k, "测试")],
                ]
            )
            archive = handoff.main(["review", run])
            self.assertNotIn("检查点", archive)
            self.assertNotIn("危机", archive)

    def test_decision_layer(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        export(
            folder,
            [
                {"type": "command", "cmd": "hidden"},
                {
                    "type": "decision",
                    "ms": 20,
                    "text": "D1 · 测试",
                    "reason": r"{\an7}理由",
                },
            ],
            2510,
        )
        overlay = (folder / "decisions.ass").read_text(encoding="utf8")
        self.assertIn("0:00:02.51", overlay)
        self.assertNotIn(r"{\an7}", overlay)
        self.assertNotIn("hidden", overlay)
        self.assertGreater(len(wrap("测试" * 12 + "末", 24, 4)[-1]), 8)
