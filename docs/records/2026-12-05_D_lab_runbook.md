# 12 月 5 日 D 联调操作单

带上印好的 ArUco 牌。出发前确认 C 的服务地址及本轮 D 令牌，A 用 `bebae8f` 恢复版，B 用 `44db523` 的第二阶段 worker，C 基线为 `b75f292`。由 C 确认最终选用版本和启动设备。上次 C 运行在 Roban 的 `10.129.108.111:8780`。

## P0 · Windows 跑策略，先通整局

### 1. C 启动，A/B 就绪

C 在当前网络裁判目录 `robot_referee/network_service` 运行。若旧服务仍在使用，先结束活动局并等客户端任务空闲。只有同一实例的四个独立令牌才匹配。

```bash
source runtime/team_tokens.sh
.venv/bin/python tools/run_referee_server.py --host 0.0.0.0 --enable-robot
```

A、B 在各自代码所在的 Roban 终端，加载现有 ROS 环境，在终端环境中设置对应令牌和实际 `ROBAN_BASE_URL` 后分别运行。B 的确认终端不要投屏。

```bash
# A 的工作树与 A 的终端
ROBAN_RUNTIME_MODE=robot python3 robot_speech/scripts/speech_agent.py --base-url "$ROBAN_BASE_URL"
# B 的工作树与 B 的终端
python3 robot_cards/stage2/worker.py --mode robot --base-url "$ROBAN_BASE_URL"
```

这一流程所需的是 A 真语音、B 真相机与私密确认、D 纯策略。C 为两种玩法检查 A/B 的 robot 就绪。B 准备默认 `/camera/color/image_raw`，`DICT_4X4_50`、3 帧一致、最小边长 25 px。用现有 ROS/Python 与 B 的 ArUco OpenCV 环境。

### 2. Windows 启动 D

使用工作区的 `.work/Alice_D_motion`（`feat/d-motion-prep`）。P0 无需将 D 部署到机器人，Windows 只需 Anaconda Python 3.12.7 或兼容的 Python 3。

```powershell
Set-Location "$env:USERPROFILE/Documents/ChatGPT/机器人交互/.work/Alice_D_motion"
git status -sb
git log -1 --oneline
$robanC = Read-Host 'C 的 HTTP 地址，例如 http://10.129.108.111:8780'
$env:ROBAN_TOKEN_D = [System.Net.NetworkCredential]::new('', (Read-Host '输入 C 给你的 D 令牌' -AsSecureString)).Password
& 'D:/Anaconda/python.exe' -u robot_strategy/scripts/d_team_agent.py --server $robanC --strategy-only --check-only
if ($LASTEXITCODE -ne 0) { throw 'D 预检未通过，请先核对地址和令牌' }
& 'D:/Anaconda/python.exe' -u robot_strategy/scripts/d_team_agent.py --server $robanC --strategy-only
```

前一条显示协议 1.0、服务实例 ID 和 `authorized lanes=strategy`。后一条显示 `D ready`。C 在 `/console/` 或 `.venv/bin/python tools/manage_module.py list` 看到 A/B/D ready 后建局。D 终端会显示 `mode=mock lanes=strategy`，这是 C 对无硬件计算客户端认可的声明，整局由 C 选择 `robot`。

