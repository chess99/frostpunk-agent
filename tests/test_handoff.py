"""All lifecycle writes go to a sandbox directory. No game, live logs or saves."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import handoff


class TestGuide(unittest.TestCase):
    def setUp(self):
        # Later runs and private checkpoints should not alter the first-run fixtures.
        first = handoff.ROOT / "campaigns/new-home-001"
        self.enterContext(patch.object(handoff, "load_active", return_value=None))
        self.enterContext(
            patch.object(
                handoff,
                "runs",
                side_effect=lambda name: [(1, first)] if name == "new-home" else [],
            )
        )

    def test_scope(self):
        new_home = handoff.main(["brief", "新家"])
        arks = handoff.main(["brief", "方舟"])
        self.assertIn("408", new_home)
        self.assertIn("未实测", arks)
        self.assertNotIn("new-home-001", arks)
        self.assertIn("未验证剧情", handoff.main(["brief", "custom-mode"]))
        self.assertIn(
            "种子库", handoff.main(["find", "种子库", "--scenario", "the-arks"])
        )
        self.assertNotIn("new-home-001", handoff.main(["find", "仓容"]))

    def test_cases_are_searchable(self):
        matches = handoff.main(["find", "仓容", "--scenario", "新家"])
        self.assertIn("knowledge/mechanics.md", matches)
        self.assertIn("new-home-001/decisions", matches)
        self.assertIn("1,367", matches)
        self.assertNotIn("new-home-001/summary", matches)
        self.assertLess(len(matches), 1200)

    def test_history_format(self):
        log = handoff.ROOT / "campaigns/new-home-001/decisions.jsonl"
        rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), 13)
        for row in rows:
            self.assertEqual(set(row), set(handoff.FIELDS))
            for field in row.values():
                self.assertEqual(handoff.line(field), field)

    def test_scope_is_local(self):
        for bad in ["../x", "c:/x", "new_home", "", r"abc\def"]:
            self.assertRaises(ValueError, handoff.scenario, bad)
        self.assertRaises(ValueError, handoff.line, "a" * 201)


class TestLifecycle(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.object(handoff, "ROOT", self.root))
        cases = self.root / "knowledge/scenarios"
        cases.mkdir(parents=True)
        (cases / "unknown.md").write_text("未实测", encoding="utf-8")
        self.log = self.root / ".local/calls.jsonl"
        self.log.parent.mkdir()
        self.log.write_text('{"result":"旧战役"}\n', encoding="utf-8")

    def test_handoff_and_archive(self):
        call = handoff.main
        run = call(["start", "方舟"])
        self.assertEqual(run, "the-arks-001")
        self.assertRaises(ValueError, handoff.start, "refugees")
        self.assertRaises(ValueError, handoff.require_run, "wrong")
        call(["checkpoint", run, "D2 尚欠承诺，等待寒潮"])
        note = ["note", run, "D2", "测试样本", "加热", "风险最高", "仍待核对"]
        call(note)
        call(note)
        self.assertIn("尚欠承诺", call(["brief"]))
        self.assertIn("仍待核对", call(["brief", "方舟"]))
        self.assertNotIn("尚欠承诺", call(["brief", "难民"]))
        with self.log.open("a", encoding="utf-8") as stream:
            for item in [
                {"时": "D2 15:30", "事件": ["原始内容"]},
                {"error": "原始错误"},
            ]:
                stream.write(
                    json.dumps({"cmd": "turn go", "result": json.dumps(item)}) + "\n"
                )
            stream.write("bad\n")
        review = json.loads(call(["review", run]))
        self.assertEqual(review["决策条数"], 1)
        self.assertEqual(
            review["日志片段"], {"记录": 2, "坏行": 1, "事件返回": 1, "错误": 1}
        )
        self.assertEqual(review["报错入口"], {"turn": 1})
        args = ["finish", run, "中断，未结算"]
        for key in handoff.LESSONS:
            args.extend(["--" + key, "本局" + key])
        call(args)
        self.assertIsNone(handoff.load_active())
        summary = (self.root / "campaigns" / run / "summary.md").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("原始", summary)
        self.assertIn("本局transfer", call(["brief", "方舟"]))
        self.assertIn("本局tool", call(["find", "tool", "--scenario", "方舟"]))
        self.assertIn("风险最高", call(["find", "风险", "--scenario", "方舟"]))
        self.assertEqual(call(["start", "方舟"]), "the-arks-002")

    def test_truncated_log_and_no_overwrite(self):
        run = handoff.start("custom-mode")
        self.log.write_bytes(b"")
        self.assertIn("截断", handoff.main(["review", run]))
        archive = self.root / "campaigns" / run
        archive.mkdir(parents=True)
        args = ["finish", run, "中断"]
        for key in handoff.LESSONS:
            args.extend(["--" + key, "无数据"])
        with patch("sys.stderr"), self.assertRaises(SystemExit):
            handoff.main(args)
        self.assertEqual(handoff.load_active()["id"], run)
        self.assertFalse(list(archive.iterdir()))
