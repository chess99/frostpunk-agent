"""Local, window-only recording for Frostpunk and Codex (Windows 11 x64)."""

import argparse
import ctypes as C
import hashlib
import json
import os
import shutil
import subprocess as sp
import sys
import threading
import time
from contextlib import ExitStack, contextmanager, suppress
from ctypes import wintypes as W
from datetime import datetime, timezone
from pathlib import Path

from capture.encoding import audio_options, choose_codec, game_size, video_options

ROOT = Path(__file__).resolve().parent
BASE = ROOT / ".local" / "recordings"
CURRENT = BASE / "current.json"
LOG = ROOT / ".local" / "calls.jsonl"
HIDDEN = getattr(sp, "CREATE_NO_WINDOW", 0)
APPS = {"game": {"frostpunk.exe"}, "codex": {"codex.exe", "chatgpt.exe"}}
TRACKS = {"game": "mkv", "codex": "mkv", "audio": "m4a"}


def write(path, data):
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    for attempt in range(10):
        try:
            tmp.replace(path)
            break
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.015)


def read(path):
    for attempt in range(10):
        try:
            return json.loads(path.read_text(encoding="utf8"))
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.015)


def windows():
    """Select by owning process, never by a substring of a browser tab title."""
    u, k = C.windll.user32, C.windll.kernel32
    u.SetProcessDPIAware()
    k.OpenProcess.restype = W.HANDLE
    found = []

    @C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def visit(hwnd, _):
        if not u.IsWindowVisible(hwnd):
            return True
        pid = W.DWORD()
        u.GetWindowThreadProcessId(hwnd, C.byref(pid))
        h = W.HANDLE(k.OpenProcess(0x1000, False, pid))
        if not h:
            return True
        buf = C.create_unicode_buffer(1024)
        try:
            if not k.QueryFullProcessImageNameW(h, 0, buf, C.byref(W.DWORD(len(buf)))):
                return True
        finally:
            k.CloseHandle(h)
        exe = Path(buf.value).name.lower()
        for key, allowed in APPS.items():
            if exe not in allowed:
                continue
            size = W.RECT()
            u.GetClientRect(hwnd, C.byref(size))
            if size.right < 320 or size.bottom < 200:
                continue
            found.append(
                {
                    "track": key,
                    "hwnd": hwnd,
                    "pid": pid.value,
                    "exe": exe,
                    "width": size.right // 2 * 2,
                    "height": size.bottom // 2 * 2,
                    "minimized": bool(u.IsIconic(hwnd)),
                }
            )
        return True

    u.EnumWindows(visit, 0)
    return found


def select(found, track, hwnd=None):
    matches = [
        a for a in found if a["track"] == track and (not hwnd or hwnd == a["hwnd"])
    ]
    if len(matches) != 1:
        raise ValueError(
            f"{track} 匹配 {len(matches)} 个窗口。用 doctor 检查并指定 --{track}-hwnd"
        )
    if matches[0]["minimized"]:
        raise ValueError(f"{track} 已最小化，请还原")
    return matches[0]


def alive(target):
    u = C.windll.user32
    pid = W.DWORD()
    hwnd = target["hwnd"]
    u.GetWindowThreadProcessId(hwnd, C.byref(pid))
    return (
        pid.value == target["pid"] and u.IsWindowVisible(hwnd) and not u.IsIconic(hwnd)
    )


def audio_exe():
    source = ROOT / "capture" / "ProcessAudio.cs"
    name = "audio-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16] + ".exe"
    exe = ROOT / ".local" / "record-tools" / name
    if not exe.is_file():
        exe.parent.mkdir(exist_ok=True, parents=True)
        csc = (
            Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        )
        sp.run(
            [str(csc), "/nologo", "/platform:x64", "/out:" + str(exe), str(source)],
            check=True,
            creationflags=HIDDEN,
        )
    return str(exe)


