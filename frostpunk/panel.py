"""Reduce engine widgets to actionable, context-bound choices."""

import re
from hashlib import blake2s

from .memory import GameError
from .ui import tree

OPEN = {
    "build": "CONSTRUCTION_BUTTON",
    "tech": "TECHNOLOGY_BUTTON",
    "law": "SOCIOTECH_BUTTON",
    "world": "ENTER_WORLD_MAP_BUTTON",
    "beacon": "GO_TO_BEACON_BUTTON",
    "outpost": "GO_TO_EXPEDITION_CENTER_BUTTON",
    "economy": "ECONOMY_BUTTON",
}
BLOCKED = (
    "SAVE",
    "LOAD_GAME",
    "LOADGAME",
    "BUTTON_DELETE",
    "DEMOLISH",
    "BUILD_STREET",
    "QUIT",
    "RESTART",
    "INGAME_MENU",
    "EXIT_GAME",
    "DECONSTRUCT",
    "MAIN_MENU",
    "SETTINGS",
    "DISCORD",
    "STEAM_STORE",
    "PHOTO_MODE",
    "PURCHASE",
)
IGNORE = {
    "MODAL_GUARD",
    "Lock_Background_Button",
    "BUTTON_HIDE",
    "HIDE_BLOCKER",
    "HANDLE_INPUT",
    "BLOCK_EVENTS",
    "block_input_button",
    "BTN",
    "HIGHLIGHT_DUMMY",
}
PANELS = {
    "EXT_TECHNOLOGY_PANEL": "tech",
    "EXT_SOCIOTECH_PANEL": "law",
    "EXT_CONSTRUCTION_PANEL": "build",
    "EXT_SELECTION_PANEL": "building",
    "EXT_WORLD_MAP_SELECTION_PANEL": "site",
    "EXT_ECONOMY_PANEL": "economy",
}


def clean(txt):
    text = re.sub(r"\|#[^|]*\|", "", txt.replace("|_|", "").replace("|_4|", " "))
    for name, zh in (
        ("Children", "儿童"),
        ("Workers", "工人"),
        ("Engineers", "工程师"),
        ("GreatDanger", "高风险"),
        ("Danger", "风险"),
        ("Wood", "木材"),
        ("FoodRations", "口粮"),
        ("Coal", "煤"),
        ("RawFood", "生食"),
        ("Automatons", "机器人"),
        ("SteamCores", "蒸汽核心"),
        ("Steel", "钢材"),
    ):
        text = text.replace("|" + name + "|", zh)
    return " ".join(text.split())


def unique(items):
    return list(dict.fromkeys(x for x in items if x))


def require_one(items):
    if len(items) != 1:
        raise GameError(f"匹配到{len(items)}个目标，请刷新 panel 并使用唯一编号")
    return items[0]


def button_id(n, label, context=""):
    key = f"{n.ptr}/{n.path()}/{label}/{context}".encode()
    return "@" + blake2s(key, digest_size=5).hexdigest()


