# D 实机联调预备

分支 `feat/d-motion-prep` 基于 D 的 `35ba517`。12 月 5 日现场启动以[联调操作单](2026-12-05_D_lab_runbook.md)为准。12 月 3 日实际已测范围见[复盘](2026-12-04_D_lab_review.md)，包括独立点头、摇头、抬头、回正、加快偷笑及示教鞠躬。正式对局中的自动触发仍待实机验证。

## 2026-12-04 课前接入和验证

- C `b75f292` 接受只声明 `strategy.decide` 的 mock D 参与无动作 robot 局。复用 `d_team_agent.py` 和 `team_agent.py` 增加 `--strategy-only`，省去 motion 线程。A/B 实机条件和 C 公共接口按主线原样执行。
- `--check-only` 通过 GET 核对 C 协议及所选 D 通道权限，无心跳和接单回执。新增令牌校验和常见连接错误提示。C 已明确拒收的过期结果清出本地任务，后续任务继续领取。机器人控制状态未确认时仍挂起动作通道。
- 保留 `head_action.py` 上次新增的预览字段。正常分支记录并同步 `game_gesture.py win_fast`，复用实测六段时长及原位姿。默认 `win` 可照常调用。新的入口仍需在机上核对厂商文件和结束反馈。
- 组合测试使用 GitHub `b75f292` 的 C、`bebae8f` 的 A 和 `44db523` 的 B，基于本地 Git 对象及逐文件读取建立 `.work/robot-a-b-c-fixture`。测试使用替身传输和设备，B 实际解码模拟卡图并上传 JPEG。

| 执行项 | 命令或入口 | 实际结果 |
| --- | --- | --- |
| D 稳定分支 | 设 `PYTHONPATH=robot_strategy/src`，`python -m unittest discover -s robot_strategy/tests -q` | 17 项通过。`win_fast` 目录预览和六帧合成输入验证通过，原位姿及 4560 ms 时长一致 |
| D 提前分支 | 同一命令 | 31 项通过，包含迟到结果、预检、纯策略心跳、重复动作、取消、超时及控制器反馈 |
| 策略路径 | `python robot_strategy/scripts/verify_strategy.py --all-openings` | 1144 节点、582 条合法终止路径，最多七问 |
| A 文本与 D 多局 | 设 `PYTHONPATH=robot_speech/src`，`python robot_strategy/scripts/verify_speech_strategy.py` | 机器人藏牌问答与重试、机器人猜同一张牌连续十局通过 |
| 最新整局验收 | `python robot_strategy/tools/verify_team_flow.py ../robot-a-b-c-fixture` | 三轮共六局通过。覆盖玩家猜牌开局登记、机器人猜牌只在终局揭牌、改口更新历史且不扣次，以及 401/403 和 C 实机准入，设备均为替身 |
| 动作接单 | 在 `.work/roban_c_motion_fixture` 用 Python 运行 `check_motion.py`。PYTHONPATH 包含 `../robot-main-b75f292/robot_referee/network_service/src` 和 `../Alice_D_motion/robot_strategy/src` | C 默认无动作。仅在测试实例开派发后，`nod`、`shake` 均成功回执，重读不重复动作 |
| 动作预览 | `head_action.py` 的 center、nod、shake、think、celebrate、look_at_cards 和两种 lively，`game_gesture.py` 的 think、win、win_fast、lose、greet、win_open | 8 项头部轨迹和 6 项全身目录预览通过。看牌使用模拟角。全身预览 `source_checked=false`，本地无厂商源码，手臂与时长用合成帧验证 |
| 队友软件回归 | C 在 `network_service` 跑 unittest，A 以 pytest 跑解析/IAT/协议，B 跑 stage2/tests | C 专项 14 项通过，完整 137 项运行报 20 个错误，涉及回环连接 10013 及偶发 Windows 原子替换拒绝访问。A 解析/IAT/协议 249 项通过，全量遇首个 HTTP 生命周期断言失败后停测。B 非回环 8 项通过，回环测试因 10013 失败 |

使用 Windows Anaconda Python 3.12.7，B 离线识牌运行在 OpenCV 4.11。整局测试早期逐任务密集写入心跳，遇到一次 `JOURNAL_UNAVAILABLE`。测试脚本改为约两秒发送一次心跳后，连续验证三轮通过。C 日志实现未改。实验室局域网、真实 A/B 设备、正式派发及机上动作反馈需要现场复测。

