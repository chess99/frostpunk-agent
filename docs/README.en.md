# Frostpunk Agent

[简体中文](../README.md) · [Watch the second run on Bilibili](https://www.bilibili.com/video/BV1Lj2wzAEAM/) · [MIT](../LICENSE)

Play the original **Frostpunk** with an AI agent such as Codex. The agent chooses where to build, which laws to sign and when to risk a rescue. The controller reads the city, estimates costs and carries out the plan until the next decision.

## Two runs of A New Home

Both runs finished on day 46 at the default difficulty, without reloading or crossing the line.

| Run | Survivors | Emergency rescues before the storm |
| --- | ---: | --- |
| [Faith](../campaigns/new-home-001/report.md) | 408 | Scouts brought back 38 people from two sites. |
| [Order](../campaigns/new-home-002/summary.md) | 591 | Three teams with faster sleds brought back 57 people from all three sites. |

## Getting started

Use Windows, 64-bit Python 3.12+ and a [compatible game executable](commands.md#版本与窗口). The game window needs a **16:9** client area. The agent guide and most game output are in Simplified Chinese.

[Section 4 of the Steam Subscriber Agreement](https://store.steampowered.com/subscriber_agreement/#4) restricts automation. Only use live features where permitted. Back up your saves first.

Open the repository in Codex, load a game and pause it. Give Codex your goal and limits for the run. It will follow the [project instructions](../AGENTS.md). The controller uses foreground mouse and keyboard input. Pause before switching windows.

[CLI and MCP](commands.md) · [Recording](../capture/README.md) · [Development](development.md) · [Third-party license](../THIRD_PARTY_LICENSE.txt)
