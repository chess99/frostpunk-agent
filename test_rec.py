"""No desktop capture. Exercise the recording contract with temporary files."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import rec


class RecordingTests(unittest.TestCase):
    def test_explicit_window(self):
        window = {
            "track": "game",
            "hwnd": 12,
            "width": 1280,
            "height": 720,
            "minimized": False,
        }
        self.assertRaises(ValueError, rec.select, [], "game")
        self.assertRaises(ValueError, rec.select, [window, window], "game")
        self.assertRaises(
            ValueError, rec.select, [dict(window, minimized=True)], "game"
        )
        self.assertRaises(ValueError, rec.select, [window], "codex", 12)
        args = rec.video_args(window, 1000, Path("."), 10, 900, 60)
        self.assertIn("hwnd=12:", args[args.index("-filter_complex") + 1])
        self.assertNotIn("monitor_idx", " ".join(args))
        self.assertIn("-an", args)
        self.assertEqual(args[args.index("-t") + 1], "10")

    def test_timeline_is_scoped(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            log = folder / "calls.jsonl"
            log.write_text("old\n", encoding="utf8")
            state = {
                "qpc_ns": 1000000000,
                "epoch": 1111,
                "offset": log.stat().st_size,
                "duration_ms": 5000,
            }
            with log.open("a", encoding="utf8") as stream:
                stream.write("bad\n")
                for stamp in (1900000000, 7100000000):
                    row = {
                        "finished_qpc_ns": stamp,
                        "ms": 202,
                        "cmd": "act test",
                        "result": '{"时":"D2","extra":"skip"}',
                    }
                    stream.write(json.dumps(row) + "\n")
            for ms in (3200, 164):
                rec.write(
                    folder / f"mark-{ms}.json",
                    {"type": "mark", "text": str(ms), "ms": ms},
                )
            with patch.object(rec, "LOG", log):
                rec.timeline(folder, state)
            items = [
                json.loads(line)
                for line in (folder / "events.jsonl")
                .read_text(encoding="utf8")
                .splitlines()
            ]
            self.assertEqual([i["ms"] for i in items], [164, 698, 3200])
            self.assertEqual(items[1]["game_time"], "D2")
            self.assertNotIn("extra", str(items))
            srt = (folder / "markers.srt").read_text(encoding="utf8")
            self.assertIn("00:00:00,164 --> 00:00:03,200", srt)
            self.assertIn("00:00:03,200 --> 00:00:05,000", srt)

    def test_progress_and_time(self):
        self.assertEqual(rec.cue(3600009), "01:00:00,009")
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / "game.progress").write_text("out_time_us=N/A\nout_time_us=1100000\n")
            self.assertEqual(rec.progress(p, "game"), 1.1)
            self.assertEqual(rec.progress(p, "codex"), 0)

    def test_segment_lists(self):
        for track in rec.TRACKS:
            args = rec.parts(Path("."), track, 900)
            self.assertIn(track + ".ffconcat", args)
            self.assertIn("900", args)
