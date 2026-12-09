# 12 月 5 日 D 联调操作单

## 最新 GitHub 基线的自动动作版

本次复核的 GitHub 主线为 `444939cd961b007c4bf9840299f3c29b55a1fd8c`，本地独立仓库为 `.work/Robot_latest_motion`。干净回退基线在 `codex/roban-pre-motion-1205`，动作改动保存在 `codex/roban-motion-live-1205` 的工作树。Roban 上原联调程序仍在 `/home/lemon/roban_integration_20261203/Robot/robot_referee/network_service`，Git HEAD `49b60df` 加现场改动，保留原代码、令牌配置、虚拟环境和启动方式。它与 GitHub 基线是两个版本。

自动动作版已暂存在 Roban 的 `/home/lemon/team_project_d/next_game_auto_1g7xIY`，启动帮助、Python 3.8 语法和传输哈希通过。源码与 C 的正常派发合并，复用同一个 D 客户端。保留点头 10°、摇头左右 12°、思考抬头后回正、加快偷笑和示教鞠躬。C 从 D 任务开工回执起分别按 0.30、0.50、1.90、0.90 秒的历史标定值放行对应语音，实际起声偏差待实机量测。识牌沿用原来的 B 流程，不下发看牌动作。

本地 D 35 项、C 167 项通过。使用真实 HTTP 处理逻辑和设备替身分别验证两种玩法及无动作配置。动作回归覆盖答语配对、重读不触发、已知启动失败继续、思考抬头后回正、胜败和新局切换。机上未触发动作。

### 本局结束后统一切换一次

1. 确认上一局已结束、上一句播报完成、机器人站稳、执行器空闲、同一关节没有其他控制。由现场协调 A 的声源转头。退出 Windows 上的纯策略 D，D 通知监听可保留。
2. C 停止原裁判后，在原来已加载令牌的终端运行下列命令。脚本检查 8780 已释放，在机器人本地备份裁判日志，再沿用原端口和日志位置。A、B 使用原客户端和令牌按既有方式接回新实例。

   ```bash
   bash /home/lemon/team_project_d/next_game_auto_1g7xIY/start_c.sh
   ```

3. D 在 Roban 上从用于 D 的终端启动一次。脚本检查控制 ID 为 2、状态及队列、厂商动作源，再预检并启动同一个策略／动作客户端。若终端尚未设置 `ROBAN_TOKEN_D`，仅提示输入一次。

   ```bash
   bash /home/lemon/team_project_d/next_game_auto_1g7xIY/start_d.sh
   ```

4. C 看到 A、B、D 均为 `ready` 后按平时方式开局。玩家猜牌局自动触发机器人答语的点头、摇头。机器人猜牌局自动触发首问前的思考抬头、语音和回正。两种玩法的正常胜败都自动触发对应反馈。后续每局沿用这套进程。

如需回退，先确认当前局已结束和执行器空闲，停止动作版 D 和候选 C。在原 C 终端执行 `bash /home/lemon/team_project_d/next_game_auto_1g7xIY/start_c.sh rollback`，A、B 正常接回，Windows D 恢复纯策略。旧 C 源码、虚拟环境和配置留在原处。终态不明时先确认控制器，不能用重启代替物理确认。

## 当前现场裁判版本的动作切换

以下内容记录之前按现场代码适配的候选。新一轮使用上方 `444939c` 基线版本。

12 月 5 日 12:04 的现场 C 目录为 `/home/lemon/roban_integration_20261203/Robot/robot_referee/network_service`。目录 Git HEAD 为 `49b60df`，实际源码已叠加故障通知、结束清理和重连处理，与 GitHub 主线 `81cf0a9` 及旧 `b75f292` 补丁基线均有差异。使用现场源码适配的 C 候选和独立机上目录。当前对局继续使用原 C 与 Windows D，等确认结束后才切换。

