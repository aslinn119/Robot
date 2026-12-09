# Roban 多轮猜牌机器人——D 模块（策略与动作）交付说明

截至 2026 年 12 月 5 日，D 的双玩法策略已接入团队主线，可通过 C 裁判投入使用。标准点头、摇头、思考抬头与回正、胜局偷笑和败局鞠躬均在 Roban 上做过独立实测。答语动作、看牌回正和局末动作的自动派发另有可接入的候选版本，已通过设备替身联调，待真实设备整局验证。

12 月 5 日更新的自动动作版以 GitHub `444939c` 为基线，工作树为 `.work/Robot_latest_motion` 的 `codex/roban-motion-live-1205`，同提交的干净基线保存在 `codex/roban-pre-motion-1205`。答语、首问思考抬头后回正和正常胜败均自动执行，暂不派发看牌。新版通过 C 167 项、D 35 项及双玩法设备替身验证，机上自动效果仍待实测。一次性切换及回退见[现场操作单](docs/records/2026-12-05_D_lab_runbook.md)。A、B 沿用当前接入协议，C 切换后使用新实例重新连接。下文的 `b75f292` 和现场补丁均为此前候选记录。

## 1. 模块任务与职责

D 根据游戏状态给出下一问、最终猜测或回答建议，并执行 C 下发的机器人动作，返回执行结果。A 负责收音、意图解析、播报和播放状态。B 负责取图、识牌、登记及揭牌相关的视觉任务。C 负责游戏状态、秘密牌值、提问计次、胜负核验以及对 A、B、D 的任务派发。

- **机器人猜牌（`player_hides`）**。开局盲猜。D 根据已提交的公开问答和剩余次数，从 1～10 中维护候选数字，给出下一问或最终猜测。遇到玩家明确改口，D 根据 C 更新后的历史重新推理。锁定最终猜测后，才进入揭牌。
- **玩家猜牌（`robot_hides`）**。B 先识别并私密确认展示的卡牌，由 C 保存。D 根据当前问题、本方牌值、题序和同局种子生成「是／不是」建议，支持全真或至多一次假答。同一局的同一问题重试时返回一致建议，由 C 校验、提交和计次。

## 2. 开发与运行环境

| 项目 | 交付环境 |
| --- | --- |
| 本地开发和纯策略客户端 | Windows，Anaconda Python 3.12.7。策略、HTTP 客户端和头部轨迹预览可用 Python 标准库运行 |
| 机器人动作客户端 | Roban，Ubuntu、ROS Noetic、Python 3.8.10。动作执行依赖 `rospy`、BodyHub 消息与服务。全身动作另需机器人已有的厂商动作源码和 `lejulib` |
| 模块通信 | 局域网 HTTP/JSON，团队协议 v1.0，C 常用端口 `8780`。D 从 `ROBAN_TOKEN_D` 读取本次服务分配的令牌 |
| 实机动作反馈 | 头部命令通过 `/MediumSize/BodyHub/HeadPosition` 发布。全身动作复用厂商轨迹执行器。执行前检查控制 ID、状态和队列，完成时核对指令角缓存。语音完成由 A 根据 `/aiui/play_end` 回报 |

## 3. 已交付的功能