class Panel:
    def __init__(self, city):
        self.city = city
        self.nodes = list(tree(city.g))
        if not self.nodes:
            raise GameError("界面树暂不可用，请等场景稳定")
        self.paths = {n.ptr: n.path() for n in self.nodes}
        self.names = {n.name for n in self.nodes}
        self.world = "SITE_SELECTOR" in self.names or "CITY_SELECTOR" in self.names
        self.texts = [n for n in self.nodes if n.text]
        self.buttons = [
            n
            for n in self.nodes
            if n.kind == "UIButton"
            and n.name not in IGNORE
            and not any(word in n.path().upper() for word in BLOCKED)
            and 0 < n.center()[0] < 1280
            and 0 < n.center()[1] < 720
        ]
        self.modal = "MODAL_GUARD" in self.names
        self.mode = "world" if self.world else "city"
        for name, mode in PANELS.items():
            if name in self.names:
                self.mode = mode
                break
        if city.ghost():
            self.mode = "place"
        if self.modal and self.mode not in ("law", "tech", "economy"):
            self.mode = "dialog"
        self.event_panels = {
            n.name
            for n in self.nodes
            if ("DILEMMA" in n.name or "EVENT" in n.name or "MESSAGE_BOX" in n.name)
            and "PANEL" in n.name
            and "TOOLTIP" not in n.path()
        }
        if self.event_panels:
            self.mode = "event"
        self.context = ""
        if self.mode in ("event", "dialog"):
            self.context = repr(
                (
                    city.time,
                    [
                        (self.paths[n.ptr], n.text)
                        for n in self.texts
                        if self.relevant(n)
                        and n.name not in ("CHOICE_DESCRIPTION", "EFFECT_TEXT")
                    ],
                )
            )
        self.labels = {}
        for n in self.texts:
            for a in n.lineage():
                if a.kind == "UIButton":
                    self.labels.setdefault(a.ptr, []).append(clean(n.text))
                    break

    def values(self, path, name=None):
        return unique(
            clean(n.text)
            for n in self.texts
            if path in self.paths[n.ptr] and (not name or n.name == name)
        )

    def first(self, name, default=""):
        return next((clean(n.text) for n in self.texts if n.name == name), default)

    def alerts(self):
        return unique(
            self.values("PERSISTENT_NOTIFICATION_PANEL")
            + self.values("/EXT_NOTIFICATION_PANEL/")
        )

    def brief(self):
        c = self.city
        stats = {
            "界面": self.mode,
            "暂停": c.paused(),
            "资源": c.resources(),
            "研究": c.research(),
        }
        for name, label in [
            ("DAY_NUMBER_TEXT", "日"),
            ("TEXT_TIME", "时"),
            ("OUTSIDE_VALUE", "温度"),
        ]:
            v = self.first(name)
            if v:
                stats[label] = v
        pop = self.values("BUTTON_TOTAL", "TEXT")
        if pop:
            stats["空闲/总"] = "/".join(
                [*self.values("BUTTON_UNEMPLOYED", "TEXT")[:1], *pop]
            )
            stats["可用工/技/童/机"] = [
                next(iter(self.values("/BUTTON_" + job + "/", "TEXT")), None)
                for job in (
                    "WORKERS",
                    "SPECIALISTS",
                    "EMPLOYABLE_CHILDREN",
                    "AUTOMATONS",
                )
            ]
        for bar in self.nodes:
            label = {"DISCONTENT_BAR": "不满%", "HOPE_BAR": "希望%"}.get(bar.name)
            if label and "EXT_SOCIETY_STATE_PANEL" in self.paths[bar.ptr]:
                ratio = c.num(bar.ptr + 0x290, "f")
                if 0 <= ratio <= 1:
                    stats[label] = round(100 * ratio)
        if "PROGRESS_TEXT" in self.names and stats["研究"] != "空闲":
            progress = self.values("TECHNOLOGY_BUTTON", "PROGRESS_TEXT")
            if progress:
                stats["研究"] = stats["研究"].rsplit(" ", 1)[0] + " " + progress[0]
        stats["队伍"] = c.teams()
        times = self.values("EXT_EXPEDITION/", "ETA_TEXT")
        if times:
            stats["队伍面板"] = times
        stats["通知"] = self.alerts()
        if self.mode in ("dialog", "event"):
            stats["等待事件"] = True
            stats["待处理"] = self.describe()
        return stats

    def relevant(self, n):
        path = self.paths[n.ptr]
        if self.mode == "event":
            return any(name in path for name in self.event_panels)
        if self.mode == "dialog":
            return (
                path.startswith("FRAME/")
                and "/HUD/" not in path
                and "TOOLTIP" not in path
            )
        if self.mode in ("world", "site"):
            return any(
                k in path
                for k in (
                    "_SELECTOR/",
                    "EXT_WORLD_MAP_SELECTION_PANEL",
                    "EXT_EXPEDITION/",
                    "WORLD_MAP_HUD/",
                )
            )
        for name, mode in PANELS.items():
            if mode == self.mode:
                return name in path
        return (
            n.name in OPEN.values()
            or "EXT_EXPEDITION/" in path
            or "/EXT_NOTIFICATION_PANEL/" in path
            or "DILEMMA" in path
            or "DANGER_BUTTON/" in path
            or n.name == "DANGER_BUTTON"
            or "TrackersRoot" in path
            and n.kind == "UIButton"
        )

    def choices(self):
        result = []
        for n in self.buttons:
            if not self.relevant(n):
                continue
            label = " ".join(unique(self.labels.get(n.ptr, [])))[:90]
            if n.name == "BUTTON" and "/SITE_SELECTOR/" in n.path():
                label = next(
                    (x for x in self.labels.get(n.ptr, []) if x and not x.isnumeric()),
                    label,
                )
            if n.name == "BUTTON" and not label:
                label = n.parent.name
            if n.name == "TECH_ENTRY" and self.mode == "law":
                label = (
                    label or f"格{round((n.x - 1300) / 40)},{round((n.y - 1200) / 50)}"
                )
            result.append((button_id(n, label, self.context), n, label))
        return result

    def law_names(self):
        category = self.first("MAIN_CATEGORY_NAME_TEXT")
        groups = {"调整": ("[Adaptation", "[People"), "目的": ("[Faith", "[Order")}.get(
            category
        )
        result = {}
        if groups:
            for name, state, obj in self.city.policy(True):
                if name.startswith(groups):
                    x = self.city.num(obj + 136, "i")
                    y = self.city.num(obj + 140, "i")
                    result.setdefault(f"格{x},{y}", []).append(
                        name.split("]")[-1].strip() + ("✓" if state == 2 else "")
                    )
        return result

    def petitions(self):
        return [
            token
            for token, n, _ in self.choices()
            if "/DILEMMA/" in n.path() and n.name == "BUTTON"
        ]

    def describe(self, detail=False):
        choices = self.choices()
        info = []
        for n in self.texts:
            if not self.relevant(n) or any(a.kind == "UIButton" for a in n.lineage()):
                continue
            if n.name in ("SETTLER_COUNT", "plus") or "TrackersRoot" in n.path():
                continue
            info.append(clean(n.text))
        rows = []
        law_names = self.law_names() if self.mode == "law" else {}
        for token, n, label in choices:
            if detail and n.name in (
                "TECH_ENTRY",
                "GOAL_ENTRY",
                "TAB_BUTTON",
                "ROOT_NODE_BUTTON",
            ):
                continue
            if (
                n.name
                in (
                    "TECH_ENTRY",
                    "GOAL_ENTRY",
                    "CATEGORY_BUTTON",
                    "BUILDING_BUTTON",
                    "BUTTON",
                    "BUTTON_TAB",
                )
                and label
            ):
                title = label
            else:
                title = n.name + (" " + label if label else "")
            if label in law_names:
                title += " " + "/".join(law_names[label])
            # In lists with unique labels, the label itself is the command argument.
            by_name = (
                label
                and self.mode not in ("dialog", "event")
                and n.name in ("TECH_ENTRY", "GOAL_ENTRY", "BUILDING_BUTTON", "BUTTON")
                and sum(other == label for _, _, other in choices) == 1
            )
            rows.append(
                ("" if by_name else token + " ")
                + title
                + (" ✓" if n.flags & 64 else "")
            )
        result = {"界面": self.mode, "信息": unique(info)[:45], "选项": rows[:90]}
        tip = self.values("SIMPLE_TOOLTIP")
        if tip:
            result["提示"] = tip
        return result

    def find(self, target, kind=None):
        return require_one(
            [
                n
                for token, n, label in self.choices()
                if target in (token, n.name, label)
                or target in self.labels.get(n.ptr, [])
                if not kind or n.name == kind
            ]
        )

    def named(self, name, part=""):
        return require_one(
            [n for n in self.buttons if n.name == name and part in self.paths[n.ptr]]
        )
