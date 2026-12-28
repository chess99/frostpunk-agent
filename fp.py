"""Frostpunk CLI and newline-delimited MCP stdio server."""

import json
import sys
import time
from pathlib import Path

from bridge import HELP, Bridge, changes
from memory import Game, GameError


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


class Session:
    def __init__(self):
        self.bridge = None
        self.game = None

    def close(self):
        if self.game:
            self.game.close()
        self.game = None
        self.bridge = None

    def call(self, cmd):
        from metrics import record

        if cmd.partition(" ")[0] not in (
            "act",
            "turn",
            "play",
            "choose",
            "forecast",
            "blueprint",
            "construct",
            "map",
            "compare",
        ):
            return self.dispatch(cmd)
        start = time.monotonic()
        try:
            result = self.dispatch(cmd)
        except (OSError, GameError, ValueError, ArithmeticError) as exc:
            record(cmd, start, encode({"error": str(exc)}))
            raise
        record(cmd, start, encode(result))
        return result

    def dispatch(self, cmd):
        if cmd == "names":
            from actions import NAMES

            return NAMES
        if cmd == "help":
            return HELP
        if cmd == "ending":
            from ending import collect

            game = Game()
            try:
                return collect(game) or {"阶段": "未检测到结算字幕"}
            finally:
                game.close()
        if not self.bridge:
            self.game = Game()
            self.bridge = Bridge(self.game)
        from turn import exclusive

        if cmd.split()[:1] and cmd.split()[0] in (
            "brief",
            "events",
            "delta",
            "panel",
            "teams",
            "research",
            "techs",
            "heating",
            "buildings",
            "deposits",
            "laws",
            "watch",
        ):
            return self.bridge.execute(cmd)
        with exclusive(self.game.pid):
            try:
                return self.bridge.execute(cmd)
            except GameError:
                if (
                    (
                        not self.game.system(4)
                        or self.game.system(4) != self.bridge.city.time
                    )
                    and cmd.strip()
                    and cmd.split()[0] in ("run", "turn", "play", "choose", "act")
                ):
                    from ending import collect

                    summary = collect(self.game)
                    if summary:
                        self.close()
                        return summary
                raise

    def cli(self, cmd):
        if cmd not in ("brief", "delta"):
            return self.call(cmd)
        now = self.call("brief")
        game = self.game
        cache = Path(__file__).resolve().parent / ".local" / "last.json"
        key = f"{game.pid}:{self.bridge.city.time}"
        prior = {}
        try:
            item = json.loads(cache.read_text(encoding="utf-8"))
            if (
                isinstance(item, dict)
                and item.get("key") == key
                and isinstance(item.get("brief"), dict)
            ):
                prior = item["brief"]
        except (OSError, ValueError):
            pass
        try:
            cache.parent.mkdir(exist_ok=True)
            cache.write_text(encode({"key": key, "brief": now}), encoding="utf-8")
        except OSError:
            if cmd == "delta":
                raise
        return changes(prior, now) if cmd == "delta" else now

    def rpc(self, req):
        if not isinstance(req, dict):
            return {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request"},
            }
        if "id" not in req:
            return None
        out = {"jsonrpc": "2.0", "id": req["id"]}
        params = req.get("params", {})
        method = req.get("method")
        if not isinstance(params, dict):
            out["error"] = {"code": -32602, "message": "Invalid params"}
        elif method == "initialize":
            version = params.get("protocolVersion")
            out["result"] = {
                "protocolVersion": version
                if version in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
                else "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "frostpunk", "version": "0.1.0"},
            }
        elif method == "ping":
            out["result"] = {}
        elif method == "tools/list":
            out["result"] = {
                "tools": [
                    {
                        "name": "frostpunk",
                        "description": HELP,
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "cmd": {"type": "string", "maxLength": 16384}
                            },
                            "required": ["cmd"],
                            "additionalProperties": False,
                        },
                    }
                ]
            }
        elif method == "tools/call":
            args = params.get("arguments")
            if (
                params.get("name") != "frostpunk"
                or not isinstance(args, dict)
                or not isinstance(args.get("cmd"), str)
            ):
                out["error"] = {"code": -32602, "message": "Expected frostpunk(cmd)"}
            else:
                try:
                    value = encode(self.call(args["cmd"]))
                    failed = False
                except (OSError, GameError, ValueError, ArithmeticError) as exc:
                    value = str(exc)
                    failed = True
                    self.close()
                out["result"] = {
                    "content": [{"type": "text", "text": value}],
                    "isError": failed,
                }
        else:
            out["error"] = {"code": -32601, "message": "Method not found"}
        return out

    def serve(self):
        for line in sys.stdin:
            try:
                reply = self.rpc(json.loads(line))
            except json.JSONDecodeError:
                reply = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Parse error"},
                }
            if reply is not None:
                print(encode(reply), flush=True)


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    session = Session()
    try:
        cmd = " ".join(sys.argv[1:]) or "brief"
        if cmd == "mcp":
            session.serve()
        elif cmd in ("act -", "turn -", "forecast -"):
            print(encode(session.call(cmd[:-1] + sys.stdin.read(16385))))
        elif cmd == "help":
            print(HELP)
        else:
            print(encode(session.cli(cmd)))
    except (OSError, GameError, ValueError) as exc:
        print(encode({"error": str(exc)}))
        return 1
    finally:
        session.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
