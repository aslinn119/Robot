# D 实机联调预备

**提前准备版，尚未经过实机调试或整机联调。** 分支 `feat/d-motion-prep` 基于 D 的 `35ba517`。本次新增动作、队列适配和现场入口均待实机验证。

| D 职责 | 当前证据 | 现场要核对 |
| --- | --- | --- |
| 机器人猜牌 | 按公开历史更新候选，582 条合法终止路径均在七问内确定 | 真语音确认后才进入历史，插入一次假答仍能结束，重读不计次 |
| 机器人藏牌 | 开局选择固定假答轮次，重复策略请求返回同一个回答 | 实际播报与 C 账本一致，假答的节拍和同类真答一致 |
| 动作客户端 | 一个 D 实例分别领取 `strategy` 和 `motion`，按控制器反馈回执 | 启用 C 派发后核对动作方向、起止时机和异常时的控制器状态 |
| 看牌与回正 | 看牌按标定的绝对角移动并停留，回正复用 `center` | 与 B 找能稳定识牌的位置，按姿态就绪、取帧、回正的顺序验证 |

C 依据已提交答案把「是」映射为 `nod`，「不是」映射为 `shake`。A 开始执行答案播报任务后，C 派发动作。`look_at_cards`、`reset_pose`、`celebrate` 已按协议接入 D 队列，C 当前主线仍需要对应场景的调度。

## 现场启动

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

## 2026-12-03 验证

- Windows Anaconda Python 3.12.7 下，D 共 28 项单测通过。覆盖旧轮或取消任务、重复投递、控制器反馈、动作超时、看牌标定和手臂帧转换。策略全树 582 条合法终止路径仍均在七问内结束。A 文本解析与 D 策略的离线脚本通过双角色问答和连续十局同牌测试。
- 使用 C 主线的真实 HTTP 处理器与任务账本做进程内联调。登记结果预置，A 播报由事件模拟。C 默认配置下未产生动作命令。仅在该测试实例打开派发后，确认「是」派 `nod`、「不是」派 `shake`，两项 D 回执均被 C 接纳。重复语音开始事件和重播未再派发动作。
- 短节拍、思考、抬头和看牌轨迹已离线预览。两项手臂候选完成目录预览和合成轨迹测试，厂商原始帧等到机上读取校验。现场局域网、真实声音起点、肉眼动作效果与 B 相机画面待验证。

从工作树根目录运行单测和全路径验证。

```bash
PYTHONPATH=robot_strategy/src python3 -m unittest discover -s robot_strategy/tests -q
python3 robot_strategy/scripts/verify_strategy.py --all-openings
PYTHONPATH=robot_speech/src python3 robot_strategy/scripts/verify_speech_strategy.py
```