机上候选目录为 `/home/lemon/team_project_d/next_game_motion_rUWYoR`。D 的点头 10° 和左右摇头 12° 预览通过。`win_fast`、`lose` 均读到匹配哈希的厂商动作，标称分别为 4560、4100 毫秒。只读检查时 BodyHub 为控制 ID 2、`pause`、两个队列为零。实际切换时回读一次，因为现场状态会变。

本地 C 167 项、D 35 项通过。有动作和无动作配置分别跑通两种玩法的设备替身流程。动作路径覆盖答语、重读去重、已知启动失败、看牌回正、胜败动作及局末队列挡住过早开新局。两个候选包在 Roban 校验哈希通过，C 候选只运行过 `--help`，D 只运行过预览。

### 本局结束后切换

1. 确认上一局已结束、A 播报完成、执行器空闲。停止 Windows 上的 D **策略客户端**。D 通知监听可继续运行。
2. C 在原终端停止原裁判一次，沿用已加载的四个令牌及原端口，再启动机上独立候选。使用原日志目录前必须确认原后端已经退出。第一次优先开 `--enable-motion`。若现场同时确认站姿和全身控制条件，再加 `--enable-result-motion`。看牌角度需标定后才能加 `--enable-card-motion`。

   ```bash
   C_ROOT=/home/lemon/roban_integration_20261203/Robot/robot_referee/network_service
   MOTION_ROOT=/home/lemon/team_project_d/next_game_motion_rUWYoR
   cd "$C_ROOT"
   .venv/bin/python -u "$MOTION_ROOT/c_candidate/tools/run_referee_server.py" \
       --host 0.0.0.0 --port 8780 --enable-robot --enable-motion \
       --journal-dir "$C_ROOT/runtime/network_private"
   ```

3. A 和 B 用原命令、原令牌接回新的 C 实例。和 A 协调暂停声源转头，确认只有一套动作控制程序给头部发指令，并核对 BodyHub ID 2、`ready` 或 `pause`、两条队列均空。D 在 Roban 的终端执行下列命令。若 C 也开启了局末动作，在预检及正式命令中都加 `--result-style full-body`。

   ```bash
   source /opt/ros/noetic/setup.bash
   source "$HOME/robot_ros_application/catkin_ws/devel/setup.bash"
   cd /home/lemon/team_project_d/next_game_motion_rUWYoR
   read -rsp 'D 令牌: ' ROBAN_TOKEN_D
   printf '\n'
   export ROBAN_TOKEN_D
   python3 -u robot_strategy/scripts/d_team_agent.py --server http://127.0.0.1:8780 --mode robot --check-only &&
   python3 -u robot_strategy/scripts/d_team_agent.py --server http://127.0.0.1:8780 --mode robot
   ```

4. C 看到 A/B/D 都 `ready` 后，选「玩家猜牌」以触发机器人的「是／不是」答语。检查同一 `sync_group_id` 下的 A 播报、D 动作回执、本轮计次和下一轮。标注过的 0.30/0.50 秒是旧单项试验中先启动动作脚本、再请求 TTS 的等待。本轮由 A 开工事件触发动作，用实际声画时间差评估，保留已通过的角度和动作节拍。

### 快速退回纯策略

若仅是已知的动作启动失败，C 会保留失败回执且可继续语音流程。若 D 报 `Control state unknown`，现场先核对动作已停和控制器空闲。待当前局结束或由 C 明确结束本局后，停止动作版 D，C 停止候选后用原裁判启动命令恢复 `--enable-robot`。同一日志目录只会有一个 C 进程。A/B 接回裁判，Windows D 重新以 `--strategy-only` 启动。

思考抬头已有独立实机记录，自动触发与回正时机仍待 C 确定，所以本轮不编入正式流程。看牌回正的候选已通过替身验证，牌区角度与实际新帧待现场标定。真实触发、声画同步、全身稳定性和整局表现均须上机记录。

## 原有无动作操作及单项参考