def check_env():
    if sys.platform != "win32" or sys.getwindowsversion().build < 20348:
        raise ValueError("需要 Windows 11 或支持按进程回环的 Windows 版本")
    for app in ("ffmpeg", "ffprobe"):
        if not shutil.which(app):
            raise ValueError(f"找不到 {app}")
    features = sp.check_output(
        ["ffmpeg", "-hide_banner", "-h", "filter=gfxcapture"],
        stderr=sp.STDOUT,
        creationflags=HIDDEN,
    )
    if b"hwnd" not in features:
        raise ValueError("FFmpeg 缺少支持 hwnd 的 gfxcapture")
    return audio_exe()


def parts(folder, track, seconds):
    ext = TRACKS[track]
    return [
        "-f",
        "segment",
        "-segment_time",
        str(seconds),
        "-reset_timestamps",
        "1",
        "-segment_list",
        str(folder / (track + ".ffconcat")),
        "-segment_list_type",
        "ffconcat",
        str(folder / (track + "-%04d." + ext)),
    ]


def window_source(target, fps):
    return (
        f"gfxcapture=hwnd={target['hwnd']}:capture_cursor={int(target['track'] == 'game')}:"
        f"capture_border=0:width={target['width']}:height={target['height']}:"
        f"resize_mode=scale_aspect:max_framerate={fps}"
    )


def video_args(target, folder, segment, fps, codec):
    name = target["track"]
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-nostats",
        "-stats_period",
        "0.5",
        "-progress",
        str(folder / (name + ".progress")),
        "-f",
        "rawvideo",
        "-pixel_format",
        "nv12",
        "-video_size",
        f"{target['width']}x{target['height']}",
        "-framerate",
        str(fps),
        "-i",
        "pipe:0",
        "-an",
        *video_options(name, fps, codec),
        "-force_key_frames",
        f"expr:gte(t,n_forced*{segment})",
    ]
    return cmd + parts(folder, name, segment)


class RecordStack(ExitStack):
    """Only the processes started here belong to the job, never the recorded apps."""

    def __enter__(self):
        if C.sizeof(C.c_void_p) != 8:
            raise ValueError("需要 64 位 Python")
        k = C.windll.kernel32
        k.CreateJobObjectW.restype = W.HANDLE
        self.job = W.HANDLE(k.CreateJobObjectW(None, None))
        if not self.job:
            raise C.WinError()
        # x64 JOBOBJECT_EXTENDED_LIMIT_INFORMATION, BasicLimitInformation.LimitFlags
        limits = C.create_string_buffer(144)
        W.DWORD.from_buffer(
            limits, 16
        ).value = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k.SetInformationJobObject(self.job, 9, limits, C.sizeof(limits)):
            err = C.WinError()
            k.CloseHandle(self.job)
            raise err
        self.callback(k.CloseHandle, self.job)
        return self


def launch(stack, folder, name, args, stdin=sp.PIPE, stdout=sp.DEVNULL):
    log = stack.enter_context((folder / (name + ".log")).open("wb"))
    child = sp.Popen(args, stdin=stdin, stdout=stdout, stderr=log, creationflags=HIDDEN)
    if not C.windll.kernel32.AssignProcessToJobObject(
        stack.job, W.HANDLE(int(child._handle))
    ):
        err = C.WinError()
        child.kill()
        child.wait()
        raise err
    return child


