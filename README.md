# Frostpunk Agent

Windows 单机《冰汽时代》一代的本地控制器。64 位 Python 3.12+，主程序只用标准库。实测 Python 3.13、Steam build 20303936、简体中文《新家》、1920×1080 窗口。程序校验游戏 EXE 的 SHA-256，其他版本拒绝连接。

首局已从第 1 天完成《新家》，第 46 天结算 408 人，信仰路线未越界。具体决策、损失、关键指令和实战边界见 [首局复盘](NEW_HOME.md)。

## Agent 交接

在项目目录执行 `python handoff.py brief` 查看未完战役，或执行 `python handoff.py brief 方舟` 获取单个剧情的短指引。需要解释时用 `python handoff.py find 仓容 --scenario 新家`。这些命令不连接游戏。

[交接工作流](SKILL.md) 包含新局建档、决策笔记、检查点和结局提炼。[知识导航](knowledge/index.md) 按机制、决策、工程和故障分类。进行中的交接仅保存在本机，归档后可在 `campaigns/` 中共享摘要与精选决策。经验库不记录对话，不自动执行历史指令。首局《新家》有实战证据，其他剧情的勘察指引仍需实测。

每局用 `python handoff.py review 战役编号` 复盘，按问题类型列出次数、相关调用耗时和事件中断。归档后可用同一命令查看 `review.json`。历史对照可执行 `python handoff.py review new-home-002`。相关耗时包括同批成功的步骤。旧记录没有单独计量 `choose`，比较时注意口径。

## 可选录制

用户要求全程录制时，在主菜单用 `python rec.py start` 启动，确认状态为 recording 后再开局。游戏画面、Codex 窗口和游戏声音独立保存。战役笔记自动生成带时间的决策标记。结算后执行 `python rec.py stop` 和 `python rec.py check`。详见[双窗口录制与剪辑](capture/README.md)。

## 决策循环

进入城市并暂停。在项目目录执行 `python fp.py turn`，读取时钟、库存、人员、研究、法典、探险、风险和任务。只读查询可以在后台执行。发送指令时游戏要在前台且窗口不被遮挡，客户区比例 16:9。手动运行 CLI 时可用 `python fp.py focus` 请求激活窗口。Windows 可能拒绝切换前台。进程访问错误 5 通常需要切换至游戏所在用户的桌面运行，Codex 沙箱可能需要额外授权。

| 命令 | 行为 |
|---|---|
| `python fp.py turn` | 查看首次决策摘要与待办，不推进，不消费事件。 |
| `python fp.py act 'inspect research 工棚'` | 按需查看科技详情。打开菜单会操作前台游戏。 |
| `python fp.py act 'staff HuntersHut*7629 工人 12'` | 执行一次性命令，成功返回 `{}`。不主动走时，不更换已存计划。 |
| `python fp.py turn 'research 工棚;build 猎人小屋;staff new 工人 15'` | 替换计划。消费已授权任务，遇到需决策的新风险先返回。 |
| `python fp.py turn go` | 接受已报告的现状，继续同一计划，等待下个决策点。首次无计划时使用默认策略。 |
| `python fp.py turn 'choose @实际编号'` | 对当前事件选择一次并接续原计划。只采用最新一轮返回的编号。 |

一个命令占用一个进程，进程内部按信号分频采样。等待期间无 LLM 调用，也没有全局常驻服务。若宿主先返回执行会话号，继续等待同一会话。CLI 无法唤醒已结束的 Agent 会话。

**新计划首次发现紧急情况会先交还决策权。** 例如已经没有口粮时，若计划仍适用，下一次 `turn go` 可以继续。读档、换场景、外部推进过久或执行中断时，旧排程会拒绝恢复。此时查看城市状态，重新提交剩余意图。修改计划用新的 `turn '...'`，不要盲目重发已执行的批次。

## 顺序计划与中断

`python fp.py play 'wait 6 arrival;explore 1;wait 4 research'` 按顺序执行。遇到剧情时先读选项，用独立的 `python fp.py choose @编号` 决定。收到“接续”提示后用 `python fp.py turn` 看剩余的顺序计划，确认仍适用再执行 `python fp.py play go`。临时操作可用 `act`。重新传入步骤会覆盖旧顺序计划。顺序计划与 `turn go` 的策略分开保存。

等待沿用中断前的截止时间和队伍身份。条件超时、读档、外部时间推进超过约 6 游戏分钟或动作结果不明确时停止，核对实况后只提交未做的步骤。需要新组队再按序号派遣时分两批执行，或直接使用 `recruit beacon 地名`。