| 现象 | 查法或备选 |
| --- | --- |
| 连不上 8780 | C 确认启动、监听 `0.0.0.0` 和 IP，Windows 用 `Test-NetConnection <C.IP> -Port 8780`。D 新入口直连局域网。使用旧客户端时沿用对该地址设 `NO_PROXY` 的现场做法 |
| 401 `UNAUTHORIZED` 或 403 `FORBIDDEN` | 分别核对令牌是否有效、是否属于当前服务的 D 角色。无需将令牌打印出来 |
| 409 `MODULE_CONFLICT` | 确认旧的 `run_d_strategy_client.py`、`run_device_peer.py D` 或 D agent 已退出。C 等至少六秒并确认 D 执行器空闲，再用控制台复位 D 或运行 `.venv/bin/python tools/manage_module.py reset --module D --previous-instance-id <旧实例号> --confirmed-idle`。启动新 D 后由 C 手动恢复 |
| `RUNTIME_MODE_MISMATCH` / `MODULE_NOT_READY` | C 用 `manage_module.py list` 核对 A/B 是 robot，D 的 mock 心跳仅声明 `strategy.decide`，三方均 ready 且空闲 |
| C 已重启 | 重新预检服务实例和模块绑定。原活动局按 C 日志归档，重新开局 |
| 新 D 入口临时不可用 | C 主线已有 `robot_referee/network_service/tools/run_d_strategy_client.py --server <C地址>`。一次只连接一个 D。按旧脚本所在环境的代理设置及 C 的绑定复位流程处理 |
| A 或 B 尚未就绪 | C 改开 mock。A 加 `--mock`，B 改 `--mode mock`（可设 `ROBAN_MOCK_CARD=7`）。Windows D 可沿用纯策略，或在 Roban 独立试下方动作。需切换同一角色实例时先按 C 流程复位 |

### 3. 两种玩法及故障回归

| 顺序 | 现场操作 | 通过标准 |
| --- | --- | --- |
| P0.1 玩家猜牌 `robot_hides` | C 选 robot、玩家猜牌。B 把数字面朝机器人完成登记并私密确认。玩家说「大于五吗」「确认」，再问「小于五吗」「确认」，按需追加有区分度的问题。「我确定是七」后按 A 提示确认 | 登记前不开提问窗口，公开页不提前露牌。每条确认题只扣一次，D 终端有 strategy 成功回执，播报和 C 历史一致，最终提交后 C 用登记值判结果。选不同卡时替换最终数字 |
| P0.2 重读、取消和重开 | 正式答复后使用 A 支持的「再说一遍」，再提问并取消一次。随后结束，直接开新局 | 重读逐字沿用原答，次数和 history 长度不变。取消未确认题也不扣次。新局初始七问，旧窗口不能推进新局 |
| P0.3 机器人猜牌 `player_hides` | C 选 robot、机器人猜牌。藏牌不上镜，按当前题清楚答「是」或「不是」，任选一问测试一次假话。最终猜测确认锁定后才把牌面朝镜头，接受 A 揭牌复述并确认 | 盲猜阶段无 B 登记，明确回答随后直接记一次。D 七问内可给出唯一数，B 活动时间在最终猜测锁定后，C 据揭牌和假话数判结果 |
| P1.1 明确改口和收音恢复 | 用恢复版 A，在允许更正窗口说「上一题我答错了，应该不是」。再单说「不是」。单独测试一次沉默并按提醒重答 | 更正仅改变最近历史，次数不变并重算。单独否定属于当前题。一次沉默可恢复，未扣次。若改口语音不稳定，先用明确回答继续 P0 |
| P1.2 三局、十局与导出 | 优先完成阶段三连续三局，将一次假话、取消、重读分配到各局。时间允许再做双角色连续十局，用 C 控制台查看结果和公开导出 | 单列每局使用的版本和模式、人工介入和异常。终止或无效局保留真实结局 |

## P1 · 复测稳定动作，有条件再接 C 和 B

若核心流程已稳定且有独立 Roban 终端，将本地 `robot_strategy/` 从上述提交放入独立测试目录。记录 `git rev-parse --short HEAD`，保留机上旧版本。可在 Windows 从当前提交导出源码。

```powershell
git archive --format=zip -o "$env:TEMP/roban-d-1205.zip" HEAD robot_strategy
```

在机器人已加载 Noetic 和厂商工作区的终端进入解压目录。先协调 A 的录音和自动转头、其他动作发布者与现场停止方式，确认 ID 2 控制权、两个队列为零、机器人站稳，逐项试验。