class WindowClock:
    """Codex can stop presenting frames while covered. Cache only the last
    frame and encode on the shared clock, so EOF still finalizes the clip."""

    def __init__(self, stack, folder, target, encoder, origin, finish, fps):
        self.fps = fps
        self.origin = origin
        self.finish = finish
        self.frame = None
        self.updates = 0
        self.frame_bytes = target["width"] * target["height"] * 3 // 2
        self.encoder = encoder
        self.reader = launch(
            stack,
            folder,
            target["track"] + "-window",
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "warning",
                "-nostdin",
                "-filter_complex",
                window_source(target, fps) + ",hwdownload,format=bgra,format=nv12[v]",
                "-map",
                "[v]",
                "-fps_mode",
                "passthrough",
                "-an",
                "-c:v",
                "rawvideo",
                "-threads",
                "1",
                "-f",
                "rawvideo",
                "-flush_packets",
                "1",
                "pipe:1",
            ],
            stdin=sp.DEVNULL,
            stdout=sp.PIPE,
        )
        self.writer = threading.Thread(target=self.tick, daemon=True)
        threading.Thread(target=self.receive, daemon=True).start()
        self.writer.start()

    def receive(self):
        with self.reader.stdout as stream:
            while True:
                frame = stream.read(self.frame_bytes)
                if len(frame) != self.frame_bytes:
                    return
                self.frame = frame
                self.updates += 1

    def tick(self):
        i = 0
        try:
            with self.encoder.stdin as out:
                while True:
                    at = self.origin + i * 10**9 // self.fps
                    if self.finish is not None and at >= self.finish:
                        break
                    delay = (at - time.perf_counter_ns()) / 1e9
                    if delay > 0:
                        time.sleep(min(0.02, delay))
                    elif self.frame is not None:
                        out.write(self.frame)
                        i += 1
                    elif self.reader.poll() is not None:
                        break
                    else:
                        time.sleep(0.02)
        except (BrokenPipeError, OSError):
            return

    def close(self, end):
        self.finish = end
        if self.reader.poll() is None:
            self.reader.terminate()
        self.reader.wait(timeout=3)
        self.writer.join(3)


def shutdown(children, end, clocks):
    for clock in clocks.values():
        clock.finish = end
    loopback = children.get("loopback")
    if loopback and loopback.poll() is None:
        with suppress(OSError, ValueError):
            loopback.stdin.write(f"{end // 100}\n".encode())
            loopback.stdin.close()
    for name in ("game", "codex"):
        if name in children and name not in clocks:
            children[name].stdin.close()
    for clock in clocks.values():
        with suppress(OSError, sp.TimeoutExpired):
            clock.close(end)
    deadline = time.monotonic() + 8
    for p in children.values():
        try:
            p.wait(timeout=max(0, deadline - time.monotonic()))
        except sp.TimeoutExpired:
            p.kill()
            p.wait()
        if p.stdin:
            p.stdin.close()


def tail(path):
    if not path.exists():
        return ""
    with path.open("rb") as f:
        f.seek(max(f.seek(0, 2) - 4096, 0))
        return f.read().decode("utf8", "replace")


def progress(folder, track):
    rows = tail(folder / (track + ".progress")).splitlines()
    last = next(
        (
            v[12:]
            for v in reversed(rows)
            if v.startswith("out_time_us=") and v[12:].isdigit()
        ),
        "0",
    )
    return int(last) / 1e6


def probe(path):
    result = sp.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_name,width,height,avg_frame_rate,sample_rate,channels",
            "-of",
            "json",
            str(path),
        ],
        check=False,
        capture_output=True,
        creationflags=HIDDEN,
        timeout=20,
    )
    if result.returncode:
        raise ValueError(f"媒体无法读取 {path.name}")
    meta = json.loads(result.stdout)
    return {
        "file": path.name,
        "bytes": path.stat().st_size,
        "seconds": float(meta["format"]["duration"]),
        **meta["streams"][0],
    }


def inspect(folder):
    result = {}
    for track, ext in TRACKS.items():
        if track == "audio" and (folder / "audio-0000.wav").exists():
            ext = "wav"  # Older recordings
        files = [probe(path) for path in sorted(folder.glob(track + "-*." + ext))]
        if not files:
            raise ValueError(f"{track} 无可读片段")
        for index, item in enumerate(files):
            if item["file"] != f"{track}-{index:04d}.{ext}" or item["seconds"] <= 0:
                raise ValueError(f"{track} 分段缺失或无效，检查第 {index} 段")
        result[track] = {
            "count": len(files),
            "duration": round(sum(v["seconds"] for v in files), 4),
            "bytes": sum(v["bytes"] for v in files),
            "files": files,
        }
    return result


