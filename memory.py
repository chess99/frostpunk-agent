"""Read-only adapter for Frostpunk Steam build 20303936, x64."""

import ctypes as C
import struct
from ctypes import wintypes as W
from hashlib import sha256
from pathlib import Path

BUILD = "031dbfe529256b7bf532aa11bfaf8ef75ef0618aa0492a970e532566342ba19d"


class GameError(Exception):
    pass


class Game:
    def __init__(self):
        u, k = C.windll.user32, C.windll.kernel32
        u.SetProcessDPIAware()
        self.window = u.FindWindowW(None, "Frostpunk")
        pid = W.DWORD()
        if not self.window or not u.GetWindowThreadProcessId(self.window, C.byref(pid)):
            raise GameError("Frostpunk not running")
        self.pid = pid.value
        k.OpenProcess.restype = W.HANDLE
        self.handle = W.HANDLE(k.OpenProcess(0x1010, False, pid))
        if not self.handle:
            raise C.WinError()
        name, size = C.create_unicode_buffer(1024), W.DWORD(1024)
        if not k.QueryFullProcessImageNameW(self.handle, 0, name, C.byref(size)):
            raise C.WinError()
        path = Path(name.value)
        if (
            path.name.lower() != "frostpunk.exe"
            or sha256(path.read_bytes()).hexdigest() != BUILD
        ):
            raise GameError("unsupported game build")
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
