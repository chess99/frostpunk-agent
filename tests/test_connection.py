"""Exercise startup and recovery without a real window or process."""

import ctypes
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from fp import Session
from frostpunk.memory import ClientIssue, GameError


class ConnectionTests(TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.exe = folder / "Frostpunk.exe"
        self.exe.write_bytes(b"offline fixture")
        self.digest = sha256(self.exe.read_bytes()).hexdigest()
        self.windows = Mock()
        self.enterContext(patch.object(ctypes, "windll", self.windows, create=True))
        self.enterContext(patch("frostpunk.metrics.record"))
        self.k = self.windows.kernel32
        self.k.OpenProcess.return_value = 1

        def image_name(handle, flags, name, size):
            name.value = str(self.exe)
            return True

        self.k.QueryFullProcessImageNameW.side_effect = image_name
        self.session = Session()
        self.addCleanup(self.session.close)

    def rpc(self, cmd):
        return self.session.rpc(
            {
                "id": 1,
                "method": "tools/call",
                "params": {"name": "frostpunk", "arguments": {"cmd": cmd}},
            }
        )["result"]

    def test_turn_stops_before_reading_an_unverified_client(self):
        report = self.session.cli("turn")
        self.assertEqual(report["code"], "unverified_client")
        self.assertEqual(report["next"], "ask_before_adaptation")
        self.assertEqual(report["sha256"], self.digest)
        self.assertNotIn(str(self.exe.parent), str(report))
        self.k.K32EnumProcessModules.assert_not_called()
        self.k.ReadProcessMemory.assert_not_called()
        self.k.CloseHandle.assert_called_once()
        self.assertIsNone(self.session.game)
        self.assertIsNone(self.session.bridge)

    def test_distinguish_startup_conditions(self):
        with patch.object(self.windows.user32, "FindWindowW", return_value=0):
            self.assertEqual(self.session.cli("turn")["code"], "no_window")
        self.k.OpenProcess.assert_not_called()
        with patch.object(self.k, "OpenProcess", side_effect=PermissionError):
            self.assertEqual(self.session.cli("turn")["code"], "access_denied")
        self.exe = self.exe.with_name("unrelated.exe")
        self.assertEqual(self.session.cli("turn")["code"], "wrong_process")
        self.k.ReadProcessMemory.assert_not_called()

    def test_mcp_reports_blocker_without_acknowledging_actions(self):
        result = self.rpc("turn")
        self.assertFalse(result["isError"])
        report = json.loads(result["content"][0]["text"])
        self.assertEqual(report, self.session.cli("turn"))
        for action in ("turn go", "act pause", "play go", "ending"):
            result = self.rpc(action)
            self.assertTrue(result["isError"])
            self.assertEqual(json.loads(result["content"][0]["text"]), report)
        self.k.ReadProcessMemory.assert_not_called()

    def test_probe_is_scoped_to_the_selected_executable(self):
        with self.assertRaises(GameError):
            self.session.cli("probe")
        self.k.OpenProcess.assert_not_called()
        self.exe.write_bytes(b"changed while waiting")
        with self.assertRaises(ClientIssue) as error:
            self.session.cli("probe " + self.digest)
        self.assertEqual(error.exception.report["code"], "client_changed")
        self.k.ReadProcessMemory.assert_not_called()
        self.k.CloseHandle.assert_called_once()

    def test_probe_never_enables_input_or_persists_a_reader(self):
        with (
            patch("frostpunk.city.City") as city,
            patch("frostpunk.memory._Reader.system", return_value=1),
            patch("fp.Bridge") as bridge,
        ):
            city.return_value.time = 1
            city.return_value.paused.return_value = True
            city.return_value.resources.return_value = {"煤": 0}
            result = self.session.cli("probe " + self.digest)
            self.assertEqual(result["待核对"], {"暂停": True, "库存": {"煤": 0}})
            self.assertFalse(result["允许操作"])
            self.k.CloseHandle.assert_called_once()
            self.assertIsNone(self.session.game)
            with self.assertRaises(ClientIssue):
                self.session.cli("act pause")
            bridge.assert_not_called()

    def test_missing_city_closes_reader_and_allows_retry(self):
        with (
            patch("frostpunk.memory.BUILD", self.digest),
            patch("frostpunk.memory._Reader.system", return_value=0),
        ):
            self.assertEqual(self.session.cli("turn")["code"], "city_unavailable")
            self.k.CloseHandle.assert_called_once()
            with self.assertRaises(ClientIssue) as error:
                self.session.cli("probe " + self.digest)
            self.assertEqual(error.exception.report["code"], "sample_unavailable")
            self.assertEqual(self.k.CloseHandle.call_count, 2)
            with patch("fp.Bridge") as bridge, patch("frostpunk.turn.exclusive"):
                bridge.return_value.execute.return_value = {"暂停": True}
                self.assertEqual(self.session.cli("turn"), {"暂停": True})
                bridge.return_value.execute.assert_called_once_with("turn")