暂停时，高层意图可从已知的建筑、地图、科技、经济等面板返回城市。放置中、剧情选择和未知界面仍交还控制。名称按场景解析，例如 `law 晨会`、`law 邻里守望`、`ability 警卫站实体名 巡逻`，科技“空中猎人”和建筑“空中猎人小屋”可分别使用。

## 选址和时间决策

`python fp.py act 'lots 决斗场'` 在当前实机打开预览，比较至多四处相隔一定距离的候选，退出预览后保持暂停。每项给出吸附后的地块、供暖距离估计、附近住宅及岗位建筑、估计新增覆盖数和可直接使用的 `site` 指令。建筑外形、蒸汽枢纽开关、供热等级和加成半径都可能改变实际结果。这里的数量是几何估算，不代表实测居民数。热区基于距塔 24 和距枢纽 22 个世界单位的初始近似。供暖设施停机时估算仍会显示距离。

- `site 决斗场 75 36` 只在指定目标附近请求游戏吸附。对应位置不可用时停止，不换一处代建。要委托工具选址，用 `build 决斗场`。自动选址偏向让住宅、医疗靠近热源，猎人小屋、灯塔外移，覆盖建筑减少服务区重复。
- `site 钢厂 50 -57 清障` 显式接受当前预览的资源破坏警告，仅在愿意牺牲该位置的资源时使用。不会忽略无效位置、不临街等限制。工具允许街道已下单尚未竣工的地块。用 `turn` 检查建成后没有连接到能量塔的建筑。
- `python fp.py deposits` 按资源定义读取地图矿点、可采集资源和余量，可附带木、钢或煤筛选。普通建筑查询的“在岗”数和实际分配人数在休息时段可能不同。
- `shift 建筑名 long` 或 `normal` 切换延时/常规班次，`heater 建筑名 on` 或 `off` 控制加热器，`heat 1` 设置能量塔蒸汽等级，0 为停机。仅在已解锁的状态下操作。
- `explore 1` 调用当前队伍的探索操作。剧情返回选项、存活人数和物资等已知后果，选项由 Agent 判断。`petition @编号` 打开住宅、建筑上方的市民请求。
- `python fp.py play 'wait 6 arrival;explore 1'` 可按计划等待并继续下一步。每个 wait 的单位为游戏小时，上限 24，可加 research、built、law、arrival 表示达成条件时提前结束等待。play 采用游戏第三档速度，允许跨日自动存档，只自动关闭单一关闭按钮的消息框。偏好风险阈值或持续策略时用 turn。

### 城市经营和科研

- `python fp.py techs` 按分支列出前置已满足的科技、基础工时、价格和缺料标记。`python fp.py techs 医务所` 可看具体前置和缺多少资源。直接读取本局科技定义，中文标签覆盖《新家》常用条目。特殊解锁和实际速度以游戏为准。
- `act abilities Temple*24393` 查看技能和冷却，`act ability Temple*24393 漫长布道` 使用指定技能。需要独立选择的后续弹窗仍会交给 Agent。
- `act cook FoodProcessing*6299 标准餐` 切换伙房配方。`act produce PrefabFactory*19036 义肢 3` 在选定工厂给指定项目点三次增加。切换项目时游戏可能已有排产。人员和资源另行安排。
- `act depot ResourceDepot*25225 煤炭` 设置储备站用途。前哨的货物整批入库，注意可用空间。当运输实体仍有货物而无有效行程时，工具提示检查仓容，不把这批货计入库存。
- `act upgrade 房舍 3` 批量升级现有住宅，优先估计热区以外的位置。升级沿用实体编号，`buildings` 通过当前建筑模板单独显示实际类型。若升级指令被打断，需按实际进度调整剩余数量。
- 出城时 `send` 校验目的地，远处站点尝试拖动地图定位。法典的下方节点同样可以拖动定位。剧情强制打开法典时，根据当前类别选择法令。选项无法确认时会停止。

### 街区、热区与风暴

