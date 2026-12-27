# Frostpunk Agent

Windows 上的《冰汽时代》一代本地控制器。使用 64 位 Python 3.12+ 标准库，实测 Python 3.13、Steam build 20303936、简体中文《新家》、1920×1080 窗口。校验游戏程序 SHA-256，其他版本拒绝连接。

## 开始

启动游戏并进入一座城市。在项目目录里运行以下命令。可让有本机进程访问权限的 agent 直接调用。

```powershell
python fp.py brief
python fp.py events
python fp.py help
```

只读查询支持后台。控制指令使用前台鼠标和按键，需要游戏窗口可见、无遮挡且客户区为 16:9。可用 `focus` 请求激活窗口。Windows 可能拒绝切换前台。遇到进程访问错误 5，需在与游戏相同的 Windows 用户桌面环境中运行。Codex 沙箱可能需要单独授权。

工具只申请查询与读取进程权限。它从时间面板沿父控件找到界面树，读取可见文本、按钮、布置预览、模拟系统和相机矩阵。点击位置由控件变换或建筑世界坐标计算。无注入、无游戏文件修改、无截图上传、无外部模型调用。游戏自身仍可能自动存档。测试新策略前宜备份 Steam 的 `userdata/<账号>/323190/remote`。

## 观察与决策

每条指令前加 `python fp.py`。PowerShell 中以 @ 开头的编号应加引号。

| 指令 | 用法 |
|---|---|
| `brief`、`delta` | 首次读取摘要，随后按字段返回变化。CLI 基线在 .local/last.json，按进程和场景区分。MCP 在会话内保存基线。 |
| `events`、`panel` | 读取任务、通知、待处理弹窗，以及当前面板的文本和选项。 |
| `hover 名称`、`pick 名称` | 悬停或点击当前面板中唯一匹配的控件。重复名称用面板编号，如 `pick '@abcdef'`。✓ 表示控件选中状态。 |
| `choose '@编号'` | 操作当前事件选项。弹窗可能由游戏冻结时间，此时手动暂停标志仍为 false。关闭后重新确认暂停。 |
| `pause`、`back` | 暂停或退出一层菜单。多层面板需根据回读决定下一步。 |
| `watch 5`、`run 3 1` | 前者只监听，后者从暂停的城市主界面推进约 3 秒，速度档位 1 至 3。出现新通知、研究变化或弹窗时提早返回。时长为现实秒数，单次最多 60 秒。 |

`run` 会尝试自动暂停。动画、输入延迟和焦点变化可能造成额外走时。切走窗口、遮挡或用户按住修饰键时工具停止输入，无法保证暂停成功。异常时先核对游戏。不同步运行多个控制器。

## 城市操作

| 目标 | 指令顺序示例 |
|---|---|
| 查询建筑 | `buildings` 汇总，`buildings HuntersHut` 按内部名查询，另有 `buildings 空岗` 和 `buildings 施工`。每行包含实体名、世界坐标和可读的人手数据。 |
| 调配人员 | `select HuntersHut*7629` → `staff 工人 +1`。换用本局实体名和面板中的工种，可选 -1、zero、max。核对人数、可用人手和面板。 |
| 建造 | `open build` → `pick People` → `build 决斗场` → `sites 32` → 用返回的一组坐标执行 `place 14 47` → `back` → `buildings 施工`。坐标随城而异。 |
| 研究 | `research` 看现有科技，`open tech` → `tab 4` → `tech 工棚` → 阅读条件、费用和按钮文字 → `research-start`。 |
| 法令 | `laws` 看已签法令，`open law` → `pick 调整` → `law 格-5,-2` → 确认中文详情 → `sign`。格坐标取自法典布局，内部名只作提示，互斥节点以实际详情为准。 |
| 组队 | `open beacon` 或 `open outpost` → 核对所在建筑、资源、人手和队伍 → `recruit`。在家闲置队伍可于所属建筑用 `disband 1` 解散。多座调度站可用 `pick NEXT_ENTITY_BUTTON` 切换，核对名称。 |
| 派遣 | `teams` 读移动队实体，`open world` 看地名，`team 1` 选界面队伍，`send 我们的城市` 选目的地，核对行程后 `pick CONFIRM`。再从灯塔或调度站查看位置和到达时间。已建成前哨的运输信息在调度站。 |

建筑预选必须匹配实体，错选即停止。选址在所给半径上抽样 18 个方向，最多返回 4 个无警告位置。结果只覆盖视野内的部分位置，游戏最终会吸附到实际地块。确认新增实体或施工队列后才算下单成功。建筑竣工需继续走时。屏外目标需要先移动镜头。

## 验证范围

- 实机已从第 26 天存档签署决斗场法令，找到位置并建造，读取和确认建成通知。工业温室完成后启动工棚研究。验证了猎人小屋调配、侦察队改道回城、前哨与侦察队组建和解散、已有前哨运输信息、暴风雪不可达提示。
- 尚未实测新前哨从派出到建站的全程、多分支剧情、所有科技和法令、其他剧本或完整通关。游戏允许点击的控件可能因冷却、资源或遮挡而无效。根据返回值确认结果，勿盲目重试。
- 目前不自动移动镜头、不铺路、不接管存档菜单。战役长时间无人值守仍需进一步验证。希望与不满采用界面进度条估算，特殊法典可能替换这些指标。
- `python -m unittest -q` 只运行离线测试。格式与静态检查可用 `ruff format --check .` 和 `ruff check .`。

## 按需启用 MCP

日常使用 CLI。需要 stdio 时用 `python fp.py mcp`，唯一工具为 `frostpunk`，参数如 `{"cmd":"brief"}`。在 PowerShell 中执行 `.\codex-game.ps1` 可只为本次 Codex CLI 进程传入 MCP 配置。用 `.\codex-game.ps1 mcp get frostpunk` 检查。项目不自动注册服务，也不写用户级配置。

## 参考

版本偏移、系统编号和控件结构参考 [FrostpunkArchipelago](https://github.com/MaskedAuriel/FrostpunkArchipelago/tree/adab5e325399593c6f44736b87ae1542f48e6d1c)（MIT，见 THIRD_PARTY_LICENSE.txt）。本项目独立实现外部只读采集和游戏操作，无需安装该模组。另参考 [FrostPunk2Agent](https://github.com/BumpyClock/FrostPunk2Agent) 的命令分层，二代的 UE4SS 接口不适用于一代。