| 功能 | 实现和当前可用性 |
| --- | --- |
| 双玩法策略 | **已接主线**。猜牌支持严格大于、严格小于、等于，以及至多一次错误回答的候选更新。可在多个合法开场间轮换，接收更正历史后重新计算。玩家猜牌时，答复计划由本局种子固定。已通过双玩法软件验证，并有现场 HTTP 模拟对局记录 |
| 标准头部动作 | **独立实机通过**。`nod`、`shake` 和 `center` 可单独执行。机器人回答「是」对应点头，回答「不是」对应摇头，真假答复采用相同映射。答语自动触发需使用动作候选 |
| 语音与动作配合 | **独立实机通过，自动派发已离线验证**。已实测标准答语、思考抬头和局末动作配合播报。候选按播报任务开工事件关联同组动作，重读只播原答。D 区分动作启动前失败和开始后终态不明，后者暂停领取后续动作 |
| 看牌姿态与回正 | **回正独立实机通过，自动看牌已离线验证**。`look_at_cards` 使用现场标定的水平角和俯仰角。候选按允许的游戏状态执行「到位→B 采集→回正→确认」。实际牌区角度、到位后新帧及实牌识别效果待联合验证 |
| 思考动作 | **已有独立实机动作**。厂商 `head_toward_face` 可配合「我想好了。」抬头，已实测回正后衔接点头。头部简化版 `think` 另有预览，正式流程中的思考动作触发点待确定 |
| 胜败动作 | **独立实机通过，自动派发已离线验证**。正常胜局用加快偷笑 `win_fast`，败局用示教鞠躬 `lose`。候选按机器人在本局的角色判断胜败，局末语音与动作均结束后才开放下一局 |
| 可选表情 | **离线候选**。有短节拍点头、摇头、头部庆祝，以及开场招呼 `greet` 和胜局张臂 `win_open`。手臂动作已用合成帧检查轨迹，具体姿态和效果待上机 |

## 4. 交付位置与主要文件