带上印好的 ArUco 牌。出发前确认 C 的服务地址及本轮 D 令牌，A 用 `bebae8f` 恢复版，B 用 `55cd842` 的第二阶段 worker，C 基线为 `b75f292`。由 C 确认最终选用版本和启动设备。上次 C 运行在 Roban 的 `10.129.108.111:8780`。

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
# B 按自己的 LAB_GUIDE 配好相机和实际 C 地址
python3 robot_cards/stage2/worker.py --mode robot --config robot_cards/stage2/interface.local.json --check
python3 robot_cards/stage2/worker.py --mode robot --config robot_cards/stage2/interface.local.json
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

使用随本次工作树打包的 `roban-d-1205-motion-candidate.zip`。部署前核对 SHA-256。`git archive HEAD` 会取到 `71f5caa`，适用于上一版入口。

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

**C 自动动作验收**由 C 在独立副本审阅并应用 [C 候选补丁](../../robot_strategy/tools/c-motion-candidate-b75f292.patch)，先用 `--enable-robot --enable-motion` 验证正式答语。结束当前局，停止 Windows D 并让 C 复位其绑定。Roban 上同一个 D 进程分别领取 strategy 和 motion。

```bash
read -rsp 'D 令牌: ' ROBAN_TOKEN_D
printf '\n'
export ROBAN_TOKEN_D
python3 -u robot_strategy/scripts/d_team_agent.py --server "$ROBAN_BASE_URL" --mode robot --check-only
python3 -u robot_strategy/scripts/d_team_agent.py --server "$ROBAN_BASE_URL" --mode robot
```

确认 A 的答案任务 `task.started` 之后 C 发同一 `sync_group_id` 的动作，D 用控制器反馈回成功。重读沿用原答，动作只触发一次。D 日志有执行器起动时间，实际起声偏移现场用观察或录像记录。出现 `Control state unknown` 时核对执行器是否空闲，由 C 按复位流程处理。需要继续无动作整局时，使用 P0 的 C 和 D 参数。

**看牌与回正**由 B 协助标定。以现场读出的度数设置 `YAW` 和 `PITCH` 后运行 `python3 robot_strategy/scripts/head_action.py look_at_cards --card-target "$YAW" "$PITCH"` 预览。单项确认后，C 加 `--enable-card-motion`，D 加 `--card-target "$YAW" "$PITCH"`。确认 C 先收到 D 到位，再发 B 采集，B 回执后发 D 回正。回正之后才进入登记或揭牌确认。机器人猜牌开局保持盲猜。

**局末和新局**用 `game_gesture.py win_fast --managed` 和 `game_gesture.py lose --managed` 确认 `source_checked: true`，再按现场条件逐项验证受管执行。C 加 `--enable-result-motion`，D 加 `--result-style full-body`。检查两种机器人角色的胜败映射，观察 A 的播报和 D 的报告都结束后 C 是否可以建下一局。

## P2 · 比较交互表现

- 点头和摇头用 `head_action.py nod --lively`、`shake --lively` 先比对轨迹，再视情况用同一句台词做实机对照。点头首拍较短，双拍总长预览为 2.30 秒。只在自动动作对照局按需加 `--answer-style lively`。原节拍可直接回退。
- `game_gesture.py think`、`win_fast`、`lose` 逐项预览。供应商文件可读时应显示 `source_checked: true`。全身动作由现场保护并协调执行，按需用 `timeout --signal=INT --kill-after=5 30 python3 -u robot_strategy/scripts/game_gesture.py win_fast --run` 单独验证。若只看到瞬时 SDK 返回并且人眼未见运动，检查本次 ROS 话题订阅、末端缓存和姿态。胜局默认旧版 `win` 仍可对照。
- `greet` 和 `win_open` 先确认厂商源文件预览和两项手臂终点。A 按 [TTS 排查](2026-12-03_D_sources/Roban-TTS-只读排查-2026-12-03.md) 在独立试听中比较已授权发音人和整句韵律。胜败台词纳入正式玩法需要 C 采用对应台词并给出动作调度。
