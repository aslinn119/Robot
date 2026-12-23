# V2 实机录制基线 · 2026-12-23

V2 是团队最终提交和录制版本。此次同步以现场设备上实际运行的 C/D 为准。

| 模块 | 实机源目录 | 录制配置 |
| --- | --- | --- |
| C 裁判 | `~/roban_c_lively/Roban-V2-Night` | 18782，实机动作、`think_gaze` 开场、揭牌定位、可配置规则和 V2 会话 |
| D 策略与动作 | `~/team_project_d/roban_v1v2_20261217_tRet4K/V2` | `hog320`，点头 13°、摇头 ±12°，每段 1 秒 |

仓库主目录中的 `robot_strategy` 供 C 工作台加载。D 实机副本的 `operator.py` 和 `rules_dialog.py` 与 C 不同，原样保存在本目录的 `D/robot_strategy` 下。准备部署目录时会自动应用这两份文件。仓库保留此前 0.8 秒候选的提交历史。

## 生成录制副本

在本分支的 Git 检出中执行以下命令，最后一个参数为尚不存在的目录。脚本只生成文件。

```bash
python3 deployments/2026-12-23_v2_recording/prepare.py /path/to/v2-recording
```

输出 `C/` 和 `D/` 各有一个 `SHA256SUMS`，文本统一以 LF 保存。C 从其目录内用 `bash start_c.sh` 启动，依赖机器人已有的裁判虚拟环境与本地令牌文件。D 从其目录内用 `bash start_d.sh` 启动，依赖 ROS 和现场分配的 D 令牌。两条启动命令用于需要重新部署时，现场已有进程时沿用正在联调的实例。
