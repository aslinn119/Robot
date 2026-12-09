# 2026-12-09 · 双手举高欢呼（win_cheer）离线准备

## 做了什么

分支：`feat/d-motion-prep`（本地工作树，未提交、未推送）。
文件：`robot_strategy/scripts/game_gesture.py`、`robot_strategy/tests/test_gesture_projection.py`。

**起点（用户 2026-12-09 口述）**：上次实测 `win_open`（举臂欢呼），期望双手举起来，实际只是"两手摆开"。

**原因分析（读代码 + 动作库盘点）**：

- `win_open` 的数据源是厂商 `伸展手臂.py`（`u4f38u5c55u624bu81c2_frames`），动作库记录写的是"肩臂**展开**后收回"，本来就是向两侧张开，不是举高。
- `arm_plan()` 还会把手臂差分**统一缩放到峰值 ≤ 30°**（`scale = min(1., 30./peak)`），即使原动作幅度更大，最后也只剩 30°。
- 厂商另有 `举手.py`（`hands_up_frames`，关键关节 ID13，关键角 -150→59.2→0），但它是**单手**举起，直接拿来也不会是"双手"。

**改法**：新增 `win_cheer`，按教材 6.1.2 的肩侧上举范围给对称目标，只动手臂 13～18，腿和头沿用当前游戏基姿态：

- 右肩（ID13）负值向上、左肩（ID16）正值向上，幅度默认 100°，上限 120°（教材范围左 `[0,128]`、右 `[-128,0]`）。
- 节拍：举起 700 ms → 停留（`--hold-ms`，默认 900 ms）→ 放下 700 ms，标称 2550 ms；`--pump 1` 可在举高后加一次 20% 回落再举回。
- 可选 `--elbow-deg`（0～40°）给肘部一点弯曲。
- 原有 `win_open`（伸展手臂）**保留不动**，可作为对照。

## 轴映射的不确定性（必须先核对）

教材只写"13/14/15 是右臂、16/17/18 是左臂"，**没有说明 13 和 14 哪个是肩侧举（绕 x）、哪个是肩前后摆（绕 y）**。本次采用 **13/16 = 肩侧举**，依据两条：

1. `举手.py` 的"关键关节"是 ID13，关键角 -150°，与教材"右臂侧上举为 `[-128,0]`、负值向上"方向一致；
2. 左臂按对称取 ID16。

这是**推断，不是实机核实**。因此脚本提供两个现场开关：

- `--shoulder-ids 14 17`：换另一组候选肩关节；
- `--flip-signs`：举臂方向与预期相反时反转正负。

**上机第一步必须先用 `--raise-deg 20` 做小角度核对**（见下），确认哪一组、哪个符号是把手臂抬起来，再放大到 100°。

## 离线验证（已完成）

| 项 | 结果 |
| --- | --- |
| 新增 3 项单测（举臂方向/幅度/回到基姿态、越界拒绝、换关节对与反号） | 通过 |
| 预览 `win_cheer --raise-deg 100` | 输出 `plan_only_not_executed`，`timeline_end_ms=2550`，`arm_offsets` 首段 ID13=-100、ID16=+100 |
| Python 3.8 语法 | 通过（`ast.parse(feature_version=(3,8))`） |

> 单测只证明"计划结构与符号正确"，**不证明机器人会动、更不证明动起来是举高**。

## 现场步骤（按顺序，一步一确认）

前置：机器人站稳/有支撑、周围无人、知道停止方式；BodyHub 控制 ID = 2、状态 `ready`/`pause`、两条队列为 0；同一关节没有其他程序在控制。

```bash
source /opt/ros/noetic/setup.bash
source "$HOME/robot_ros_application/catkin_ws/devel/setup.bash"
cd <部署目录>

# 1) 只预览，不动关节
python3 robot_strategy/scripts/game_gesture.py win_cheer --raise-deg 100

# 2) 小角度核对轴（20°，约 1.6 秒，幅度小、可随时停）
python3 robot_strategy/scripts/game_gesture.py win_cheer --raise-deg 20 --hold-ms 300 --run

# 3) 若 20° 是"向前/向侧面平举"而不是"向上抬"，换一组再试
python3 robot_strategy/scripts/game_gesture.py win_cheer --raise-deg 20 --hold-ms 300 --shoulder-ids 14 17 --run

# 4) 若方向是反的（手臂向下/向后），加 --flip-signs

# 5) 确认后再放大
python3 robot_strategy/scripts/game_gesture.py win_cheer --raise-deg 100 --hold-ms 800 --run
```

受管模式（复用现场已准备的控制会话、返回完成证据，仅 `Robot_latest_motion` 版支持）：

```bash
python3 robot_strategy/scripts/game_gesture.py win_cheer --managed --raise-deg 20 --run
```

超时保护：

```bash
timeout --signal=INT --kill-after=5 20 python3 robot_strategy/scripts/game_gesture.py win_cheer --raise-deg 100 --run
```

## 记录模板（现场填）

| 项 | 值 |
| --- | --- |
| 用的关节对 / 是否反号 | |
| 20° 时看到的是"抬高 / 平举 / 前摆 / 其他" | |
| 100° 时双手是否到头顶以上 | |
| 是否出现限位、异响、保护 | |
| 标称 2550 ms vs 实际用时 | |
| 目视结论 | |

## 待验证与已知限制

- **未实机**：本次只做离线与预览，`physical_verified` 仍为 False。
- 轴映射是推断；若 13/16 不是侧举轴，20° 那步会立刻看出来，不要跳过。
- 幅度上限 120° 依据教材；厂商 `举手.py` 用过 -150°，说明机械可能允许更大，但**不在本脚本放宽**。
- 这是**独立动作测试**，尚未接入 C 的 `motion.execute`；要进正式流程需另加动作值并同步 C（需先与 C 确认）。