## 2026-12-03 预备开发记录

| D 职责 | 当前证据 | 现场要核对 |
| --- | --- | --- |
| 机器人猜牌 | 按公开历史更新候选，582 条合法终止路径均在七问内确定 | 真语音确认后才进入历史，插入一次假答仍能结束，重读不计次 |
| 机器人藏牌 | 开局选择固定假答轮次，重复策略请求返回同一个回答 | 实际播报与 C 账本一致，假答的节拍和同类真答一致 |
| 动作客户端 | 一个 D 实例分别领取 `strategy` 和 `motion`，按控制器反馈回执 | 启用 C 派发后核对动作方向、起止时机和异常时的控制器状态 |
| 看牌与回正 | 看牌按标定的绝对角移动并停留，回正复用 `center` | 与 B 找能稳定识牌的位置，按姿态就绪、取帧、回正的顺序验证 |

C 依据已提交答案把「是」映射为 `nod`，「不是」映射为 `shake`。A 开始执行答案播报任务后，C 派发动作。`look_at_cards`、`reset_pose`、`celebrate` 已按协议接入 D 队列，C 当前主线仍需要对应场景的调度。

## 当时的现场启动草案

将本工作树里的 `robot_strategy` 同步到机器人，在其上一级目录打开已加载课程 ROS 环境的终端。先用现有脚本预览两项动作。

```bash
python3 robot_strategy/scripts/head_action.py nod
python3 robot_strategy/scripts/head_action.py shake
```

先确认现场停止方式、头部可动、BodyHub 控制 ID 为 `2`，并让其他会转动头部的节点暂停控制。联动复用现有 `HeadPosition` 接口和逐段角度反馈，播报走 A 的原有接口。默认点头 10°、摇头左右各 12°、每段 1 秒。短节拍版用 `--answer-style lively` 启用。

C 当前的 `ManagedCoordinator` 将 `motion_enabled` 固定为 `False`，`--enable-robot` 只开放实机对局。整机联动需 C 在当次联调实例启用动作派发。停止旧的 `run_d_strategy_client.py` 后启动新的 D 入口。如果 C 仍绑定旧 D 实例，由 C 在确认执行器空闲后复位旧绑定。

将 `C_HOST` 设为 C 电脑的局域网地址，并输入 C 分配的 D 令牌。

```bash
read -rs ROBAN_TOKEN_D
export ROBAN_TOKEN_D
python3 robot_strategy/scripts/d_team_agent.py --server "http://${C_HOST}:8780" --mode robot
```

使用模拟对局时选择 `--mode mock`。它也领取动作命令并回传结果，终端打印 `D mock motion: nod` 或 `shake`。实机看牌需要附上 `--card-target YAW PITCH`，用实际标定的角度替换两个参数。C 收到动作回执后再让 B 采样，观察结束后派 `reset_pose`。

D 在头部脚本报告 `controller_completed` 后回成功，肉眼观察单独记录。若终端提示 `Control state unknown`，由现场确认控制器空闲并复位后再重新启动。

## 动作复用与现场对照

| 动作 | 复用或改动 | 调试观察 |
| --- | --- | --- |
| 短节拍点头、摇头 | 沿用原版动作的往返构形，改为头部专用轨迹。点头为深浅两拍，摇头收尾幅度逐步减小 | 和默认版播同一句，记录第一下动作相对于起声的时间，比较辨识度 |
| 看向牌区、回正 | 复用头部插值和反馈，分别到达标定角度和零角 | B 画面中四角完整、识别稳定，再记录可复现的角度 |
| 思考、庆祝 | 思考时侧看并短暂停顿，庆祝用两次不同幅度的抬头。`think` 为独立调试动作 | 请旁观者只看动作猜含义。庆祝与胜局台词一起再看一次 |
| 开场招呼、胜局张臂 | `greet` 取 `DemoFrame.anthropomorphic_speech` 的手臂帧。`win_open` 取原版伸展手臂的关键帧差分。手臂变化叠加于当前缓存，全身 SDK 仍传入 22 维目标 | 检查站姿是否保持、手势够不够清楚、收手后是否回到同一姿态，比较张臂与已有偷笑 |
| 败局鞠躬 | 复用已有 `lose` 的手摆示教版 | 从侧面确认是否能看到躯干前倾，以及起身是否平顺 |

