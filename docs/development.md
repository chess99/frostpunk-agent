# 开发与验证

```mermaid
flowchart LR
    A[Agent] -->|策略与选择| B[CLI / MCP]
    B --> C[排程与事件监测]
    C -->|前台键鼠| D[冰汽时代]
    D -->|只读进程内存| C
    C -->|局势、风险与待决事件| A
    A -->|记录取舍| E[战役档案]
    E -->|接手与复盘| A
```

控制器在 [frostpunk/](../frostpunk/)，录制模块在 [capture/](../capture/)，离线测试在 [tests/](../tests/)。各模块分工见 [工程笔记](../knowledge/engineering.md)。所有命令在仓库根目录运行。

## 离线检查

核心功能只依赖 Python 标准库。以下命令不连接游戏。

```powershell
python -X utf8 -B -m unittest -q
python -X utf8 fp.py help
python -X utf8 handoff.py review new-home-002
```

安装 Ruff 后可运行 `ruff check .` 和 `ruff format --check .`。改动命令时同步检查 [操作手册](commands.md) 和 CLI 帮助。

## 实机基准

仅在获准的环境下测试。保持同一城市画面暂停，不改变视角。首次运行先从 Git 历史导出基准版本，源码压缩包不含这段历史。

```powershell
New-Item -ItemType Directory -Force -Path .local
git archive --format=zip -o .local/baseline-5e6d8db.zip 5e6d8db
Expand-Archive -LiteralPath .local/baseline-5e6d8db.zip -DestinationPath .local/baseline-5e6d8db
python -B -m frostpunk.bench --legacy
python -B -m frostpunk.bench
```

对照 [验证记录](VALIDATION.md) 时注意采样范围和游戏版本。

## 本机数据

`.local/turn.json` 和 `.local/play.json` 分别保存策略与顺序计划。`.local/calls.jsonl` 包含部分命令、返回正文和耗时。Git 忽略整个 `.local/`。运行 `python -m frostpunk.metrics` 汇总调用。若有 `.local/tokenbench` 和 o200k_base 缓存，还会离线统计指令与返回正文的 Token 数。

## 许可与参考

本项目与 11 bit studios 无隶属关系。[MIT 许可](../LICENSE)适用于本项目的原创代码和文档。游戏、商标及游戏素材归各自权利人所有。

版本偏移、系统编号和控件结构参考 [FrostpunkArchipelago](https://github.com/MaskedAuriel/FrostpunkArchipelago/tree/adab5e325399593c6f44736b87ae1542f48e6d1c)（[第三方 MIT 声明](../THIRD_PARTY_LICENSE.txt)）。无需安装模组。另参考 [FrostPunk2Agent](https://github.com/BumpyClock/FrostPunk2Agent) 的命令分层。一代独立实现。