- `act district 工棚 3 90 85` 指定中心和数量。所有落位必须在距中心 36 单位以内，空间不足会停下并报告已安排数量。可在末尾追加 `清障` 允许破坏地块资源。住宅升级另用 `upgrade`，多步指令没有回滚，出现错误后按当前实际进度重新规划。
- `python fp.py heating` 读热源中心、实际半径、已入热区住宅数和区外建筑。施工中的房屋不计入，局部加热器和保温效果要另看。实际覆盖受时段、燃料和档位影响。
- `act hub SteamHub*61628 1` 调整枢纽范围为 1 档，可选 2 档。`act hub SteamHub*61628 long` 切换时段，可用 day、long、always。研究枢纽范围后应检查耗煤，游戏可能自动升档。
- `act options economy` 读取游戏经济面板，按当前产量和班次估算，时段变化后会变动。`act options needs` 读取市民问题图标的提示。两条都需游戏在前台。
- `act overdrive on` 或 `act overdrive off` 设定过载开关。turn 和 play 在推进中检测到压力升至 85% 会交还控制，不自动关闭过载。不要在高压时继续无监控走时。旧的底层 run 命令不具备这条策略。
- `act outpost start 煤矿` 由已抵达的前哨队建站，`act outpost recall 煤矿` 撤站并指定返城。到达后在所属调度站解散。普通移动用 `send`，有时路径被暴风雪或地图面板遮挡。
- `play` 等待条件未在上限内实现时，未执行的后续步骤会返回给 Agent，避免研究未完成时误点下一项。剧情打断后查看事件选项，用最新编号继续。
- `python fp.py ending` 可在结尾回顾期间只读收集字幕。不会重放已经结束的片段。在主菜单或切换场景时，不推断未看到的结局。

## 计划格式

短计划按分号拆分，PowerShell 用单引号保护整条指令。也可以从标准输入提交 JSON，例如在 PowerShell 7 运行以下命令。建筑、队伍编号须换成本局实际名称，科技和建筑须已解锁。

```powershell
@'
{
  "orders": ["build 猎人小屋", "staff new 工人 15"],
  "research": ["工棚", "房舍"],
  "route": ["Scouts*12670 我们的城市"],
  "maintain": ["MedicalPost*9422 工程师 5"],
  "reserve": {"工程师": 3},
  "build_min": {"木": 50},
  "coal_hours": 8,
  "food": 40,
  "deaths": 3,
  "hours": 6,
  "seconds": 180,
  "speed": 2,
  "cross_day": false
}
'@ | python fp.py turn -
```

- `orders` 顺序优先。可追加字符串数组 `research`、`build`、`law`、`staff`、`route`。最多 64 项。研究、法令、施工中的岗位和行进中的队伍等待条件成立，其他就绪项可先执行。`staff new` 绑定前一项建造的最后一栋。每次调配以面板编制为准，猎人白天休息时在岗数可能为零。
- `maintain` 按列表优先级补员，首次、人口下降或距上次 6 游戏小时后触发，不主动削减超编。`reserve` 为各类人手留出余量。`build_min` 是开工前的库存门槛，支持木、钢、芯，未扣除本次造价。实际条件以游戏为准。
- `coal`、`food` 为煤和口粮的库存警戒线，默认 0。`coal_hours`、`food_hours` 为按最近 0.5 至 4 游戏小时的净消耗估计的剩余时长阈值，默认 0 关闭。大量入库、天气和班次变化会影响预测。风险升级触发，解除需越过回差。`deaths` 实际测量自上个参考点以来的**人口净减少**，默认 1，迁入迁出会影响判断。
- `hours` 是本轮最多推进的游戏小时，默认 6，范围 0.01–72。`seconds` 为现实秒数上限，默认 180，范围 1–900。单个动作和结束暂停可能略超时。`speed` 为 1–3 档速度上限，默认 2，接近时限、队伍到达或法典可用时减速。
- 默认在 23:51 附近停止，无法绝对保证不跨日。`cross_day:true` 允许越过午夜，游戏会自动轮换存档。先备份 Steam 的 `userdata/<账号>/323190/remote`。工具不接管存档菜单。
- 风险、剧情、玩家暂停和时限优先于待办。已授权的研究、法典和路线可自动衔接。纯信息弹窗只在已知面板、单一关闭按钮和白名单标题同时匹配时自动处理。通知消失不唤醒。剧情选择或不明确的弹窗交给 Agent。游戏自己的模态暂停与手动暂停标志独立。

## 操作词表

下列意图可放在 `act` 或计划中。目录与详情查询独立执行。操作需要暂停且通常从城市主界面起步。