def write_playlists(folder, media):
    # The concat demuxer can only seek reliably when every duration is known.
    for track, info in media.items():
        entries = "".join(
            f"file {item['file']}\nduration {item['seconds']:.6f}\n"
            for item in info["files"]
        )
        path = folder / f"{track}.ffconcat"
        temp = path.with_suffix(".tmp")
        temp.write_text("ffconcat version 1.0\n" + entries, encoding="ascii")
        temp.replace(path)


def trim_tail(folder, media, ms):
    """Round only excess encoder drain to the nearest complete video frame."""
    for name in ("game", "codex"):
        info = media[name]
        last = info["files"][-1]
        numerator, denominator = map(int, last["avg_frame_rate"].split("/"))
        if not denominator or not numerator:
            continue
        fps = numerator / denominator
        keep = round((ms / 1000 - info["duration"] + last["seconds"]) * fps)
        if keep < 1 or round(last["seconds"] * fps) <= keep:
            continue
        src = folder / last["file"]
        if shutil.disk_usage(folder).free < src.stat().st_size + 256 * 1024**2:
            continue
        dst = folder / (name + ".trim.mkv")
        sp.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-n",
                "-i",
                str(src),
                "-c",
                "copy",
                "-frames:v",
                str(keep),
                str(dst),
            ],
            check=True,
            creationflags=HIDDEN,
            timeout=90,
        )
        short = probe(dst)
        if abs(short["seconds"] - keep / fps) > 0.003:
            raise ValueError("尾帧校验失败，原片已保留")
        dst.replace(src)
        info["duration"] = round(
            info["duration"] - last["seconds"] + short["seconds"], 4
        )
        last["seconds"] = short["seconds"]
        info["bytes"] += short["bytes"] - last["bytes"]
        last["bytes"] = short["bytes"]


def cue(ms):
    s, milli = divmod(ms, 1000)
    return f"{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02},{milli:03}"


def mark(folder, state, text, **fields):
    stamp = time.perf_counter_ns()
    marker = {
        "type": "mark",
        "ms": max(0, round((stamp - state["qpc_ns"]) / 1e6)),
        "text": text,
        **fields,
    }
    write(folder / f"mark-{stamp}.json", marker)
    return marker


def mark_decision(run, note):
    """Mirror a new, explicitly authored campaign note during a live session."""
    folder, state = current()
    if state["status"] == "recording" and time.time() - state["heartbeat"] <= 10:
        mark(
            folder,
            state,
            f"{note['阶段']} · {note['选择']}",
            type="decision",
            run=run,
            reason=note["依据"],
            situation=note["局势"],
            outcome=note["结果"],
        )


def timeline(folder, state):
    """Only new domain calls. Never copy the app's conversation or old responses."""
    entries = []
    if LOG.exists():
        with LOG.open("rb") as f:
            f.seek(state["offset"])
            for raw in f:
                try:
                    row = json.loads(raw)
                    if "finished_qpc_ns" in row:
                        when = round((row["finished_qpc_ns"] - state["qpc_ns"]) / 1e6)
                    else:
                        when = round(1000 * (row["ts"] - state["epoch"]))
                    if when < 0 or when > state["duration_ms"]:
                        continue
                    data = json.loads(row["result"])
                    item = {
                        "ms": max(0, when - row["ms"]),
                        "type": "command",
                        "cmd": row["cmd"],
                        "end_ms": max(0, when),
                        "resolution_ms": 1 if "finished_qpc_ns" in row else 1000,
                    }
                    if isinstance(data, dict):
                        if data.get("时"):
                            item["game_time"] = data["时"]
                        if "error" in data:
                            item["error"] = True
                        if data.get("事件"):
                            item["event"] = str(data["事件"])[:220]
                            if data.get("选项"):
                                item["options"] = data["选项"]
                            if data.get("不可用"):
                                item["unavailable"] = data["不可用"]
                        if row["cmd"].startswith("choice ") and data.get("点击"):
                            item.update(
                                type="choice",
                                choice=data["点击"],
                                options=data["选项"],
                                unavailable=data.get("不可用", []),
                            )
                    entries.append(item)
                except (TypeError, KeyError, ValueError):
                    continue
    marks = sorted(
        (
            m
            for m in map(read, folder.glob("mark-*.json"))
            if 0 <= m["ms"] < state["duration_ms"]
        ),
        key=lambda x: x["ms"],
    )
    entries.extend(marks)
    entries.sort(key=lambda e: e["ms"])
    (folder / "events.jsonl").write_text(
        "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries),
        encoding="utf8",
    )
    subs = []
    for i, m in enumerate(marks):
        end = min(
            state["duration_ms"],
            m["ms"] + 5000,
            marks[i + 1]["ms"] if i + 1 < len(marks) else state["duration_ms"],
        )
        if end > m["ms"]:
            subs.append(f"{i + 1}\n{cue(m['ms'])} --> {cue(end)}\n{m['text']}\n\n")
    (folder / "markers.srt").write_text("".join(subs), encoding="utf8")
    from capture.decisions import export

    export(folder, entries, state["duration_ms"])


