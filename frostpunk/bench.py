"""Read-only A/B runner. Use the same paused city and view for both revisions."""

import json
import sys
from collections import Counter
from statistics import median
from time import perf_counter_ns, process_time_ns

from . import DATA


def main():
    legacy = "--legacy" in sys.argv
    if legacy:
        baseline = DATA / "baseline-5e6d8db"
        if not (baseline / "fp.py").exists():
            raise SystemExit("先导出 5e6d8db，见 docs/development.md")
        sys.path.insert(0, str(baseline))
    # Measure the same Game class that the selected revision of fp.py uses.
    from fp import Game, Session

    ss = Session()
    first = ss.call("brief")
    assert first["暂停"] and first["界面"] == "city"
    b = ss.bridge
    c = b.city
    if not legacy:
        from .signals import Signals

        sensor = Signals(c)

    def read():
        if legacy:
            panel = b.frame()
            return c.paused(), c.research(), panel.alerts(), c.resources(), c.teams()
        v = sensor.sample()
        return v.paused, v.research, list(v.alerts), v.resources, list(v.routes)

    gold = (first["暂停"], first["研究"], first["通知"], first["资源"], first["队伍"])
    read()
    samples = []
    for _ in range(40):
        t = perf_counter_ns()
        result = read()
        samples.append((perf_counter_ns() - t) / 1e6)
        if result != gold:
            raise ValueError((result, gold))
    stats = Counter()
    original = Game.read

    def measure(game, a, n):
        data = original(game, a, n)
        if 0x10000 < a < 2**47 and 0 < n <= 2**21:
            stats["rpm"] += 1
            stats["bytes"] += len(data)
            stats["failed"] += int(not data)
        return data

    Game.read = measure
    try:
        read()
        per = dict(stats)
        waits = []
        for _ in range(3):
            stats.clear()
            start = perf_counter_ns()
            cpu = process_time_ns()
            response = ss.call("watch 3")
            waits.append(
                {
                    **stats,
                    "wall_ms": round((perf_counter_ns() - start) / 1e6, 1),
                    "cpu_ms": round((process_time_ns() - cpu) / 1e6, 1),
                }
            )
            assert response.get("变化") == {} and response["暂停"]
    finally:
        Game.read = original
        ss.close()
    print(
        json.dumps(
            {
                "legacy": legacy,
                "day": first["日"],
                "time": first["时"],
                "p50_ms": median(samples),
                "p95_ms": sorted(samples)[37],
                "sample": per,
                "watch": waits,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
