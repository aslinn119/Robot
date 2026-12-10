# D 模块开发记录（主入口）

> 本文件是 D 模块（策略 + 动作）开发记录的**统一入口**，按时间线概述"做了什么、验证到哪一层、遇到什么问题、怎么解决的"。
> 详细实验数据、原始日志、现场操作单在 `docs/records/` 下按日期分文件存放，见文末[成果索引](#成果索引)。
> 验证层级口径：**离线过**（单测/穷举/预览）< **替身过**（设备替身）< **机上预览**（不驱动关节）< **实机过**（真机目视/控制器完成）< **联调过**（多模块整局）。
> 本文件随开发持续更新；两个个人分支（稳定 `feat/d-platform-strategy` / 开发 `feat/d-motion-prep`）共用同一历史基础，但**各自代码状态**在[当前状态](#当前开发状态)里分别标注。

---

## 1. 开发时间线

| 日期 | 阶段 | 主要工作 | 验证层级 |
| --- | --- | --- | --- |
| 09-24→11-18 | 课程实验 + 选题设计 | 拿到机载参数（IP/ROS/Python/BodyHub）；定题"多轮猜牌"，穷举证明**七问**才能保证、至多一次谎言 | 实验记录 + 穷举 |
| 11-19 | D 阶段一 | 首版策略（S0/S1）、头部轨迹、动作脚本、穷举验证器；首次实机：慢回正过、摇头偏小、**点头控制器完成但人没看到** | 离线 + 实机（部分失败） |
| 11-19→11-25 | 仓库搭建 | 六包骨架、接口文档、动作库盘点、点头 10°/摇头 12° 参数、`game_gesture.py`、首次推送 `c253424` | 离线（13 项） |
| 11-26 | 实验室日 | 八项动作逐项观察；**鞠躬返工 5 轮**（纯参数调不出躯干前倾 → 改手摆示教）；**偷笑观感奇怪**；跨局记忆 + `decision_seed`；A 文本联调接入 | 实机（鞠躬不满意） |
| 12-03 | 语音×动作 | 点头/摇头/思考抬头/加快偷笑/示教鞠躬逐项实测 + 与 TTS 的等待量标定（0.30/0.50/1.90/0.90 s） | 实机（单项通过） |
| 12-04→12-05 | 复核交付 | 推送交接分支 `b10c812`；联网客户端（`d_team_agent`/`team_agent`/`team_motion`）；**C 自动派发 think/center/win_fast 整局 `controller_completed`** | 替身 + 实机自动（无目视） |
| 12-09 | 动作返工 + 分支整理 | `win_open` 只能"摆开"不能"举高" → 新增 `win_cheer` 实机标定；思考动作改为"右手抬脸旁 + 头 glance" → `think_hand`；整理稳定/开发两分支并推送 | 实机标定 + 离线 |

> 更细的日内时间线与推断标注见交接包 `DEVELOPMENT_HISTORY.md`（本仓库外，见 [成果索引](#成果索引) 的"交接包"一节）。

## 2. 功能实现

| 功能 | 代码 | 实现方案 | 状态 |
| --- | --- | --- | --- |
| 猜牌策略（七问保证） | `src/robot_strategy/strategy.py` | 全分支搜索 + 四层剪枝，独立真值表验证 | 已实机（12-05 自动局） |
| 藏牌策略 | `src/robot_strategy/hide_plan.py` | 每次 `decision_seed` 重放 | 离线（替身） |
| 团队协议适配 | `src/robot_strategy/team_strategy.py` | `strategy.decide` 两种用途分支 | 已联调（C 内嵌 `vendor_d/`） |
| 联网客户端 | `scripts/d_team_agent.py` + `team_agent.py` | 双通道（strategy/motion）+ 心跳 | 实机跑过、未入 main |
| 动作执行器 | `src/robot_strategy/team_motion.py` | 协议动作 → 脚本子进程 | 替身 + 自动派发 |
| 头部动作 | `head_motion.py` + `head_action.py` | smoothstep 50Hz 发布 `HeadPosition` | 实机（点头/摇头/抬头/回正） |
| 全身动作 | `scripts/game_gesture.py` | 复用厂商 `client_action.action()`（三次贝塞尔） | 偷笑/鞠躬实机；win_cheer 标定 |
| 思考+右手 | `scripts/think_hand.py` | 只动右臂 13/14/15 走贝塞尔 + 内联头 glance | 离线，**待实机** |
| 视觉注视 | `src/robot_strategy/gaze_controller.py` | 像素误差比例控制+内参角度估计+死区+EMA 平滑+状态机+九点搜索 | 离线核心+16 单测，**待实机** |

## 3. 实验与验证

- **离线测试**：D 单测从 8 项演进到 35/44 项（稳定分支 17 项 / 开发分支 44 项）；七问穷举 `nodes=1144 / leaves=582 / max=7` 全绿。
- **实机单项**：点头 10°（2.27 s）、摇头左右 12°（3.29 s）、思考抬头（4.02 s）、加快偷笑（4.573 s）、示教鞠躬（4.11 s）。
- **语音动作联合**：等待量 0.30/0.50/1.90/0.90 s（见 `2026-12-03_D_voice_motion.md`）。
- **多模块联调**：12-05 C 自动派发 `think/center/win_fast` 一局 `guesser_win`，控制器均 `controller_completed`（**无目视确认**）。
- **待实机**：`win_cheer` 观感微调、`think_hand`（思考+右手）、`look_at_cards` 标定、自动派发下的 `nod/shake/bow`、视觉注视（`gaze_controller`，含人脸/卡牌/搜索）。

## 4. 问题排查与解决

| 问题 | 排查 | 解决 | 验证 |
| --- | --- | --- | --- |
| 点头控制器完成但人没看到 | 5° 太小 + 无中间角反馈 | 改 10°，加 `waypoint_cache_reached` | 12-03 复测通过 |
| 思考抬头 0.045 s 提前返回 | 播放函数在订阅建立前就下发 | 等 `HeadPosition` 订阅建立后再发 | 12-03 复测 4.02 s |
| 鞠躬只有低头 / 躯干不前倾 | 纯调关节参数（5 轮）都达不到 | 改**手摆示教**（采 `teach-kBTQmo` 编码器差） | 12-03 实机播放 |
| 偷笑观感奇怪 | 原速 5000 ms | 加快到 4560 ms（实测 4.573 s） | 12-03 实机 |
| `win_open` 只能摆开不能举高 | 数据源是厂商"伸展手臂"且差分被缩到 ≤30° | 新增 `win_cheer` 按肩侧上举给对称目标 | 12-09 实机标定（145/131） |
| 举臂/思考+右手"一顿一顿" | 用了 DirectMethod `SetServoTarPosition` 逐点直写舵机，绕开轨迹引擎 | 改走 `client_action.action()`（三次贝塞尔，10ms 一帧），只动目标关节、其余保持当前值 | 12-09 复盘定位；待实机确认顺滑 |
| 手臂读角度踩坑 | `GetServoPositionValAll` 无视 idArray 且返回原始编码器值 | 读用 `GetServoPositionAll`（度）；写用 `SetServoTarPosition`（度） | 12-09 |
| 双臂欢呼方向不一致/145° 临界/高度存疑 | 查 `BodyHubNode.cpp`：左右肩 AngleAlpha(12.8)/WalkJointDirection(1)/硬限位[60,4035] 均对称，"角度定义"镜像（standPos 右肘−75/左肘+75）；−143.8 卡住疑 servoOffset 零点偏移 | 复用举手.py 右臂关键帧（肩−150/肘−70）对称生成左臂，改对称 ±150 待实机复核 | 12-10 源码分析，待实机 |

## 5. 方案演进

- **鞠躬**：`bow_trial/deeper/lean/brisk` 纯调参数 → `bow_taught` 手摆示教（髋 +18.9°/−17.5°、头 15°）。结论：**躯干动作要靠示教，不能靠调参数**。
- **胜局动作**：原版 `snicker`（5000 ms）→ 加快版 `win_fast`（4560 ms）→ 尝试 `win_open` 张臂 → 12-09 发现张臂≠举高 → 新增 `win_cheer` 举臂（右 −145/−78、左 +131/+72）。
- **思考动作**：全身 `head_toward_face`（4 s）→ 头版 `glance`（yaw±8/pitch+5）→ 12-09 改为**右手抬脸旁 + 头 glance**（`think_hand`），只动右臂、保留"思考"而不是偷笑式全身抖。
- **轨迹连贯性**：早期用 DirectMethod 分步直写（5~12 个点）导致卡顿 → 统一走厂商三次贝塞尔轨迹引擎，只改关键帧。
- **欢呼动作**：旧 win_cheer 用"视觉齐平"右−145/左+131 → 12-10 源码证明左右肩限位对称，改为复用举手.py 的对称 ±150（肩±150、肘∓70、屈肘 V 形），待实机复核对称性。
- **思考动作 think**：glance 原 ±8/+5/停 0.45s → 12-10 实机选定 B 版 ±12/+8/停 0.6s（更明显、与点头 10° 区分）；`think_hand` 的右手抬手因与偷笑右手到脸旁区分不开，弃用。
- **视觉注视接入 C 约定**：12-10 按 C 的 VISUAL_ATTENTION 文档实现能力声明（motion.look_at_person/search_card）+ settled 回执 + gaze_runner/gaze_action 执行器；离线单测通过，实机未验；search_card 卡牌实时位置源待与 B 协调。

## 6. 模块交付情况

| 交付物 | 队友怎么用 | 是否已接入联调 |
| --- | --- | --- |
| D 纯策略（`strategy.py`/`hide_plan.py`/`team_strategy.py`） | C 通过 `vendor_d/` 内嵌调用（`strategy.decide`） | ✅ 已接入（12-05） |
| D 联网客户端 | 自己/机器人上 `d_team_agent.py --server <C地址> --mode robot` | ✅ 12-05 自动动作跑过一局 |
| 动作脚本 | `head_action.py` / `game_gesture.py` / `think_hand.py` | 部分（think/center/win_fast 自动派发过；win_cheer/think_hand 待接入） |
| 交接文档 | `feat/d-integration-handoff` 分支的 `D模块交付说明.md` | ✅ 已推送（未合并 main） |

## 7. 当前开发状态

| 项 | 稳定分支 `feat/d-platform-strategy` | 开发分支 `feat/d-motion-prep` |
| --- | --- | --- |
| HEAD | `198a7e5`（已 merge main + push） | `19b1502`（已 commit + merge 稳定分支 + push） |
| 已实机验证 | 点头/摇头/抬头回正/加快偷笑/示教鞠躬 + 12-05 自动派发 | 同左（继承自稳定分支） |
| 待实机/待联调 | —（可靠基准） | `win_cheer` 观感、`think_hand`、自动动作 `nod/shake/bow`、`look_at_cards`、视觉注视 `gaze_controller` |

**已搁置**：机器人接牌（玩法改为"牌举到眼前"）；头部版 `celebrate`（只有点头没手臂，观感不足）；`win_open` 张臂（被 `win_cheer` 取代作主方案，保留作对照）。

## 8. 成果索引

### 详细实验记录（本仓库 `docs/records/`）

- `2026-11-19_D_stage1.md` — D 阶段一首版与首次实机
- `2026-11-22_D_offline_merge.md` — 11-22 离线合并
- `2026-11-26_D_head_lab.md` / `2026-11-26_D_replay_integration.md` — 头部实验室 + 多局回放
- `2026-12-03_D_motion_integration.md` — 12-03 动作预备（feat/d-motion-prep 基线）
- `2026-12-03_D_voice_motion.md`（+ `_sources/`）— 语音×动作实测 + TTS 排查
- `2026-12-04_D_lab_review.md` — 12-04 联调复盘（稳定分支）
- `2026-12-04_D_progress_and_motion.md` / `2026-12-05_D_motion_handoff.md` — 进度与动作交接
- `2026-12-05_D_lab_runbook.md` — 12-05 现场操作单
- `2026-12-09_D_cheer_calibration.md` — 欢呼 `win_cheer` 实机标定（当天全部结论）
- `2026-12-09_D_cheer_gesture.md` — 欢呼动作返工（离线）
- `2026-12-09_D_think_hand.md` — 思考+右手 `think_hand`（离线交付）

### 关键代码

- 策略：`robot_strategy/src/robot_strategy/{strategy,hide_plan,team_strategy}.py`
- 动作：`robot_strategy/scripts/{head_action,game_gesture,think_hand}.py`、`robot_strategy/src/robot_strategy/{head_motion,team_motion}.py`
- 联网客户端：`robot_strategy/scripts/d_team_agent.py`、`robot_strategy/src/robot_strategy/team_agent.py`
- 验证：`robot_strategy/scripts/verify_strategy.py`、`robot_strategy/tools/verify_team_flow.py`

### 仓库外补充（交接包，未入库）

- `机器人交互_AI交接包/DEVELOPMENT_HISTORY.md` — 最细时间线（含会话引用）
- `机器人交互_AI交接包/TEST_RECORDS.md` — 测试记录速查
- `机器人交互_AI交接包/CURRENT_STATUS.md` — 功能状态矩阵
- `机器人交互_AI交接包/KNOWN_ISSUES.md` — 已知问题
- `机器人交互_AI交接包/history/codex/readable/` — 42 个会话原文
