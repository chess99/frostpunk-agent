"""No desktop capture. Exercise the recording contract with temporary files."""

import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import handoff
import rec


class RecordingTests(unittest.TestCase):
    def test_campaign_defaults(self):
        for action in ("start", "record"):
            args = rec.parse_args([action])
            self.assertEqual((args.seconds, args.segment), (0, 900))
            self.assertEqual((args.fps, args.codec), (30, "auto"))
            custom = rec.parse_args([action, "--fps", "60", "--codec", "h264"])
            self.assertEqual((custom.fps, custom.codec), (60, "h264"))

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
        source = rec.window_source(window, 30)
        self.assertIn("hwnd=12:", source)
        self.assertNotIn("monitor_idx", source)
        args = rec.video_args(window, Path("."), 900, 30, "av1")
        self.assertIn("-an", args)
        self.assertIn("pipe:0", args)
        self.assertIn("av1_nvenc", args)
        self.assertNotIn("-cq", args)
        self.assertEqual(args[args.index("-b:v") + 1], "5M")
        self.assertEqual(args[args.index("-maxrate") + 1], "8M")
        self.assertEqual(args[args.index("-forced-idr") + 1], "1")

    def test_edit_tracks(self):
        big = {"track": "game", "width": 3840, "height": 2160}
        self.assertEqual(
            rec.game_size(big), {"track": "game", "width": 1920, "height": 1080}
        )
        small = {"track": "game", "width": 1280, "height": 720}
        self.assertEqual(rec.game_size(small), small)
        self.assertIn("8M", rec.video_options("game", 60, "av1"))
        self.assertIn("h264_nvenc", rec.video_options("codex", 15, "av1"))
        self.assertIn("160k", rec.audio_options())
        self.assertIn("audio-%04d.m4a", rec.parts(Path("."), "audio", 900))

    def test_probe_driver_before_recording(self):
        windows = [{"track": t, "width": 800, "height": 450} for t in ("game", "codex")]
        ok = SimpleNamespace(returncode=0)
        failed = SimpleNamespace(returncode=1, stderr=b"unsupported")
        with patch("capture.encoding.sp.run", side_effect=[ok, ok]):
            self.assertEqual(rec.choose_codec("auto", 30, windows), "av1")
        with patch("capture.encoding.sp.run", side_effect=[ok, failed, ok]):
            self.assertEqual(rec.choose_codec("auto", 30, windows), "h264")
        with (
            patch("capture.encoding.sp.run", side_effect=[ok, failed]),
            self.assertRaisesRegex(ValueError, "unsupported"),
        ):
            rec.choose_codec("av1", 30, windows)
        with (
            patch("capture.encoding.sp.run", side_effect=[failed]),
            self.assertRaisesRegex(ValueError, "codex"),
        ):
            rec.choose_codec("auto", 30, windows)

    def test_campaign_notes_mark_live_recording_once(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / ".local/recordings"
            folder = base / "test"
            folder.mkdir(parents=True)
            self.enterContext(patch.object(handoff, "ROOT", root))
            self.enterContext(patch.object(rec, "BASE", base))
            self.enterContext(patch.object(rec, "CURRENT", base / "current.json"))
            self.enterContext(patch.object(rec, "LOG", root / "blank"))
            run = handoff.start("the-arks")
            state = {
                "id": "test",
                "status": "recording",
                "qpc_ns": time.perf_counter_ns(),
                "duration_ms": 5000,
            }
            rec.publish(folder, state)
            args = ["note", run, "D2", "局势", "供热", "寒潮临近", "待核对"]
            handoff.main(args)
            handoff.main(args)
            rec.publish(folder, dict(state, status="done"))
            handoff.main(["note", run, "D3", "局势", "其他", "原因", "结果"])
            rec.timeline(folder, state)
            event = rec.read(folder / "events.jsonl")
            self.assertEqual(event["type"], "decision")
            self.assertEqual(event["run"], run)
            self.assertEqual(event["reason"], "寒潮临近")
            subtitles = (folder / "markers.srt").read_text(encoding="utf8")
            self.assertIn("D2 · 供热", subtitles)
            self.assertNotIn("寒潮临近", subtitles)

    def test_playlist_seek_and_missing_segments(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for track, ext in rec.TRACKS.items():
                for index in (0, 1):
                    (folder / f"{track}-{index:04d}.{ext}").touch()

            def probe(path):
                return {"file": path.name, "seconds": 3, "bytes": 100}

            with patch.object(rec, "probe", probe):
                media = rec.inspect(folder)
                rec.write_playlists(folder, media)
                playlist = (folder / "game.ffconcat").read_text(encoding="utf8")
                self.assertEqual(playlist.count("duration 3.000000"), 2)
                self.assertEqual(media["game"]["bytes"], 200)
                (folder / "game-0000.mkv").unlink()
                self.assertRaises(ValueError, rec.inspect, folder)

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
