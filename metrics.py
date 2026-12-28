"""Local measurements only. The optional tokenizer is never loaded by gameplay."""

import json
import os
import sys
import time
from collections import Counter
from contextlib import suppress
from pathlib import Path

DATA = Path(__file__).resolve().parent / ".local"
LOG = DATA / "calls.jsonl"


def record_choice(token, decision):
    """A guarded click can precede an error or a long cinematic. Log it separately."""
    options = decision["选项"]
    record(
        "choice " + token,
        time.monotonic(),
        json.dumps(
            {
                "事件": [s[:160] for s in decision["事件"][:4]],
                "选项": options,
                "不可用": decision.get("不可用", []),
                "点击": options.get(token, token),
            },
            ensure_ascii=False,
        ),
    )


def record(cmd, start, value):
    # Meter only the domain calls. No full snapshots, screenshots or model data.
    with suppress(OSError):
        DATA.mkdir(exist_ok=True)
        with LOG.open("a", encoding="utf8") as f:
            f.write(
                json.dumps(
                    {
                        "ts": int(time.time()),
                        "finished_qpc_ns": time.perf_counter_ns(),
                        "ms": round(1000 * (time.monotonic() - start)),
                        "cmd": cmd,
                        "result": value,
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n"
            )


def main():
    enc = None
    deps = DATA / "tokenbench"
    if (deps / "cache").is_dir():
        os.environ["TIKTOKEN_CACHE_DIR"] = str(deps / "cache")
        sys.path.insert(0, str(deps))
        import tiktoken

        enc = tiktoken.get_encoding("o200k_base")
    counts = Counter()
    if LOG.exists():
        for line in LOG.read_text(encoding="utf8").splitlines():
            row = json.loads(line)
            if row["cmd"].startswith("choice "):
                continue
            counts["调用"] += 1
            counts["毫秒"] += row["ms"]
            counts["返回字节"] += len(row["result"].encode())
            if enc:
                counts["指令Token"] += len(enc.encode_ordinary(row["cmd"]))
                counts["返回Token"] += len(enc.encode_ordinary(row["result"]))
    print(json.dumps(dict(counts), ensure_ascii=False))


if __name__ == "__main__":
    main()