```bash
python3 robot_strategy/scripts/head_action.py center
python3 robot_strategy/scripts/head_action.py nod
python3 robot_strategy/scripts/head_action.py shake
rosservice call /MediumSize/BodyHub/GetMasterID get
rosservice call /MediumSize/BodyHub/GetStatus get
```

点头、摇头与播报独立对照。一次只选一项执行，并等待 `/aiui/play_end` 与 BodyHub 完成后才做下一项。请 A 同时观察终端里的起声与结束信号。

```bash
python3 -u robot_strategy/scripts/head_action.py nod --seconds 1 --run &
d_pid=$!
sleep 0.30
rosservice call /aiui/text_to_speak '是。'
wait "$d_pid"
```

摇头将动作改为 `shake --seconds 1 --run`，台词改为「不是。」，请求等待 0.50 秒。回正单独用 `python3 robot_strategy/scripts/head_action.py center --run`。通过标准是方向正确、目标缓存到达、`controller_completed`、最终回到 `pause`，且人工观察无异常。如果头部从抬头结束位出发，先回正，再点头或摇头。连续动作的 12 月 3 日反馈见 [原实测记录](2026-12-03_D_voice_motion.md)。

**C 自动动作验收**只在 C 提供独立的动作联调实例时执行。结束当前局，停止 Windows D 并让 C 复位其绑定。机器人运行同一个 D 进程，分别领取 strategy 和 motion。

```bash
read -rsp 'D 令牌: ' ROBAN_TOKEN_D
printf '\n'
export ROBAN_TOKEN_D
python3 -u robot_strategy/scripts/d_team_agent.py --server "$ROBAN_BASE_URL" --mode robot --check-only
python3 -u robot_strategy/scripts/d_team_agent.py --server "$ROBAN_BASE_URL" --mode robot
```

确认 A 的答案任务 `task.started` 之后 C 发同一 `sync_group_id` 的动作，D 用控制器反馈回成功。同一答案重播最多保持原动作记录，不再派动作。真实起声偏移现场测。出现 `Control state unknown` 时停止继续触发动作，核对实际控制器空闲，按 C 的模块复位流程处理。C 主线没有打开派发的命令行参数，保持无动作 P0 路线即可继续整局。

**看牌与回正**先用固定牌位完成 P0，再由 B 协助标定目标。以现场读出的度数设置 `YAW` 和 `PITCH` 后运行 `python3 robot_strategy/scripts/head_action.py look_at_cards --card-target "$YAW" "$PITCH"` 预览。征得现场确认后加 `--run`，等控制器到位，B 再采新帧并确认稳定识牌，最后回正。标定通过后才给 D agent 设置同样的 `--card-target`。盲猜开局保持不看牌。

## P2 · 比较交互表现

- 点头和摇头用 `head_action.py nod --lively`、`shake --lively` 先比对轨迹，再视情况用同一句台词做实机对照。点头首拍较短，双拍总长预览为 2.30 秒。只在自动动作对照局按需加 `--answer-style lively`。原节拍可直接回退。
- `game_gesture.py think`、`win_fast`、`lose` 逐项预览。供应商文件可读时应显示 `source_checked: true`。全身动作由现场保护并协调执行，按需用 `timeout --signal=INT --kill-after=5 30 python3 -u robot_strategy/scripts/game_gesture.py win_fast --run` 单独验证。若只看到瞬时 SDK 返回并且人眼未见运动，检查本次 ROS 话题订阅、末端缓存和姿态。胜局默认旧版 `win` 仍可对照。
- `greet` 和 `win_open` 先确认厂商源文件预览和两项手臂终点。A 按 [TTS 排查](2026-12-03_D_sources/Roban-TTS-只读排查-2026-12-03.md) 在独立试听中比较已授权发音人和整句韵律。胜败台词纳入正式玩法需要 C 采用对应台词并给出动作调度。