| 版本 | 内容和获取方式 |
| --- | --- |
| 团队主线 `b75f292` | 含双玩法策略、C 的策略适配和纯策略客户端 `robot_referee/network_service/tools/run_d_strategy_client.py`。主线裁判默认关闭自动动作派发。[团队主线](https://github.com/aslinn119/Robot/tree/b75f292d9ee8544cfb35c9e383e7a7a97cb319ef) |
| GitHub `feat/d-integration-handoff`，`b10c812` | 可直接获取 D 双队列客户端，支持 `--strategy-only`、`--check-only` 和既有头部动作接收端。[D 交接分支](https://github.com/aslinn119/Robot/tree/b10c8120743edd339bce290a416553568d739867) |
| 本地稳定副本 `feat/d-platform-strategy`，`f2714e4` | 保存加快偷笑节拍与实机记录。GitHub 同名分支目前为 `35ba517`。[GitHub 同名分支](https://github.com/aslinn119/Robot/tree/35ba51771853c1cb07dfe37089e9421f80503ad1) |
| 本地 `feat/d-motion-prep`，基线 `71f5caa` | 工作树含受管全身动作、最新 D 客户端及可选 C 补丁。当前候选改动保存在本地，由 D 提供 `roban-d-1205-motion-candidate.zip`，可按需交付整包或单独的 C 补丁 |

| 文件 | 用途 |
| --- | --- |
| `robot_strategy/src/robot_strategy/strategy.py`、`hide_plan.py`、`team_strategy.py` | 候选更新和选问、藏牌回答计划、团队策略接口 |
| `robot_strategy/scripts/d_team_agent.py`、`robot_strategy/src/robot_strategy/team_agent.py`、`team_motion.py`（与 `team_agent.py` 同目录） | 登录裁判、拉取任务、发送心跳和回执，将动作命令映射到本机脚本。策略与动作分开执行，关节动作串行 |
| `robot_strategy/scripts/head_action.py`、`robot_strategy/src/robot_strategy/head_motion.py` | 头部动作执行和轨迹规划，提供预览、转折点及完成反馈 |
| `robot_strategy/scripts/game_gesture.py`、`robot_strategy/config/game_gestures_v1.json` | 全身动作入口及全身点头、摇头的轨迹快照。执行时读取机器人现有厂商动作源文件，更新节拍和示教姿态由脚本生成 |
| `TEAM_INTERFACE.md` 与 C 的 `CARD_GAME_RULES.md`、`ANSWER_FLOW.md` | HTTP 命令与回执定义，以及现行盲猜、揭牌和改口流程。以主线 C 的流程文档为准。[团队接口](https://github.com/aslinn119/Robot/blob/b75f292d9ee8544cfb35c9e383e7a7a97cb319ef/TEAM_INTERFACE.md) · [C 流程文档](https://github.com/aslinn119/Robot/tree/b75f292d9ee8544cfb35c9e383e7a7a97cb319ef/robot_referee/network_service/docs) |
| [`robot_strategy/tools/c-motion-candidate-b75f292.patch`](robot_strategy/tools/c-motion-candidate-b75f292.patch) | 供 C 审阅的本地候选补丁，增加自动答语、看牌回正和局末动作三个实机选项，已核对可应用于 `b75f292` |
| [`robot_strategy/tools/c-motion-candidate-live-1205.patch`](robot_strategy/tools/c-motion-candidate-live-1205.patch) | 适配 12 月 5 日现场部署源码的同一功能。现场使用独立目录中的候选包，保留原 C 部署 |

## 5. 启动与单项调用

### 5.1 启动纯策略客户端

从包含 `robot_strategy/` 的仓库根目录运行。先在终端设置 `ROBAN_BASE_URL` 为 C 提供的实际地址，将当前裁判实例的 D 令牌设为环境变量 `ROBAN_TOKEN_D`。以下命令使用 GitHub D 交接分支或新版动作包。Windows 可把 `python3` 替换为本机 Python 3 的完整路径。

```bash
python3 robot_strategy/scripts/d_team_agent.py --server "$ROBAN_BASE_URL" --strategy-only --check-only
python3 -u robot_strategy/scripts/d_team_agent.py --server "$ROBAN_BASE_URL" --strategy-only
```

预检检查协议及策略通道访问权限。正式启动后由 C 确认 D 为 `ready`。纯策略客户端上报的 `runtime_mode=mock` 表示 D 只运行计算，由 C 选择是否开实机局。若手头只有团队主线，可改用 `python3 robot_referee/network_service/tools/run_d_strategy_client.py --server "$ROBAN_BASE_URL"`。同一裁判实例只连接一个 D 客户端。遇到旧绑定冲突，由 C 在执行器空闲后复位旧实例。

### 5.2 单项预览与实机调用

纯策略可在仓库根目录运行 `python3 robot_strategy/scripts/verify_strategy.py --all-openings`，验证全真及至多一次假答的合法路径能否在七问内唯一确定牌值。

以下命令默认预览。看牌的 `YAW` 和 `PITCH` 为现场标定的度数，在终端中设置后再预览。机器人上运行全身动作预览时，`source_checked: true` 表示通过了厂商源文件检查。

```bash
python3 robot_strategy/scripts/head_action.py nod
python3 robot_strategy/scripts/head_action.py shake
python3 robot_strategy/scripts/head_action.py center
python3 robot_strategy/scripts/head_action.py look_at_cards --card-target "$YAW" "$PITCH"
python3 robot_strategy/scripts/game_gesture.py think --managed
python3 robot_strategy/scripts/game_gesture.py win_fast --managed
python3 robot_strategy/scripts/game_gesture.py lose --managed
```

在 Roban 实际执行时，加载 ROS 与厂商工作区，由现场协调同关节的其他发布者（包括声源转头），确认控制 ID 为 `2`、状态为 `ready` 或 `pause`、全身队列为空，再给所选命令加 `--run`。以控制器完成回执与现场观察共同确认动作效果。`--managed` 使用已准备的控制会话和完成检查。

### 5.3 启用 C 的动作候选

C 可在 `b75f292` 的独立副本中，从仓库根目录执行 `git apply --check "$PATCH_FILE"` 和 `git apply "$PATCH_FILE"`，其中 `PATCH_FILE` 指向第 4 节的补丁文件。C 在原裁判启动命令上保留 `--enable-robot`，按功能选择下列参数。

| 功能 | C 启动参数 | D 启动参数 |
| --- | --- | --- |
| 答语点头和摇头 | `--enable-motion` | 标准节拍为默认值 |
| 观察牌区、采集后回正 | `--enable-card-motion` | `--card-target "$YAW" "$PITCH"` |
| 胜败动作 | `--enable-result-motion` | `--result-style full-body` |

在 Roban 用动作候选包启动 D。同一个进程同时处理策略和动作通道，按上表给预检和正式启动附加所需的 D 参数。

```bash
python3 -u robot_strategy/scripts/d_team_agent.py --server "$ROBAN_BASE_URL" --mode robot --check-only
python3 -u robot_strategy/scripts/d_team_agent.py --server "$ROBAN_BASE_URL" --mode robot
```

## 6. 与其他模块的对接

- **C（裁判）**已通过 `strategy.decide` 使用 D 的策略。`guess_next` 传公开问答和剩余次数，接收下一问或最终猜测。`answer_question` 传机器人方牌值、正式问题和本局参数，接收回答建议。采用动作候选时，由 C 在 `motion` 队列下发 `motion.execute`，D 按原任务信封回传结果，成功时返回动作名与 `executed=true`。动作 `nod`、`shake`、`look_at_cards`、`reset_pose`、`celebrate` 沿用 v1.0 的约定，`bow` 是候选补丁新增的败局动作值。
- **A（语音）**沿用现有 `speech.say` 与任务回执。候选由 C 在收到 A 的 `task.started` 后派发答语或局末动作，可通过 `sync_group_id` 对照播报和动作。A 继续根据播放完成事件回执，D 另报动作结果。A 可沿用 `bebae8f` 的现有客户端代码和配置，实际声画偏差仍需现场观察。
- **B（视觉）**继续通过 C 接收 `vision.capture` 和登记确认任务。采用看牌候选时，C 在收到 D 的到位回执后才派 B 采集，B 返回结果后 C 再派 D 回正。B `55cd842` 沿用原接口与实机相机配置，需与 D 一起确认牌区角度及新帧条件。

## 7. 测试与验证结果

12 月 3 日的独立动作与语音测试为 Roban 实机结果。角度取自 BodyHub 指令缓存，动作是否可见及配合效果由现场观察确认。

| 实机项目 | 代表性结果 |
| --- | --- |
| 点头、摇头配答语 | 点头俯仰 `0° → 10° → 0°`，脚本约 2.27 秒。摇头 `0° → 12° → −12° → 0°`，脚本约 3.29 秒。分别在启动动作脚本后等待 0.30、0.50 秒发起播报，现场观察起动基本同步。等待值是播报请求时点，实际起声差待测 |
| 思考抬头、回正、接点头 | 抬头终点俯仰约 −20°，动作约 4.02 秒。控制器回正后可从零角接点头，现场确认衔接顺畅 |
| 胜败动作与新局衔接 | 加快偷笑约 4.57 秒，示教鞠躬约 4.11 秒。两种局末动作均与台词配合测试，收到播报结束和动作完成反馈后接新局台词，现场通过 |

- **现场网络联调**。Roban 上的 C 和 Windows D 完成真实 HTTP 连接，C 重启后 D 恢复 `ready`。另有一局机器人猜牌记录，B、C、D 通过实际 HTTP 通信，A 使用文本替身，B 使用模拟牌。四问后锁定数字 7，模拟揭牌核验成功。[C 现场验收清单](https://github.com/aslinn119/Robot/blob/b75f292d9ee8544cfb35c9e383e7a7a97cb319ef/robot_referee/network_service/docs/C_ACCEPTANCE_CHECKLIST.md)
- **设备替身联调**。以 C `b75f292` 和本地补丁、A `bebae8f`、B `55cd842` 验证两种玩法，覆盖改口重算、重读去重、动作已知失败、看牌回正和局末衔接。策略回归覆盖 10 种合法开场的 582 条结束路径，最多 7 问。[独立实机记录](docs/records/2026-12-03_D_voice_motion.md) · [功能核查与复现命令](docs/records/2026-12-04_D_progress_and_motion.md)

## 8. 当前限制与待完善内容

- 真语音、实牌和自动动作同时参与的双玩法整局待验收。自动答语的声画时序、D 到位后 B 的实牌新帧、受管全身动作和连续新局是主要验证项。
- 看牌姿态需要现场标定。思考抬头的正式触发点尚待确定。短节拍和手势备选仍需验证实际姿态与表现，接牌与夹持仍处于个人示教探索。
- 动作完成回执主要依据控制器队列、状态与指令角缓存，机械运动效果需要现场观察。动作终态不明时，由现场核对执行器状态并由 C 处理恢复。
