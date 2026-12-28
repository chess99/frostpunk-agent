# Frostpunk 与 Codex 双路录制

在项目目录执行 `python -B rec.py`。只录选定的两个窗口和 Frostpunk 进程树的声音。不会主动启动游戏、点菜单、读档、控制 Codex、修改系统音量、录麦克风或上传素材。桌面需登录，录制控制器无需显示窗口，无需安装 MCP 或启动 OBS。

## Agent 录制流程

用户明确要求录制时使用。正式开局前先在主菜单开始录制，看到 recording 再操作游戏。录制期间 Codex 窗口可以被游戏遮挡，但不要最小化、换会话或改变布局。切换会话、弹出账号信息、显示文件路径或聊天内容都会进入视频。推荐独立窗口，关掉侧栏和不相关面板，公开前自行检查隐私。只能记录可见内容。

```powershell
python -B rec.py doctor
python -B rec.py start
python -B rec.py status
python -B rec.py mark '第 8 天 · 保留矿井，为前哨运输留出仓容'
python -B rec.py stop
python -B rec.py check
```

- `doctor` 列出候选、PID、窗口号、分辨率和可用磁盘。首次编译音频采集器，输出在 `.local/record-tools`。找不到程序时确认桌面及进程查询权限。多个候选必须显式传入 `--game-hwnd 数字 --codex-hwnd 数字`，取本次 doctor 输出。只允许 Frostpunk.exe 与 Codex.exe / ChatGPT.exe；无桌面捕获兜底。
- `start` 隐藏后台运行，默认 60 fps 游戏、15 fps Codex、每 900 秒分段。可用 `--fps 30` 降负载。`--segment 300` 改成每 5 分钟分段。`start --seconds 10` 定时停止。需要在同一终端进程里持续等待时用 `record` 替代 `start`。
- 启动约两秒后进入统一时间轴。主控按进程建立 WASAPI 回环，系统未提供指定进程的声音时不会切到桌面混音。窗口关闭、最小化、身份变化、采集失败或磁盘剩余不足 1 GiB 时尝试收尾。操作系统结束主控后，采集子进程也会随其退出，最后一段可能不完整。
- `status` 的 encoded 是已编码的秒数。stale 表示某路编码落后，详见 session.json。窗口长时间不重绘时会重复上一帧；应用停止渲染、窗口切换或游戏独占全屏可能影响画面。优先使用窗口化或无边框。手动录制使用独立采集进程，CPU 和内存带宽开销高于固定时长的游戏直接编码。
- `mark` 只写给观众看的标题和简短决策说明，按统一时钟记点。工具会按录制期间新增的 `fp.py` 计量行制作事件索引，命令时间是调用起止时间，不代表每个游戏内点击的时间。旧日志只有秒级精度。
- 收尾时先等游戏结算和可见解说结束，再 `stop`。检查状态为 done、tail_ms 处于合理范围，最后用 check 核对分段。check 只检查容器和时长，画面正确性和实际音量另行抽查。停止超时先查状态，避免重复开录。需要排查时查该目录的 .log。
- 小时级素材需要充足空间，按 18+4 Mbps 视频与 48 kHz 双声道 PCM 估算约 11 GB/小时，实际文件大小受 VBR 和画面复杂度影响，建议留双倍余量。

## 后期

每次创建独立的 `.local/recordings/日期-时间-微秒/`，控制命令返回 folder。文件不进入 Git。

| 文件 | 内容 |
|---|---|
| game-0000.mkv | 游戏原画面，含光标，H.264 NVENC |
| codex-0000.mkv | Codex 原窗口，不烘焙到游戏上，H.264 NVENC |
| audio-0000.wav | 仅 Frostpunk 进程树，双声道 48 kHz |
| game.ffconcat / codex.ffconcat / audio.ffconcat | 各轨按时间排列的 FFmpeg 片段清单 |
| session.json | 窗口参数、时间基准、各段时长、退出码、轨道尾差 |
| events.jsonl / markers.srt | 结构化操作与标记、可剪辑字幕。未打标时字幕为空 |

将三轨起点对齐到零即可剪辑。以下示例按 Codex 窗口的左、上、宽、高截取一块区域，放在右下角。坐标只适用于这次测试布局。省略 crop 时显示完整窗口。可用 start 和 seconds 控制预览片段。输出到同一个素材目录，不覆盖现有文件。

```powershell
$folder = (python -B rec.py status | ConvertFrom-Json).folder
python -B capture/preview.py $folder --crop 66 1510 1186 306 --start 0 --seconds 10 --output overlay.mp4
```

前期测试使用 Windows 11 x64、Python 3.13、系统 .NET Framework 4.x 编译器、FFmpeg 8.1.2（gfxcapture、h264_nvenc）、RTX 4060 Ti。10 秒游戏标题画面 + ChatGPT 窗口 + 游戏声音已验证。另以本地测试窗口核对覆盖、停帧、分段和手动停止。尚未做整局长录或其他 GPU 兼容性测试。
