"""Read-only adapter for Frostpunk Steam build 20303936, x64."""

import ctypes as C
import re
import struct
from contextlib import closing
from ctypes import wintypes as W
from hashlib import file_digest
from pathlib import Path

BUILD = "031dbfe529256b7bf532aa11bfaf8ef75ef0618aa0492a970e532566342ba19d"


class GameError(Exception):
    pass


class ClientIssue(GameError):
    """A connection outcome the host can resolve before trying a game command."""

    def __init__(self, code, message, **details):
        super().__init__(message)
        self.report = {"error": message, "code": code, **details}


class _Reader:
    def __init__(self, *, probe_sha=None):
        self.handle = None
        try:
            self._connect(probe_sha)
        except OSError as exc:
            self.close()
            if isinstance(exc, PermissionError) or getattr(exc, "winerror", None) == 5:
                raise ClientIssue(
                    "access_denied", "当前会话无权读取游戏进程或文件"
                ) from exc
            raise ClientIssue(
                "client_io",
                "读取游戏进程或文件失败",
                winerror=getattr(exc, "winerror", None),
            ) from exc
        except BaseException:
            self.close()
            raise

    def _connect(self, probe_sha):
        if not hasattr(C, "windll") or C.sizeof(C.c_void_p) != 8:
            raise ClientIssue("environment", "实机连接需要 Windows 和 64 位 Python")
        u, k = C.windll.user32, C.windll.kernel32
        u.SetProcessDPIAware()
        self.window = u.FindWindowW(None, "Frostpunk")
        pid = W.DWORD()
        if not self.window or not u.GetWindowThreadProcessId(self.window, C.byref(pid)):
            raise ClientIssue("no_window", "未找到 Frostpunk 游戏窗口")
        self.pid = pid.value
        k.OpenProcess.restype = W.HANDLE
        self.handle = W.HANDLE(k.OpenProcess(0x1010, False, pid))
        if not self.handle:
            raise C.WinError()
        name, size = C.create_unicode_buffer(1024), W.DWORD(1024)
        if not k.QueryFullProcessImageNameW(self.handle, 0, name, C.byref(size)):
            raise C.WinError()
        path = Path(name.value)
        if path.name.lower() != "frostpunk.exe":
            raise ClientIssue("wrong_process", "窗口所属进程与 Frostpunk.exe 不符")
        with path.open("rb") as exe:
            digest = file_digest(exe, "sha256").hexdigest()
        if probe_sha is not None:
            if digest != probe_sha:
                raise ClientIssue("client_changed", "探测对象已变化，请重新检查连接")
        elif digest != BUILD:
            raise ClientIssue(
                "unverified_client",
                "当前客户端尚未验证，未读取游戏状态",
                sha256=digest,
                next="ask_before_adaptation",
            )
        base, count = C.c_void_p(), W.DWORD()
        if not k.K32EnumProcessModules(self.handle, C.byref(base), 8, C.byref(count)):
            raise C.WinError()
        self.base = base.value
        self.types = {}

    def close(self):
        if self.handle:
            C.windll.kernel32.CloseHandle(self.handle)
            self.handle = None

    def read(self, addr, n):
        if not 0x10000 < addr < 2**47 or not 0 < n <= 2**21:
            return b""
        buf = C.create_string_buffer(n)
        if C.windll.kernel32.ReadProcessMemory(
            self.handle, C.c_void_p(addr), buf, n, None
        ):
            return buf.raw
        return b""

    def require(self, addr, n):
        for _ in range(2):
            data = self.read(addr, n)
            if len(data) == n:
                return data
        raise GameError("游戏数据暂不可读")

    def value(self, addr, fmt="Q"):
        return struct.unpack("<" + fmt, self.require(addr, struct.calcsize("<" + fmt)))[
            0
        ]

    def num(self, addr, fmt="Q"):
        data = self.read(addr, struct.calcsize("<" + fmt))
        return struct.unpack("<" + fmt, data)[0] if data else 0

    def string(self, addr):
        return self.read(addr, 192).split(b"\0")[0].decode("utf-8", "replace")

    def name(self, addr):
        return self.string(self.num(addr))

    def global_ptr(self, offset):
        return self.num(self.base + offset)

    def system(self, index):
        return self.global_ptr(0x2B8D460 + index * 32)

    def classname(self, obj):
        vt = self.num(obj)
        if vt not in self.types:
            name = ""
            if self.base < vt < self.base + 0x4000000:
                desc = self.num(self.num(vt - 8) + 12, "I")
                if desc:
                    name = self.string(self.base + desc + 16).split("@")[0][4:]
            self.types[vt] = name
        return self.types[vt]

    def array(self, addr, stride, limit=4096):
        p, n = self.num(addr), self.num(addr + 8, "I")
        if p and 0 < n <= limit:
            yield from range(p, p + n * stride, stride)


class Game(_Reader):
    """Only a verified client can be attached to a gameplay session."""

    def __init__(self):
        super().__init__()


def probe(digest):
    """One consented, read-only sample. Never bind this reader to a session."""
    from .city import City

    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise GameError("probe 需要本次连接返回的完整 sha256")
    with closing(_Reader(probe_sha=digest)) as reader:
        try:
            city = City(reader)
            paused = city.paused()
            resources = city.resources()
            if reader.system(4) != city.time:
                raise GameError("采样期间场景变化")
        except GameError as exc:
            raise ClientIssue(
                "sample_unavailable", "未能核对城市状态", reason=str(exc)
            ) from exc
    return {"待核对": {"暂停": paused, "库存": resources}, "允许操作": False}
