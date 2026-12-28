"""Offline handoff for Frostpunk agents. Never connects to the game."""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCENARIOS = {
    "新家": "new-home",
    "方舟": "the-arks",
    "难民": "refugees",
    "冬日之家陨落": "winterhome",
    "最后的秋天": "last-autumn",
    "帝国的边界": "on-the-edge",
}
LESSONS = {
    "mechanic": "机制与证据",
    "surprise": "意外收获",
    "mistake": "失误与改法",
    "tool": "工具缺口",
    "transfer": "可迁移的判断",
}
FIELDS = ("阶段", "局势", "选择", "依据", "结果")


def scenario(value):
    name = SCENARIOS.get(value, value)
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name):
        raise ValueError("使用已知剧情中文名或英文短名，如 the-arks")
    return name


def line(value):
    value = " ".join(value.split())
    if not 1 <= len(value) <= 200:
        raise ValueError("每项用 1–200 字，细节留给专题记录")
    return value


def load_active():
    path = ROOT / ".local/handoff.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


def save_active(state):
    path = ROOT / ".local/handoff.json"
    path.parent.mkdir(exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def require_run(run):
    state = load_active()
    if not state or state["id"] != run:
        raise ValueError("战役编号与当前交接不符，请先看 brief")
    return state


def runs(name):
    base = ROOT / "campaigns"
    pattern = re.compile(re.escape(name) + r"-([0-9]{3,})")
    return sorted(
        (int(match[1]), path)
        for path in base.glob(name + "-*")
        if path.is_dir() and (match := pattern.fullmatch(path.name))
    )


def brief(name):
    path = ROOT / "knowledge/scenarios" / (name + ".md")
    if not path.exists():
        path = path.with_name("unknown.md")
    parts = [f"剧情 {name}", path.read_text(encoding="utf-8").strip()[:700]]
    active = load_active()
    if active and active["id"].rsplit("-", 1)[0] == name:
        parts.append(f"交接 {active['id']}（先用 turn 对照实机）")
        parts.append(active["checkpoint"] or "暂无检查点")
        if active["notes"]:
            last = active["notes"][-1]
            parts.append(
                f"最近决策 {last['阶段']} · {last['选择']} → {last['结果']}"[:245]
            )
    for _, folder in reversed(runs(name)):
        summary = folder / "summary.md"
        if summary.is_file():
            head = summary.read_text(encoding="utf-8").split("\n## ", 1)[0].strip()
            parts.extend((head[:460], f"详见 campaigns/{folder.name}/summary.md"))
            if (folder / "review.json").is_file():
                parts.append(f"上局工具统计：python handoff.py review {folder.name}")
            break
    return "\n".join(parts)


def find_entries(term, name=None):
    """Search shared sections by default. Include only explicitly scoped cases."""

    def entries():
        files = sorted((ROOT / "knowledge").glob("*.md"))
        if name:
            files.append(ROOT / "knowledge/scenarios" / (name + ".md"))
        for path in files:
            if path.is_file():
                for section in path.read_text(encoding="utf-8").split("\n## ")[1:]:
                    yield path.relative_to(ROOT).as_posix(), section.strip()
        if name:
            for _, folder in reversed(runs(name)):
                summary = folder / "summary.md"
                if summary.is_file():
                    for part in summary.read_text(encoding="utf-8").split("\n## "):
                        yield folder.name + "/summary", part.strip()
                log = folder / "decisions.jsonl"
                if not log.exists():
                    continue
                with log.open(encoding="utf-8") as stream:
                    for raw in stream:
                        row = json.loads(raw)
                        yield (
                            folder.name + "/decisions",
                            " · ".join(row[k] for k in FIELDS),
                        )

    words = term.casefold().split()
    # One excerpt per topic or campaign. Prefer the concrete decision over
    # the same fact retold in a campaign summary.
    best = {}
    for source, body in entries():
        text = body.casefold()
        if not body or not all(w in text for w in words):
            continue
        title = text.splitlines()[0].split(" · ")[0]
        score = 2 * sum(w in title for w in words)
        if source.endswith("/decisions"):
            # Match the dilemma and chosen intervention ahead of passing mentions.
            context = " · ".join(text.split(" · ")[1:3])
            score += 2 + sum(w in context for w in words) / 2
        score += min(3, sum(text.count(w) for w in words)) / 10
        group = source if source.startswith("knowledge/") else source.split("/")[0]
        if group not in best or score > best[group][0]:
            best[group] = (score, f"[{source}] {body[:330]}")
    hits = sorted(best.values(), key=lambda hit: -hit[0])
    return (
        "\n\n".join(body for _, body in hits[:3]) or "没有匹配记录，按待验证问题处理。"
    )


def start(name):
    active = load_active()
    if active:
        raise ValueError(f"已有交接 {active['id']}，请接续或先归档该局")
    number = max((i for i, _ in runs(name)), default=0) + 1
    run = f"{name}-{number:03}"
    log = ROOT / ".local/calls.jsonl"
    offset = log.stat().st_size if log.is_file() else 0
    save_active({"id": run, "offset": offset, "checkpoint": "", "notes": []})
    return run


def issue_kind(error):
    for kind, pattern in (
        (
            "选址与道路",
            "指定区内已安排|没有安全地块|地块不可用|道路没有扣除|道路端点|区域预览",
        ),
        (
            "导航与暂停",
            "需要返回城市主界面|请先 pause|没有可安全退出|请先退出菜单|推进要求已暂停|无法自动返回城市",
        ),
        ("建筑遮挡", "目标建筑被遮挡|未选中指定建筑"),
        ("选项与命名", "请按实际法律名称|技能不可用|当前不可建造|不可用或不唯一"),
        ("切场与中断", "未确认暂停|切换|中断|失效"),
    ):
        if re.search(pattern, str(error)):
            return kind
    return "其他"


def review(state):
    """Summarise only calls made after this explicit start, without copying payloads."""
    stats = Counter()
    dates = []
    failed = Counter()
    friction = Counter()
    totals = Counter()
    audit = Counter()
    log = ROOT / ".local/calls.jsonl"
    if log.is_file():
        if log.stat().st_size < state["offset"]:
            return "原日志已截断，请手动核对本局证据"
        with log.open("rb") as stream:
            stream.seek(state["offset"])
            for raw in stream:
                try:
                    row = json.loads(raw)
                    payload = json.loads(row["result"])
                except (ValueError, TypeError, KeyError):
                    stats["坏行"] += 1
                    continue
                cmd = str(row.get("cmd", ""))
                if cmd.startswith("choice "):
                    audit["已点击选项"] += 1
                    continue
                stats["记录"] += 1
                audit["显式返回步骤"] += sum(
                    s.strip() == "back" for s in cmd.removeprefix("play ").split(";")
                )
                if not isinstance(payload, dict):
                    continue
                if "中断于" in payload:
                    audit["事件中断" if "选项" in payload else "其他等待中断"] += 1
                if payload.get("接续"):
                    audit["可恢复"] += 1
                if cmd == "play go":
                    audit["请求恢复"] += 1
                if "error" in payload:
                    category = issue_kind(payload["error"])
                    friction[category] += 1
                    if isinstance(row.get("ms"), int):
                        totals[category] += row["ms"]
                    stats["错误"] += 1
                    command = str(row.get("cmd", "")).split()
                    if command and command[0] in (
                        "turn",
                        "act",
                        "play",
                        "choose",
                        "map",
                        "blueprint",
                        "construct",
                        "forecast",
                        "compare",
                    ):
                        failed[command[0]] += 1
                stats["事件返回"] += int("事件" in payload)
                stamp = payload.get("时")
                if isinstance(stamp, str) and re.fullmatch(r"D\d+ \d{2}:\d{2}", stamp):
                    dates.append(stamp)
    return json.dumps(
        {
            "战役": state["id"],
            "决策条数": len(state["notes"]),
            "检查点": state["checkpoint"],
            "日志片段": dict(stats),
            "可见时点首尾": [dates[0], dates[-1]] if dates else [],
            "报错入口": dict(failed),
            "操作统计": dict(audit),
            "问题分布": [
                {"类别": k, "次数": v, "相关调用秒": round(totals[k] / 1000, 2)}
                for k, v in friction.most_common()
            ],
            "待提炼": list(LESSONS.values()),
        },
        ensure_ascii=False,
    )


def finish(state, args):
    run = state["id"]
    if not re.fullmatch(r"[a-z][a-z0-9-]*-[0-9]{3,}", run):
        raise ValueError("战役编号格式错误")
    summary = [f"# {run}", line(args.outcome), f"下局先看 {line(args.transfer)}"]
    for key, title in LESSONS.items():
        if key != "transfer":
            summary.extend((f"## {title}", line(getattr(args, key))))
    folder = ROOT / "campaigns" / run
    folder.mkdir(parents=True, exist_ok=False)
    with (folder / "decisions.jsonl").open("x", encoding="utf-8") as stream:
        for note in state["notes"]:
            stream.write(json.dumps(note, ensure_ascii=False) + "\n")
    (folder / "summary.md").write_text("\n\n".join(summary) + "\n", encoding="utf-8")
    report = review(state)
    if report.startswith("{"):
        data = json.loads(report)
        data.pop("检查点")
        data.pop("待提炼")
        (folder / "review.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    (ROOT / ".local/handoff.json").unlink()
    return f"已归档 campaigns/{run}。按 SKILL.md 合并或修正知识条目。"


def main(argv=None):
    parser = argparse.ArgumentParser(description="离线查询与战役交接，不连接游戏")
    sub = parser.add_subparsers(dest="action", required=True)
    for action, desc in (
        ("brief", "取剧情摘要和当前检查点"),
        ("start", "新建本地战役记录"),
    ):
        sub.add_parser(action, help=desc).add_argument(
            "scenario", nargs="?" if action == "brief" else None
        )
    query = sub.add_parser("find", help="搜索共通知识，可附加指定剧情及案例")
    query.add_argument("term", type=line)
    query.add_argument("--scenario")
    for action, desc in (
        ("checkpoint", "更新接力摘要"),
        ("note", "记录关键取舍"),
        ("review", "汇总本局日志与复盘问题"),
        ("finish", "归档人工提炼的战役经验"),
    ):
        cmd = sub.add_parser(action, help=desc)
        cmd.add_argument("run")
        if action == "checkpoint":
            cmd.add_argument("text", type=line)
        if action == "note":
            for field in FIELDS:
                cmd.add_argument(field, type=line)
        if action == "finish":
            cmd.add_argument("outcome", type=line)
            for key, title in LESSONS.items():
                cmd.add_argument("--" + key, required=True, type=line, help=title)
    args = parser.parse_args(argv)
    try:
        if args.action == "brief":
            if not args.scenario:
                active = load_active()
                if not active:
                    return "没有进行中的交接。用 brief 剧情名查询开局指引。"
                return brief(scenario(active["id"].rsplit("-", 1)[0]))
            return brief(scenario(args.scenario))
        if args.action == "find":
            return find_entries(
                args.term, scenario(args.scenario) if args.scenario else None
            )
        if args.action == "start":
            return start(scenario(args.scenario))
        if args.action == "review" and re.fullmatch(
            r"[a-z][a-z0-9-]*-[0-9]{3,}", args.run
        ):
            report = ROOT / "campaigns" / args.run / "review.json"
            if report.is_file():
                return report.read_text(encoding="utf8").strip()
        state = require_run(args.run)
        if args.action == "review":
            return review(state)
        if args.action == "finish":
            return finish(state, args)
        if args.action == "checkpoint":
            state["checkpoint"] = args.text
        new_note = None
        if args.action == "note":
            note = {field: getattr(args, field) for field in FIELDS}
            if note not in state["notes"]:
                state["notes"].append(note)
                new_note = note
        save_active(state)
        if new_note and (ROOT / ".local/recordings/current.json").is_file():
            try:
                import rec

                rec.mark_decision(state["id"], new_note)
            except (ImportError, OSError, KeyError, TypeError, ValueError):
                return f"已记录 {args.run}，录制标记写入失败"
        return "已记录 " + state["id"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(main())