@contextmanager
def owner():
    import msvcrt

    BASE.mkdir(parents=True, exist_ok=True)
    with (BASE / "worker.lock").open("a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise ValueError("已有录制在进行") from exc
        yield


def publish(folder, state):
    state["heartbeat"] = time.time()
    write(folder / "session.json", state)
    if not CURRENT.is_file() or read(CURRENT)["id"] != folder.name:
        write(CURRENT, {"id": folder.name})


def capture(args, folder):
    audio = check_env()
    found = windows()
    targets = [select(found, t, getattr(args, t + "_hwnd")) for t in ("game", "codex")]
    if shutil.disk_usage(folder).free < 2 * 1024**3:
        raise ValueError("可用空间不足 2 GiB")
    targets[0] = game_size(targets[0])
    codec = choose_codec(args.codec, args.fps, targets)
    origin = time.perf_counter_ns() + 2_000_000_000
    epoch = time.time() + (origin - time.perf_counter_ns()) / 1e9
    end = origin + args.seconds * 10**9 if args.seconds else None
    state = {
        "id": folder.name,
        "epoch": epoch,
        "qpc_ns": origin,
        "targets": targets,
        "game_codec": codec,
        "game_fps": args.fps,
        "segment": args.segment,
        "status": "starting",
        "offset": LOG.stat().st_size if LOG.exists() else 0,
    }
    publish(folder, state)
    children = {}
    clocks = {}
    failure = None
    with RecordStack() as stack:
        try:
            children["loopback"] = launch(
                stack,
                folder,
                "loopback",
                [audio, str(targets[0]["pid"]), str(origin // 100), str(args.seconds)],
                stdout=sp.PIPE,
            )
            pipe = children["loopback"].stdout
            children["audio"] = launch(
                stack,
                folder,
                "audio",
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "warning",
                    "-f",
                    "s16le",
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    "-i",
                    "pipe:0",
                    *audio_options(),
                ]
                + parts(folder, "audio", args.segment),
                stdin=pipe,
            )
            pipe.close()
            for t, fps in zip(targets, (args.fps, 15)):
                children[t["track"]] = launch(
                    stack,
                    folder,
                    t["track"],
                    video_args(t, folder, args.segment, fps, codec),
                )
                clocks[t["track"]] = WindowClock(
                    stack, folder, t, children[t["track"]], origin, end, fps
                )
            tick = 0
            while True:
                now = time.perf_counter_ns()
                elapsed = (now - origin) / 1e9
                if end and now >= end:
                    state["reason"] = "duration"
                    break
                if any(clock.reader.poll() is not None for clock in clocks.values()):
                    raise RuntimeError("窗口采集异常退出")
                if (folder / "stop").exists():
                    state["reason"] = "requested"
                    break
                gone = [k for k, p in children.items() if p.poll() is not None]
                if gone and not (
                    end
                    and end - now < 200_000_000
                    and all(children[k].returncode == 0 for k in gone)
                ):
                    raise RuntimeError("录制进程提前退出 " + ",".join(gone))
                if not all(alive(t) for t in targets):
                    raise RuntimeError("目标窗口已关闭、最小化或被替换")
                if now >= tick:
                    tick = now + 500_000_000
                    free = shutil.disk_usage(folder).free
                    state["free_GiB"] = round(free / 1024**3, 1)
                    if free < 1024**3:
                        raise RuntimeError("剩余空间低于 1 GiB")
                    times = {t: progress(folder, t) for t in ("game", "codex")}
                    state["updates"] = {
                        name: clock.updates for name, clock in clocks.items()
                    }
                    state.update(seconds=round(max(0, elapsed), 2), encoded=times)
                    if min(times.values()) > 0 and "ready" in tail(
                        folder / "loopback.log"
                    ):
                        state["status"] = "recording"
                    if elapsed > 15 and state["status"] == "starting":
                        raise RuntimeError("采集未就绪，请检查窗口是否在渲染")
                    state["stale"] = [t for t, v in times.items() if elapsed - v > 8]
                    publish(folder, state)
                time.sleep(0.06)
        except (OSError, RuntimeError, ValueError, KeyboardInterrupt) as exc:
            failure = str(exc) or "录制中断"
        finally:
            now = time.perf_counter_ns()
            finish = min(end, now) if end else now
            state.update(
                status="finalizing", duration_ms=max(0, round((finish - origin) / 1e6))
            )
            state["updates"] = {name: clock.updates for name, clock in clocks.items()}
            with suppress(OSError):
                publish(folder, state)
            shutdown(children, finish, clocks)
    state["codes"] = {name: p.returncode for name, p in children.items()}
    try:
        publish(folder, state)
        timeline(folder, state)
        state["media"] = inspect(folder)
        if not failure:
            trim_tail(folder, state["media"], state["duration_ms"])
            write_playlists(folder, state["media"])
        state["bytes"] = sum(meta["bytes"] for meta in state["media"].values())
        state["tail_ms"] = {
            name: round(meta["duration"] * 1000 - state["duration_ms"])
            for name, meta in state["media"].items()
        }
        if any(abs(v) > 350 for v in state["tail_ms"].values()):
            failure = failure or "轨道时长异常，检查 session.json"
    except (OSError, KeyError, ValueError, sp.SubprocessError, IndexError) as exc:
        failure = failure or str(exc)
    if any(state["codes"].values()):
        failure = failure or "编码器异常退出，检查日志"
    state["status"] = "failed" if failure else "done"
    if failure:
        state["error"] = failure
    publish(folder, state)
    return summary(folder, state)


def summary(folder, state):
    return {
        "folder": str(folder),
        **{
            k: state[k]
            for k in (
                "status",
                "game_codec",
                "game_fps",
                "free_GiB",
                "bytes",
                "seconds",
                "duration_ms",
                "encoded",
                "stale",
                "tail_ms",
                "error",
            )
            if k in state
        },
    }


def current():
    if not CURRENT.exists():
        raise ValueError("没有录制记录")
    name = read(CURRENT)["id"]
    if Path(name).name != name or name in (".", ".."):
        raise ValueError("录制编号无效")
    folder = BASE / name
    return folder, read(folder / "session.json")


def command(args):
    if args.action == "doctor":
        return {
            "windows": windows(),
            "audio": check_env(),
            "free_GiB": shutil.disk_usage(ROOT).free // 1024**3,
        }
    if args.action in ("start", "record"):
        BASE.mkdir(exist_ok=True, parents=True)
        if args.action == "start":
            folder = BASE / datetime.now(timezone.utc).astimezone().strftime(
                "%Y%m%d-%H%M%S-%f"
            )
            folder.mkdir()
            cmd = [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                str(Path(__file__).resolve()),
                "record",
                "--folder",
                folder.name,
                "--fps",
                str(args.fps),
                "--codec",
                args.codec,
                "--seconds",
                str(args.seconds),
                "--segment",
                str(args.segment),
            ]
            for t in APPS:
                if getattr(args, t + "_hwnd"):
                    cmd.extend(["--" + t + "-hwnd", str(getattr(args, t + "_hwnd"))])
            with (folder / "worker.log").open("wb") as log:
                worker = sp.Popen(
                    cmd,
                    stdin=sp.DEVNULL,
                    stdout=log,
                    stderr=sp.STDOUT,
                    creationflags=HIDDEN | sp.CREATE_NEW_PROCESS_GROUP,
                )
            for _ in range(240):
                if (folder / "session.json").exists():
                    state = read(folder / "session.json")
                    if state["status"] in ("recording", "done", "failed"):
                        return summary(folder, state)
                if worker.poll() != None:
                    raise RuntimeError(tail(folder / "worker.log"))
                time.sleep(0.1)
            (folder / "stop").touch()
            raise RuntimeError("启动超时，已请求结束")
        with owner():
            if args.folder:
                folder = BASE / args.folder
                if (
                    folder.resolve().parent != BASE.resolve()
                    or (folder / "session.json").exists()
                ):
                    raise ValueError("目录已占用或无效")
            else:
                folder = BASE / datetime.now(timezone.utc).astimezone().strftime(
                    "%Y%m%d-%H%M%S-%f"
                )
                folder.mkdir()
            return capture(args, folder)
    folder, state = current()
    if args.action == "check":
        if state["status"] != "done":
            raise ValueError(state.get("error", "请等待录制成功结束"))
        media = inspect(folder)
        for track, info in media.items():
            listed = (
                (folder / f"{track}.ffconcat").read_text(encoding="utf8").splitlines()
            )
            names = [line[5:] for line in listed if line.startswith("file ")]
            if names != [item["file"] for item in info["files"]]:
                raise ValueError(f"{track} 分段与清单不符")
            if abs(info["duration"] * 1000 - state["duration_ms"]) > 350:
                raise ValueError(f"{track} 时长与录制时间不符")
        return media
    if args.action == "status":
        result = summary(folder, state)
        if (
            state["status"] in ("starting", "recording", "finalizing")
            and time.time() - state["heartbeat"] > 20
        ):
            result["status"] = "unresponsive"
        return result
    if (
        state["status"] not in ("starting", "recording")
        or time.time() - state["heartbeat"] > 10
    ):
        raise ValueError("当前没有活跃录制")
    if args.action == "mark":
        return mark(folder, state, args.text)
    (folder / "stop").touch()
    for _ in range(300):
        state = read(folder / "session.json")
        if state["status"] in ("done", "failed"):
            return summary(folder, state)
        time.sleep(0.1)
    raise RuntimeError("文件仍在收尾，请用 status 查询")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Frostpunk + Codex 本地双窗口录制")
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("record", "start"):
        p = sub.add_parser(action)
        p.add_argument(
            "--fps", type=int, choices=(30, 60), default=30, help="游戏帧率，默认 30"
        )
        p.add_argument(
            "--codec",
            choices=("auto", "av1", "h264"),
            default="auto",
            help="游戏编码，默认优先 AV1，显卡不支持时使用 H.264",
        )
        p.add_argument("--seconds", type=int, default=0)
        p.add_argument("--segment", type=int, default=900)
        p.add_argument("--game-hwnd", type=int)
        p.add_argument("--codex-hwnd", type=int)
        p.add_argument("--folder", help=argparse.SUPPRESS)
    for action in ("doctor", "status", "stop", "check"):
        sub.add_parser(action)
    sub.add_parser("mark").add_argument("text")
    args = parser.parse_args(argv)
    if args.action in ("record", "start") and (args.seconds < 0 or args.segment < 2):
        parser.error("时长不能为负，分段至少 2 秒")
    return args


def main():
    sys.stdout.reconfigure(encoding="utf8")
    args = parse_args()
    try:
        result = command(args)
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        return int(result.get("status") == "failed")
    except (OSError, RuntimeError, ValueError, KeyError, sp.SubprocessError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