候选动作可在等待整机时逐项调试。每项单独确认执行并记录目视结果。先做同一句「是」「不是」的节拍对照，再做固定牌位的相机标定。两项结果都可以直接决定最终采用的动作与参数。

```bash
python3 robot_strategy/scripts/head_action.py nod --lively
python3 robot_strategy/scripts/head_action.py shake --lively
python3 robot_strategy/scripts/game_gesture.py greet
python3 robot_strategy/scripts/game_gesture.py win_open
bash robot_strategy/tools/observe_session.sh candidates
```

两项手臂候选为手动验收入口。机器人上预览时确认 `source_checked` 为 `true`，再单项核对动作。独立候选调试期间协调 A 的播报、声源转头和动作发布者。只有 `celebrate` 的头部版本已接到 C 约定的网络动作名。

## 2026-12-03 Roban 单项实测

按银灯提供的现场复测结果记录。先启动头部动作脚本，再按表中时间等待后请求 TTS。两组播报与动作脚本的退出码均为 `0`。

| 动作与台词 | 脚本启动到请求播报 | 轨迹时长 | 动作脚本用时 | 现场观察 |
| --- | --- | --- | --- | --- |
| 点头＋「是。」 | 0.3 秒 | 2 秒 | 2.274 秒 | 起动和语音基本同步 |
| 摇头＋「不是。」 | 0.5 秒 | 3 秒 | 3.292 秒 | 起动和语音基本同步 |

摇头沿用三段各 1 秒的原轨迹。等待 0.3 秒时先听到语音，增至 0.5 秒后目视基本同步。表中的等待时间由测试命令临时设置，实际出声到头动的时差尚无逐帧测量值。这两项记为实机单项通过，正式对局中的自动触发和时序另行验证。

## 其他动作的已知部署记录

2026-11-26 的机上目录 `/home/lemon/team_project_d/d_lab_1126_uX5Y52` 已包含全身思考 `game_gesture.py think`、胜局偷笑 `win` 和原版鞠躬 `lose`。当时的现场脚本记录三项退出码均为 `0`。之后示教鞠躬 `bow_taught` 已部署并通过机上预览，尚待观察实际动作。对应版本与现场反馈见[头部及表情动作实机记录](2026-11-26_D_head_lab.md)。

`feat/d-motion-prep` 新增的开场招呼 `greet`、胜局张臂 `win_open`、头部版思考与庆祝以及看牌动作，当前有本地代码，暂无机上部署确认。下一次实机测试先预览机上的 `game_gesture.py think`，确认动作版本后单独观察起动、停留和回正，再决定与台词的配合时机。

## 2026-12-03 离线验证

- Windows Anaconda Python 3.12.7 下，D 共 28 项单测通过。覆盖旧轮或取消任务、重复投递、控制器反馈、动作超时、看牌标定和手臂帧转换。策略全树 582 条合法终止路径仍均在七问内结束。A 文本解析与 D 策略的离线脚本通过双角色问答和连续十局同牌测试。
- 使用 C 主线的真实 HTTP 处理器与任务账本做进程内联调。登记结果预置，A 播报由事件模拟。C 默认配置下未产生动作命令。仅在该测试实例打开派发后，确认「是」派 `nod`、「不是」派 `shake`，两项 D 回执均被 C 接纳。重复语音开始事件和重播未再派发动作。
- 短节拍、头部版思考、抬头和看牌轨迹已离线预览。两项手臂候选完成目录预览和合成轨迹测试，厂商原始帧待机上读取校验。看牌与 B 相机画面的配合、候选动作效果及正式语音时序待验证。

从工作树根目录运行单测和全路径验证。

```bash
PYTHONPATH=robot_strategy/src python3 -m unittest discover -s robot_strategy/tests -q
python3 robot_strategy/scripts/verify_strategy.py --all-openings
PYTHONPATH=robot_speech/src python3 robot_strategy/scripts/verify_speech_strategy.py
```
