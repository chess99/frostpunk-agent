"""Decode New Home research definitions, prerequisite GUIDs and base prices."""

from struct import unpack

from .city import MATERIALS
from .memory import GameError

LABELS = {
    "TierUnlock1": "绘图板",
    "TierUnlock2": "制图仪",
    "TierUnlock3": "机械计算器",
    "TierUnlock4": "差分机",
    "TierUnlock5": "自动成型",
    "SteamHub": "蒸汽枢纽",
    "SteamHubUpgrade2": "蒸汽枢纽范围升级",
    "SteamHubUpgrade_lesscoal": "蒸汽枢纽效能升级",
    "GeneratorUpgradePower1": "能量塔能量升级",
    "GeneratorUpgradePower2": "能量塔能量升级II",
    "GeneratorUpgradePower3": "能量塔能量升级III",
    "GeneratorUpgradeRange1": "能量塔范围升级",
    "GeneratorUpgradeRange2": "能量塔范围升级II",
    "GeneratorUpgradeRange3": "能量塔范围升级III",
    "GeneratorUpgrade_lesscoal": "能量塔效能升级",
    "GeneratorUpgrade_lesscoal2": "能量塔效能升级II",
    "GeneratorOverdriveI": "过载运作联轴器",
    "GeneratorUpgrade_lessstress": "能量塔安全泄压装置",
    "BoilerUpgrade1": "加热器",
    "BoilerUpgrade2": "改良版加热器",
    "BoilerUpgrade3": "高级加热器",
    "BoilerUpgrade_lesscoal": "加热器效能升级",
    "Beacon": "灯塔",
    "ExpeditionCenter": "前哨队调度站",
    "ExpeditionUpgrade": "前哨队速度加快",
    "ScoutsLimit2": "更多侦察员",
    "ScoutsLimit3": "额外侦察员",
    "ScoutsUpgrade": "轻量侦察雪橇",
    "ScoutsUpgrade2": "加速版侦察雪橇",
    "Factory": "工厂",
    "AutomatonEfficiency": "机器人一体化",
    "E 5_Automaton Efficiency 2": "机器人一体化II",
    "E 6_Automatons Efficiency 3": "机器人一体化III",
    "Automatons_Engineer": "工程机器人",
    "AutomatonCheaper": "新型机器人",
    "Automatons_Medical": "医疗机器人",
    "Automatons_Medical2": "医疗机器人一体化",
    "AugmentationPartsCheaper": "新型义肢",
    "Automaton_nosteamcore": "机器人重新设计",
    "E X_Storm_research": "灯塔：立体镜片",
    "AugmentationPartsFaster": "优化义肢",
    "WallDrill": "冰墙钻机",
    "SteelMine": "钢厂",
    "CoalThumper": "采煤机",
    "Sawmill": "锯木场",
    "CoalMine": "煤炭开采",
    "CharcoalKiln": "炭窑",
    "R 2_ResourceDepotUpgrade": "资源储备站升级",
    "SawmillUpgrade": "锯木场升级",
    "GatheringUpgrade": "加速收集",
    "KilnUpgrade2": "炭窑风箱",
    "SteamSawmill": "蒸汽锯木场",
    "SteamWallDrill": "蒸汽冰墙钻机",
    "CoalMineUpgrade": "煤矿优化",
    "KilnUpgrade": "炭窑恒温器",
    "SteamCoalThumper": "蒸汽采煤机",
    "SteamCoalMine": "蒸汽煤矿",
    "R 3_Gathering Insulation": "收集站保温",
    "SteamSteelMine": "蒸汽钢厂",
    "CoalMineUpgrade2": "煤矿合理化",
    "SawmillUpgradeRange": "锯木场范围扩展",
    "R 5_Gathering Insulation 2": "收集站保温II",
    "AdvSteelMine": "高级制钢厂",
    "GatheringUpgrade2": "高效收集",
    "AdvWallDrill": "高级冰墙钻机",
    "AdvCoalMine": "高级煤矿",
    "CoalThumperUpgrade": "采煤机喷射器",
    "R 3_Resource Depot Big": "大型资源储备站",
    "SteamHealthcare": "医务所",
    "MedPostUpgrade": "救护站升级",
    "F 5_Plantation Insulation": "温室保温II",
    "HealthcareUpgrade2": "医疗保健设施保温II",
    "F 6_House Insulation": "房舍保温",
    "InfirmaryUpgrade": "医务所清单",
    "FlyingHuntersUpgrade": "空中猎人装备",
    "Bunkhouse": "工棚",
    "HouseCheaper": "房舍重新设计",
    "PlantationUpgrade": "温室选择",
    "HuntersUpgrade": "猎人装备",
    "House": "房舍",
    "InfirmaryUpgrade_lesspeople": "医务所机械化",
    "Plantation": "温室",
    "F 3_Plantation Insulation": "温室保温",
    "CantineeUpgrade": "伙房保温",
    "FlyingHunters": "空中猎人",
    "PlantationUpgrade_lesspeople": "打猎策略",
    "HealthcareUpgrade": "医疗机构保温",
    "SteamPlantation": "工业温室",
}


def catalog(city):
    stock = city.resources()
    g = city.g
    materials = {
        g.require(obj + 8, 16): MATERIALS[n]
        for obj, n in city.materials.items()
        if n in MATERIALS
    }
    records = {}
    for internal, state, obj in city.policy():
        if not internal.startswith(("H ", "E ", "R ", "F ", "0")):
            continue
        key = g.name(obj + 104).split("/")
        if len(key) < 2 or key[-2] not in LABELS:
            continue
        records[g.require(obj + 32, 16)] = (LABELS[key[-2]], state, obj, internal)
    items = {}
    for label, state, obj, internal in records.values():
        required = []
        for cell in g.array(obj + 56, 8, 32):
            req = g.value(cell)
            if g.classname(req) != "FrostpunkTechnologyRequirement":
                required.append("特殊条件")
                continue
            entry = records.get(g.require(req + 48, 16))
            if not entry:
                required.append("其他前置")
            elif entry[1] != 2:
                required.append(entry[0])
        cost = {}
        for row in g.array(obj + 160, 20, 16):
            ident, amount = unpack("<16si", g.require(row, 20))
            if ident not in materials:
                raise GameError("无法识别科技价格")
            cost[materials[ident]] = amount
        result = {
            "工时": round(g.value(obj + 184, "f"), 2),
            "成本": cost,
            "缺前置": required,
            "缺资源": {k: v - stock[k] for k, v in cost.items() if v > stock[k]},
            "状态": {0: "待研究", 1: "研究中", 2: "已完成"}.get(state, "未知"),
            "分支": internal[0],
        }
        items[label] = result
    return items


def options(city, query=""):
    items = catalog(city)
    if query:
        if query not in items:
            raise GameError("未识别的科技，请用 act options research 查看界面目录")
        return items[query]
    choices = {}
    for name, data in items.items():
        if data["状态"] != "待研究" or data["缺前置"]:
            continue
        tab = {"E": "探索", "F": "民生", "H": "供暖", "R": "资源", "0": "层级"}[
            data["分支"]
        ]
        cost = "".join(f"{value}{key}" for key, value in data["成本"].items())
        choices.setdefault(tab, []).append(
            f"{name} {cost} {data['工时']:g}h" + (" 缺料" if data["缺资源"] else "")
        )
    return choices
