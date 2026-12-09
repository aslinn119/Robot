# 下次联调可用的 D 动作

我把已在 Roban 单独试过的加快偷笑和示教鞠躬接到了 D 客户端，也准备了 C `b75f292` 可审阅的动作补丁。两种玩法都用 A/B 的现有代码和设备替身跑过。自动动作与真实播报、真实相机的配合留到现场验证。

| 给谁 | 本次可接入的功能 | 怎样调用 |
| --- | --- | --- |
| C / A | 正式答语触发一次点头或摇头。重读原答时不重复动作。D 能区分启动前失败和动作终态不明 | C 在独立副本启用 `--enable-robot --enable-motion`。A 沿用原 `task.started` 和 `/aiui/play_end`。C、D 用 `sync_group_id` 对照，D 日志记录执行器启动时间 |
| C / B | 玩家猜牌时登记前看牌，机器人猜牌时最终猜测锁定后才看牌。从 D 到位回执后开始 B 采集，B 回执后 D 回正，再进入确认 | C 加 `--enable-card-motion`，D 加 `--card-target "$YAW" "$PITCH"`。B `55cd842` 沿用 `vision.capture`，现场和 D 一起标定牌区和验收新帧 |
| C / A | 普通胜败可接偷笑或鞠躬，退出、无效局不触发。播报和动作都结束才可开始下一局 | C 加 `--enable-result-motion`，D 加 `--result-style full-body`。胜、败分别对应 `celebrate`、`bow`。`bow` 随本次候选补丁提供，A 不需要增加协议字段 |

C 补丁在 [c-motion-candidate-b75f292.patch](../../robot_strategy/tools/c-motion-candidate-b75f292.patch)。C 如采用，可在本地独立副本从仓库根目录先运行 `git apply --check <补丁路径>`，通过后运行 `git apply <补丁路径>`。联调选项按需要逐项开启。

实机动作时，我在 Roban 上运行 D，复用现场已准备的 BodyHub 控制 ID 2。以下用同一 C 地址与 D 令牌，按选中的功能加参数。

```bash
python3 -u robot_strategy/scripts/d_team_agent.py --server "$ROBAN_BASE_URL" --mode robot --check-only
python3 -u robot_strategy/scripts/d_team_agent.py --server "$ROBAN_BASE_URL" --mode robot
```

现场只需重点核对三件事。A 的真实起声与点头、摇头是否相配。D 到位后 B 能否稳定取到本次新帧，随后头部正常回正。正常胜败动作配合播报结束后，下一局能否自然开始。测试全身动作前，在 Roban 上用 `game_gesture.py win_fast --managed`、`game_gesture.py lose --managed` 确认厂商源文件可读、`source_checked: true`。
