"""Offline checks. Never bind to a running game."""

import ctypes
import json
import unittest
from ctypes import wintypes
from unittest.mock import Mock, patch

from fp import Session
from frostpunk.bridge import Bridge, changes
from frostpunk.city import City
from frostpunk.control import point
from frostpunk.memory import GameError
from frostpunk.panel import Panel, clean
from frostpunk.ui import Node, tree


def node(ptr, name, kind="UIButton", parent=None, text=""):
    return Node(ptr, kind, name, text, 9, 100, 100, 20, 20, parent)


class TestGame(unittest.TestCase):
    @patch("frostpunk.control.foreground")
    def test_mouse_uses_client_aspect_ratio(self, foreground):
        game = Mock(window=123)
        user = foreground.return_value
        user.WindowFromPoint.return_value = game.window

        def resize(_, ptr):
            rect = ctypes.cast(ptr, ctypes.POINTER(wintypes.RECT)).contents
            rect.right, rect.bottom = size
            return True

        user.GetClientRect.side_effect = resize
        for size in [(1280, 720), (1920, 1080), (2560, 1440)]:
            with self.subTest(size=size):
                pos = point(game, 640, 360)
                self.assertEqual((pos.x, pos.y), (size[0] // 2, size[1] // 2))
        size = (1920, 1200)
        with self.assertRaisesRegex(GameError, "16:9"):
            point(game, 640, 360)

    def test_ui_transform(self):
        root = node(1, "root")
        root.sx = root.sy = 0.5
        child = node(2, "tool", parent=root)
        child.dx = child.dy = -10
        self.assertEqual(child.center(), (150, 150))

    def test_projection(self):
        matrix = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
        self.assertEqual(City.project(matrix, 0, 0), (640, 360))
        self.assertIsNone(City.project(matrix, 1, 0))
        matrix[-1] = -1
        self.assertIsNone(City.project(matrix, 0, 0))

    def test_old_handle(self):
        game = Mock()
        game.global_ptr.return_value = 0
        game.num.return_value = 0
        game.classname.return_value = ""
        self.assertEqual(list(tree(game)), [])

    def test_delta(self):
        self.assertEqual(
            changes({"a": 1, "b": 3}, {"a": 1, "c": 0}), {"b": None, "c": 0}
        )
        self.assertEqual(changes({"煤": 5}, {"煤": 5}), {})

    def test_text(self):
        self.assertEqual(
            clean("5|_|/|_|10 |#color=ffcd00|危急|#defaultcolor|"), "5/10 危急"
        )

    def frame(self, nodes):
        city = Mock()
        city.ghost.return_value = None
        with patch("frostpunk.panel.tree", return_value=nodes):
            return Panel(city)

    def test_event_not_background(self):
        root = node(1, "FRAME", "UIElement")
        event = node(2, "EXT_DILEMMA_PANEL", "UIElement", root)
        option = node(3, "OPTION", parent=event)
        label = node(4, "TEXT", "UITextBox", option, "接受")
        p = self.frame(
            [root, event, option, label, node(5, "CONSTRUCTION_BUTTON", parent=root)]
        )
        self.assertEqual(p.mode, "event")
        token = p.choices()[0][0]
        self.assertIs(p.find(token), option)
        self.assertRaises(GameError, p.find, "CONSTRUCTION_BUTTON")
        label.text = "拒绝"
        self.assertRaises(
            GameError, self.frame([root, event, option, label]).find, token
        )

    def test_ambiguous(self):
        root = node(1, "EXT_CONSTRUCTION_PANEL", "UIElement")
        p = self.frame(
            [
                root,
                node(2, "BUILDING_BUTTON", parent=root),
                node(3, "BUILDING_BUTTON", parent=root),
            ]
        )
        self.assertRaises(GameError, p.find, "BUILDING_BUTTON")

    def test_no_input_while_running(self):
        bridge = Bridge(Mock())
        with (
            patch.object(bridge.city, "paused", return_value=False),
            patch.object(bridge, "frame", return_value=Mock(mode="city")),
            patch("frostpunk.bridge.click") as click,
        ):
            self.assertRaises(GameError, bridge.execute, "open build")
            click.assert_not_called()

    def test_warning_prevents_placement(self):
        b = Bridge(Mock())
        with (
            patch.object(b.city, "camera", return_value=()),
            patch.object(b.city, "project", return_value=(500, 250)),
            patch.object(b.city, "ghost", return_value=123),
            patch("frostpunk.placement.preview", return_value=False) as preview,
            patch.object(b, "frame", return_value=Mock()),
            patch("frostpunk.bridge.click") as click,
        ):
            self.assertFalse(b.place(2, 3)["已下单"])
            preview.assert_called_once_with(b.city, (500, 250), 123, False)
            click.assert_not_called()

    def test_modal_does_not_toggle_time(self):
        b = Bridge(Mock())
        with (
            patch.object(b.city, "paused", return_value=False),
            patch.object(b, "frame", return_value=Mock(mode="dialog")),
            patch("frostpunk.bridge.click") as click,
        ):
            self.assertTrue(b.pause()["等待事件"])
            click.assert_not_called()

    def test_mcp_protocol(self):
        s = Session()
        self.assertIsNone(s.rpc({"method": "notifications/initialized"}))
        self.assertEqual(
            s.rpc({"id": 1, "method": "tools/list"})["result"]["tools"][0]["name"],
            "frostpunk",
        )
        req = {
            "id": 3,
            "method": "tools/call",
            "params": {"name": "frostpunk", "arguments": {"cmd": "help"}},
        }
        self.assertIn("brief", json.loads(s.rpc(req)["result"]["content"][0]["text"]))
        self.assertIsNone(s.game)
        self.assertIn("error", s.rpc({"id": 4, "method": "tools/call", "params": {}}))