| 意图 | 行为 |
|---|---|
| `build 帐篷 2` | 建造两座帐篷。对能量塔周边多个半径排序，依次测试，接受第一个无遮挡、无警告且预览已更新的位置。 |
| `move -21 51`、`road -14 47 -43 47` | 将镜头移至世界坐标附近，或在两个可见端点间铺路。游戏决定吸附位置。铺路可能消耗木材。 |
| `staff HuntersHut*7629 工人 12` | 设定目标编制，支持 0–25 或 max。工种按面板中文名称选择。先用 `python fp.py buildings HuntersHut` 查本局实体名。该列表的“在岗”人数受班次影响。 |
| `research 工棚` | 按名称查找并启动科技。排程中同类意图按顺序等待研究空闲。 |
| `law 决斗场` | 查找并签署指定法令，冷却期间排队。预设别名以《新家》调整法典为主。其他条目可用内部名和实际中文标题如 `law Shrine=神龛`，标题不匹配拒绝签署。目的、互斥项和屏外节点可能需要手动导航。 |
| `send Scouts*12670 天文台`、`route Scouts*12670 我们的城市` | send 立即改道，route 等待队伍停止移动再派遣。可用本轮摘要队伍顺序（从 1 开始）代替实体名，提交时即绑定具体队伍。到达后如有探索选项仍需决策。 |
| `recruit beacon`、`recruit outpost 地名` | 在灯塔或前哨队调度站组队，可附带首个目的地。多个调度站可能需切换所属建筑。 |
| `disband beacon 1` | 解散所属建筑中可解散的第 1 支队，调度站改用 outpost。 |
| `options research`、`options build`、`options law`、`options world`、`options teams` | 查看目录。法典返回已配置的中文别名，其他目录受视野、解锁状态、选中面板和滚动位置限制。可见并不等于可执行。 |
| `inspect research 工棚`、`inspect law 决斗场` | 只查看当前游戏详情，不提交研究或签署法令。 |

### 诊断与兼容

`python fp.py help` 列出底层命令。保留了 `brief`、`delta`、`events`、`panel`、`buildings`、`teams`、`laws`、`research`，以及 `open`、`pick`、`hover`、`back`、`pause` 等前台操作。旧 `delta` 仍走完整摘要，不能当作轻量采样器。用 `watch 3` 进行无输入监听，`run 3 1` 从暂停的城市主界面以 1 档推进约 3 秒。正常操作优先用 `turn`。

游戏窗口失焦、被遮挡或用户按住修饰键时停止输入，**此时游戏可能继续走时**。不要并行控制、强杀执行中的进程或假定切窗会暂停。程序只申请查询和读取权限，读取游戏状态、相机矩阵、目标控件等，无进程写入、注入和截图。交互仍使用鼠标与按键，受帧率、动画和前台状态影响。

CLI 默认不加载 MCP。需要时执行 `python fp.py mcp`，stdio 工具为 `frostpunk`，参数如 `{"cmd":"turn"}`。也可用 `.\codex-game.ps1` 仅为当前 Codex CLI 进程配置该工具。不修改全局配置。长计划需要宿主支持足够长的工具超时，推荐 CLI。

## 测试与计量

`python -B -m unittest -q` 仅运行离线测试。可选 `ruff format --check .` 和 `ruff check .`。只读实测要求游戏停在同一城市画面，测试期间不改变视角。

```powershell
git archive --format=zip -o .local/baseline-5e6d8db.zip 5e6d8db
Expand-Archive -LiteralPath .local/baseline-5e6d8db.zip -DestinationPath .local/baseline-5e6d8db
python -B bench.py --legacy
python -B bench.py
```

首次在全新检出中运行前先创建 `.local`。早期测试报告见 [验证记录](VALIDATION.md)，完整战役见 [首局复盘](NEW_HOME.md)。`.local/turn.json` 保存策略，`.local/play.json` 保存顺序计划，`.local/calls.jsonl` 在本机记录 turn、act、play、choose 命令、返回正文与耗时。两者均被 Git 忽略。`python metrics.py` 统计已记录调用，若存在本机测试用的 `.local/tokenbench` 及 o200k_base 缓存，还会离线计算指令与返回正文 Token。游戏进程不加载分词器。

## 参考

版本偏移、系统编号和控件结构参考 [FrostpunkArchipelago](https://github.com/MaskedAuriel/FrostpunkArchipelago/tree/adab5e325399593c6f44736b87ae1542f48e6d1c)（MIT，见 THIRD_PARTY_LICENSE.txt）。无需安装模组。另参考 [FrostPunk2Agent](https://github.com/BumpyClock/FrostPunk2Agent) 的命令分层。一代独立实现。
