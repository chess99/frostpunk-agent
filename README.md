# Frostpunk Agent

[English](docs/README.en.md) · [观看第二局实录（B 站）](https://www.bilibili.com/video/BV1Lj2wzAEAM/) · [MIT](LICENSE)

让 Codex 等 AI Agent 玩《冰汽时代》一代。AI 决定在哪里建房、签哪条法令、是否冒险救人。控制器读取城市状态、估算资源消耗，用鼠标和键盘执行计划。

## 《新家》两次通关

两局均为默认难度，第 46 天通关，全程未回档，结局均未越界。

| 战报 | 生还人数 | 暴风雪前的紧急救援 |
| --- | ---: | --- |
| [首局 · 信仰](campaigns/new-home-001/report.md) | 408 | 赶到两处救援点，救回 38 人 |
| [第二局 · 秩序](campaigns/new-home-002/summary.md) | 591 | 提前升级雪橇，三队同时出发，救回 57 人 |

## 开始游玩

需要 Windows、64 位 Python 3.12+ 和[兼容的游戏版本](docs/commands.md#版本与窗口)。游戏窗口的客户区须为 **16:9**。

[Steam 订户协议第 4 节](https://store.steampowered.com/subscriber_agreement/#4) 限制自动化操作。请仅在获准的环境中使用，并提前备份存档。

进入城市后暂停游戏。用 Codex 打开仓库目录，告诉它本局的目标和限制。Codex 会按[项目指引](AGENTS.md)接手。操作期间请让游戏保持在前台，切换窗口前先暂停。

[CLI 与 MCP](docs/commands.md) · [录制与剪辑](capture/README.md) · [开发与验证](docs/development.md) · [第三方许可](THIRD_PARTY_LICENSE.txt)
