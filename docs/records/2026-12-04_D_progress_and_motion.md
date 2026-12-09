# Roban D 功能核查与动作联调准备

核查和开发在 2026-12-04 至 12-05 进行。对照课程计划书第 2、3、5–8 页、组内阶段任务书、项目 Skill、已有实机记录、GitHub 历史和三份最新接口说明。玩法和改口以 C 最新实现的 `CARD_GAME_RULES.md`、`ANSWER_FLOW.md`、`MODULE_RESET_AND_ROBOT_MODE.md` 为准。根 `TEAM_INTERFACE.md` 的部分时序早于现行流程。

## 队友进度和已发生的联调

| 模块 | 源码和实验记录对照 |
| --- | --- |
| A 语音 | 主线有 HTTP 语音代理与 `/aiui/play_end`。恢复分支 `bebae8f` 基于当前 C，增加录音恢复、改口解析和离线验收。上机用过播报完成信号，正式改口与双向整局的真实收音待验。音色、语速和播放器归 A |
| B 卡牌 | 主线是 ArUco 第一阶段。`feature/robot-cards` 最新 `55cd842` 比旧备课记录里的 `44db523` 多了共享配置、相机参数适配、有界 HTTP 重试和待发结果重传。B 负责人确认与 C 的心跳；C 记录另有模拟牌的任务闭环。真实新帧、牌区观察、私密确认待验 |
| C 裁判 | `feat/c-referee-http-v1` 的 `55ab5bf` 已进入主线。当前 `main` 为 `b75f292`，含模块复位、控制台、无自动动作的实机准入、直接提交清楚的回答、更新最近一条回答后通知 D 重算。`ManagedCoordinator` 固定关闭动作派发 |
| D 网络 | 12 月 3 日曾经连接实际 Roban 上的 C，C 重启后 Windows D 重连至 `ready`。C 验收清单还记录 B/C/D 走真实 HTTP、A 文本替身、B 模拟牌 7 的一局。四问后锁定 7，模拟揭牌验证通过。现有记录仍缺真实 A 收音、真牌和自动动作同时参与的一局 |

