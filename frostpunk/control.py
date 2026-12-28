"""Game-only input. Coordinates are in the engine's 1280x720 layout."""

import ctypes as C
import time
from ctypes import wintypes as W

from .memory import GameError


def foreground(game):
    u = C.windll.user32
    pid = W.DWORD()
    u.GetWindowThreadProcessId(game.window, C.byref(pid))
    if (
        pid.value != game.pid
        or u.GetForegroundWindow() != game.window
        or u.IsIconic(game.window)
    ):
        raise GameError("Frostpunk must be in foreground")
    if any(u.GetAsyncKeyState(k) & 0x8000 for k in (16, 17, 18, 27)):
        raise GameError("input cancelled by user")
    return u


def focus(game):
    u = C.windll.user32
    if u.IsIconic(game.window):
        u.ShowWindow(game.window, 9)
    u.SetForegroundWindow(game.window)
    time.sleep(0.25)
    foreground(game)
    return {"前台": True}


def point(game, x, y):
    u = foreground(game)
    r = W.RECT()
    u.GetClientRect(game.window, C.byref(r))
    if r.right * 9 != r.bottom * 16 or not (1 <= x < 1279 and 1 <= y < 719):
        raise GameError("outside 16:9 viewport")
    pt = W.POINT(round(x * r.right / 1280), round(y * r.bottom / 720))
    if (
        not u.ClientToScreen(game.window, C.byref(pt))
        or u.WindowFromPoint(pt) != game.window
    ):
        raise GameError("target occluded")
    return pt


def click(game, pos, hover=False, *, settle=None, guard=None):
    pt = point(game, *pos)
    u = foreground(game)
    if not u.SetCursorPos(pt.x, pt.y):
        raise GameError("cursor unavailable")
    time.sleep(0.055 if settle is not None else 0.13)
    if guard:
        guard()
    actual = W.POINT()
    u.GetCursorPos(C.byref(actual))
    now = point(game, *pos)
    if max(abs(actual.x - now.x), abs(actual.y - now.y)) > 3:
        raise GameError("pointer moved")
    if not hover:
        u.mouse_event(2, 0, 0, 0, 0)
        try:
            time.sleep(0.065)
        finally:
            u.mouse_event(4, 0, 0, 0, 0)
    time.sleep(settle if settle is not None else (0.55 if hover else 0.42))


def drag(game, start, end):
    """Right-drag the in-game law tree or frostland map."""
    click(game, start, True, settle=0.05)
    u = foreground(game)
    u.mouse_event(8, 0, 0, 0, 0)
    try:
        for i in range(1, 17):
            pt = point(game, *(a + round((b - a) * i / 16) for a, b in zip(start, end)))
            u.SetCursorPos(pt.x, pt.y)
            time.sleep(0.022)
    finally:
        u.mouse_event(16, 0, 0, 0, 0)
    time.sleep(0.5)


def key(game, keycode, hold=0.06, settle=0.4):
    u = foreground(game)
    scan = u.MapVirtualKeyW(keycode, 0)
    u.keybd_event(keycode, scan, 0, 0)
    try:
        time.sleep(hold)
    finally:
        u.keybd_event(keycode, scan, 2, 0)
    time.sleep(settle)
