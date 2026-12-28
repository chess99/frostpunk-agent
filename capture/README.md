# Frostpunk 与 Codex 双路录制

在仓库根目录运行。用户要求全程录制时，用默认设置即可。程序只采集选定的游戏窗口、Codex 窗口和 Frostpunk 进程树的声音。文件保存在本机，不录麦克风，不上传。录制命令不会启动或控制游戏。

## 从开局到交付

1. 在主菜单或接手时的暂停画面准备好两个窗口。Codex 使用本次会话的独立窗口，收起无关侧栏。窗口可以被遮挡，不能最小化。画面会包含可见的通知、路径和聊天内容，录制中避免切换会话或改变布局，公开前检查隐私。
2. 执行 `python rec.py start`，再用 `python rec.py status` 确认 `status` 为 `recording`、`stale` 为空且 `encoded` 在增长，记下 `folder`，再开始游戏。接力时先查状态并核对目录，避免重复开录。后台进程会被终端宿主回收时，用 `python rec.py record` 在单独的长时会话中持续运行，其他命令不变。
3. 在关键选择时给出简短、可公开的决策说明。按[战役交接流程](../SKILL.md)写 `handoff.py note`，每条新笔记会自动标记一次，时间为写入时刻。用简短的“选择”作字幕，决策依据进入事件索引。需要额外标记时可用 `python rec.py mark '第 8 天 · 暴风雪预警'`。
4. 换阶段、交接或长时间等待后查 `python rec.py status`。出现异常时尽量在安全的暂停点处理，保留原目录和缺录时间。窗口关闭或最小化、进程变化、采集失败或剩余空间低于 1 GiB 时会尝试收尾。意外断电或主控退出可能损坏最后一段。
5. 等待结算和最后的可见解说结束，关闭窗口前执行 `python rec.py stop`。确认 `done` 后执行 `python rec.py check`。交付 `folder`、三轨素材、事件索引和字幕，注明中断及范围。收尾超时先查状态。用户停止游玩时及时结束录制。

## 默认规格和故障排查

| 轨道 | 默认格式 | 文件 |
|---|---|---|
| 游戏，含光标 | 等比缩至最高 1920×1080，30 FPS，AV1 NVENC，目标 5 Mbps，峰值 8 Mbps | `game-0000.mkv` |
| Codex 可见画面 | 窗口原尺寸，15 FPS，H.264 NVENC，CQ 21，峰值 4 Mbps | `codex-0000.mkv` |
| 游戏声音 | 按进程 WASAPI 回环，AAC 160 kbps，48 kHz 双声道 | `audio-0000.m4a` |

三路从同一时钟起录，每 15 分钟分段。窗口不重绘时重复最后一帧。按原来的 10 秒标题画面和 Codex 样片重编码，三轨合计约 3 GB/小时。城市、滚动文字和帧率会影响体积，长录宜预留双倍余量。画中画仅在需要时生成。

- 默认在启动前用合成帧试编码。如 AV1 不可用，会尝试 H.264 NVENC。剪辑软件需要 H.264 时加 `--codec h264`。需要更流畅的游戏画面时加 `--fps 60`，AV1 目标为 8 Mbps。可用 `--seconds 10` 定时停止，用 `--segment 300` 改为每 5 分钟分段。
- `python rec.py doctor` 列出窗口、PID、尺寸和可用磁盘。首次运行在 `.local/record-tools` 编译音频采集器。多个候选时根据实际窗口指定 `--game-hwnd 数字` 或 `--codex-hwnd 数字`，身份不明确时不要猜。仅允许 Frostpunk.exe 与 Codex.exe / ChatGPT.exe。找不到窗口时检查桌面会话、进程查询权限和游戏窗口模式。采集失败不会改录桌面或系统混音。
- `free_GiB` 是剩余空间，`encoded` 是各视频轨已编码秒数，`stale` 列出落后超过 8 秒的轨道。结束时 `tail_ms` 为各轨与公共时间轴的尾差，`bytes` 为三轨总字节数。`check` 复查容器、段号、清单和总时长。实际画面、文字和音量仍需抽查，诊断信息见目录内的 `.log`。
- 已验证环境为 Windows 11 x64、Python 3.13、系统 .NET Framework 4.x 编译器、FFmpeg 8.1.2（gfxcapture、av1_nvenc、h264_nvenc）、RTX 4060 Ti。[《新家》第二局](../campaigns/new-home-002/summary.md)从主菜单连续录到结算，时长 2 小时 34 分 22 秒，三路各 11 段，校验通过，尾差 5 毫秒。其他 GPU 尚未验证。

## 独立剪辑

每次录制存放在 `.local/recordings/日期-时间-微秒/`，不进入 Git。三轨分别按编号无缝顺接，整条轨道起点对齐到零。AAC 分段落在音频包边界，与视频切点可相差约 21 毫秒，避免逐段对齐或补静音。旧版 WAV 录音仍可检查和预览。

- `game.ffconcat`、`codex.ffconcat`、`audio.ffconcat` 为各轨 FFmpeg 清单，收尾时写入精确时长以支持跨段定位。`session.json` 包含窗口参数、时间基准、分段信息和退出码。
- `events.jsonl` 记录录制期间新增的游戏命令、决策和标记。命令时间对应调用区间，无法确定每个点击的时刻。`markers.srt` 是可独立编辑的字幕，未标记时为空。两路视频均保留干净画面。
- 选项经界面校验并点击后，写入独立的 `choice` 条目，包含可选项、不可用项和所点文字。实际后果要核对下一条游戏事件或状态。旧局无法补录缺失的点击。
- 录制收尾时从公开战役笔记生成 `decisions.ass` 透明决策字幕、`decisions.srt` 纯文本字幕和 `decisions.csv` 时间表。使用 1920×1080 的 ASS 预设时可单独调整标题、理由和位置，过长的文字会截短，完整内容见 CSV。以前录过且有决策标记的目录可执行 `python -m capture.decisions 录制目录` 重新导出这三个文件，已有同名文件将被替换。

需要整轨时，在已通过检查的录制目录内执行下列命令。视频和 AAC 音频均直接封装。音频保留原时间戳，避免把首包的 1,024 个预填充采样计入有效时长。该示例适用于本版 M4A 录音。

```powershell
ffmpeg -n -f concat -safe 0 -i game.ffconcat -c copy -movflags +faststart game.mp4
ffmpeg -n -f concat -safe 0 -i codex.ffconcat -c copy -movflags +faststart codex.mp4
ffmpeg -n -copyts -f concat -safe 0 -i audio.ffconcat -c copy -movflags +faststart game-audio.m4a
```

可选的画中画预览使用 H.264 和 AAC。省略 `--crop` 时显示完整 Codex 窗口。截取局部时按实际布局传入左、上、宽、高，输出文件不能重名。

```powershell
$folder = (python -B rec.py status | ConvertFrom-Json).folder
python -B capture/preview.py $folder --start 0 --seconds 10 --output preview.mp4
```