[C 主线](https://github.com/aslinn119/Robot/commit/b75f292d9ee8544cfb35c9e383e7a7a97cb319ef) · [A 恢复版](https://github.com/aslinn119/Robot/commit/bebae8f78751e13b8c8c8d3467a8b9fa0d9e6e14) · [B 当前版本](https://github.com/aslinn119/Robot/commit/55cd8423e4519286964b3cce9ab57f4175e44db7) · [C 现场验收清单](https://github.com/aslinn119/Robot/blob/b75f292d9ee8544cfb35c9e383e7a7a97cb319ef/robot_referee/network_service/docs/C_ACCEPTANCE_CHECKLIST.md)

## D 功能状态

「已实机」标记实际设备上的动作或反馈。队友使用情况以可查接口、任务回执和联调记录为准。

| 功能 | 需求 | D 代码与离线证据 | 机器人实机 | C 正式接入、队友调用及联调证据 |
| --- | --- | --- | --- | --- |
| 猜牌、私密藏牌答复、一次假话与多局开场 | 课程计划、v1.0、后来玩法调整 | `team_strategy.py`、`hide_plan.py` 已实现；10 种合法开局共 582 条路径，最长七问；确定性重试和修正历史通过替身回归 | 策略硬件无关；真语音、实牌双向整局待验 | C 主线已调用。已有一次实际网络 mock 整局、双向软件闭环、修正后继续推理 |
| 标准点头与摇头 | 课程计划必需，遵循已提交的实际说法 | `head_action.py`、D 动作队列已复用；真实 C HTTP 处理器验证触发、句子对应、重读去重、启动前已知失败后继续交互 | 与对应 TTS 独立试过，10°/左右 12°。现场认可原节拍；先起动作脚本再请求语音的记录分别为 0.30/0.50 秒 | v1.0 公开入口，旧主线 managed 关闭。联调候选已写好开关；真实整机触发与声画偏差待验 |
| 短节拍备选 | 单项试验反馈 | `--answer-style lively` 有预览和单测 | 现场通过的是标准节拍；短节拍候选未有实机对照结果 | D 参数可选，C 接口沿用现有映射。当前默认使用标准节拍 |
| 看牌、B 新帧与回正 | v1.0 可选，后续规则明确允许时点 | D 按局面守门并要求标定。候选离线验证 D 到位、B 采集、D 回正、然后确认；机器人猜牌只有锁定后才触发 | 回正独立通过；B 取到实时 640×480 画面。D 看牌角、观察姿态及实牌新帧未验收 | 原主线 B 可直接采集。候选沿用 B 的命令、证据和结束回执，具备 C 端可选接入。待 C/B/D 现场测 |
| 思考抬头和回正 | 计划中的等待反馈和后来动作演示 | 全身 `think` 与头部候选均有代码，已有受管单项复现入口。C 策略计算的常规轮次可直接提问 | 厂商动作抬头至约 −20°，回正后接点头已独立实测；头部候选未实测 | 可独立调用。何时触发、用什么台词归 C 协调，正式流程暂无触发点 |
| 胜局偷笑、败局示教鞠躬 | 后续动作演示，`celebrate` 为 v1.0 可选 | 复用 `win_fast`、`lose`，增加无抢占的受管执行、订阅和完成反馈；候选验证角色胜败选择、与结果播报关联以及新局等待 | 加快偷笑约 4.57 秒和示教鞠躬约 4.11 秒的独立动作及接新局均获现场确认；新受管执行路径仍待实机 | C 原主线只播局末。候选用 `celebrate` 和 `bow`，`bow` 为首次提供的可选动作值。A 仍使用现有协议 |
| 开场招呼和张臂 | 后续动作探索 | `greet`、`win_open` 已合成帧测试及预览入口 | 厂商文件与手臂终点未在本动作版本实测 | 可单项比较；当前没有正式派发和队友使用记录 |
| 接牌、夹持 | 摆位探索，现场明确仅留个人草稿 | D 盘旧工作树尚有 `capture_card_arm.py`、`card_grip_lab.sh`，另有左臂摆位样本 | 左臂摆位及恢复锁定有记录；完整接牌动作、右臂示教未完成 | 独立探索，现行玩法使用展示牌，不依赖手部接取 |
| 暂停恢复与过期动作 | 接口及任务书必需 | D 按局号、代次、命令状态检查。已知失败及时回执，开始后终态不明则停领动作并上报 `unknown`；离线覆盖 | 新网络动作的暂停/超时还没有实机记录 | 候选复用 C 的任务账本和模块复位；旧任务不能推进新局 |

现场证据见[动作与语音记录](2026-12-03_D_voice_motion.md)、[复盘](2026-12-04_D_lab_review.md)和[头部与表情记录](2026-11-26_D_head_lab.md)。过去的 0.30、0.50、0.90、1.90 秒均以启动脚本后发起 TTS 请求计。正式节拍从 A `task.started` 关联，D 日志的 `executor_start_ms` 是执行器即将发送动作的时刻；实际声音和机械起动用现场观察或录像量测。

## 本次实现与复现

- D 使用同一条动作队列执行标准答语、看牌回正、加快偷笑与示教鞠躬。全身动作要求已有的 BodyHub 控制 ID 2，检查话题订阅和空队列。沿用原厂插值，校验 SDK 未提前返回、控制器稳定空闲且 22 维终点指令缓存到达。独立实测过的厂商动作与新增网络执行入口分别验收。
- C 补丁供组员在自己副本启用。三个开关分别覆盖正式答语、局末和看牌。保留无自动动作的默认实机准入，并继续由 C 决定任务、派发、计次和胜负。B 新帧依赖 B 本身的时间戳过滤，D 不读图像与牌值。
- D 改动保存在 `.work/Alice_D_motion` 的 `feat/d-motion-prep` 工作树，基线 `71f5caa`。已有稳定工作树为 `feat/d-platform-strategy` 的 `f2714e4`，GitHub 的 D 交接分支头为 `b10c812`。本次没有 Git 提交或推送。C 候选源码位于外部的 `.work/roban-c-motion-candidate`，可移交的代码为 [C 补丁](../../robot_strategy/tools/c-motion-candidate-b75f292.patch)。

```powershell
$env:PYTHONPATH=(Resolve-Path 'robot_strategy/src').Path
& 'D:/Anaconda/python.exe' -X utf8 -m unittest discover -s robot_strategy/tests -q
& 'D:/Anaconda/python.exe' -X utf8 robot_strategy/scripts/verify_strategy.py --all-openings
& 'D:/Anaconda/python.exe' -X utf8 robot_strategy/tools/verify_team_flow.py ../roban-c-motion-candidate
& 'D:/Anaconda/python.exe' -X utf8 robot_strategy/tools/verify_team_flow.py ../roban-c-motion-candidate --motion-candidate
```

Windows Anaconda Python 3.12.7 下通过 D 35 项、C 137 项、B 14 项单测，以及 D 的 582 条七问路径。以 A `bebae8f`、B `55cd842` 和 C 候选，在关闭、开启动作两种配置下分别跑通双玩法。动作配置覆盖重读、明确的动作启动失败、按允许阶段看牌、D 回正后确认、机器人胜败两种结果，以及局末动作排队时拒绝新局。用 Python 3.8 语法解析检查 D 和候选 C，用 `git apply --check` 验证补丁能应用到与 GitHub 内容一致的 `b75f292` 文件。

下一次现场要用真设备跑双向整局，测音画起动、看牌角和新帧、局末衔接，并记录失败回到无动作模式的处理。计划书要求的连续三局、双向异常和十局综合验收还需全组现场记录。
