# D 模块联调交接 · 12 月 4 日

这页记录 D 当前可用的入口、已验证范围和现场需要对齐的地方。

## D 本次使用的入口

D 可在 Windows 笔记本运行纯策略客户端。向 C 获取本次的 HTTP 地址（含端口）和 D 角色令牌，在当前进程内设置 `ROBAN_TOKEN_D`，从本分支的仓库根目录运行：

```powershell
$refereeUrl = Read-Host '本次 C 的 HTTP 地址（含端口）'
$env:ROBAN_TOKEN_D = [System.Net.NetworkCredential]::new('', (Read-Host '本次 D 令牌' -AsSecureString)).Password
python -u robot_strategy/scripts/d_team_agent.py --server $refereeUrl --strategy-only --check-only
if ($LASTEXITCODE -ne 0) { throw 'D 预检未通过' }
python -u robot_strategy/scripts/d_team_agent.py --server $refereeUrl --strategy-only
```

预检成功会显示 C 的服务实例号、当前 D 心跳状态和 `authorized lanes=strategy`。预检只调用 GET。正式启动后终端显示 `D ready ... lanes=strategy`，C 的模块列表可看到 D。该客户端心跳声明 `runtime_mode=mock`、能力仅 `strategy.decide`。C 主线 `b75f292` 明确允许这种纯计算 D 参与无动作 robot 局，整局模式由 C 选择。

## 换 D 进程时怎么对齐

- **一次只启动一个 D 客户端。** 切换入口前先停旧的 `run_d_strategy_client.py`、`run_device_peer.py D` 或 `d_team_agent.py`。C 若仍绑定旧实例，等待至少六秒心跳失效，现场确认旧执行器空闲后，请 C 按主线的模块复位说明解除旧绑定，再启动新 D。[C 模块复位说明](https://github.com/aslinn119/Robot/blob/b75f292d9ee8544cfb35c9e383e7a7a97cb319ef/robot_referee/network_service/docs/MODULE_RESET_AND_ROBOT_MODE.md)
- **连通、授权和注册是三项检查。** 连不上时核对本次的 C 地址、8780 监听及现场网络。D 新入口直连 C。预检的 401 表示当前服务不接受该令牌，403 表示该角色无 D 队列权限，启动时的 409 `MODULE_CONFLICT` 表示旧实例仍占用 D 绑定。12 月 3 日联调曾遇到 403 和旧实例冲突，两者分别排查。
- **纯策略入口只领取 strategy 队列。** 玩家猜牌时，D 接收 C 已登记的本方牌值和提问，回传真假回答建议。机器人猜牌时，D 根据公开历史与剩余次数提问。收到 C 更正后的历史时会重新推理。A 与 B 仍通过 C 领取原协议任务。

## 已验证范围

| 项目 | 当前证据 |
| --- | --- |
| C/D 连通 | 12 月 3 日已有 C 与 D 走实际 HTTP 的局部联调记录，其中有一局使用 A 文本和 B 模拟牌完成机器人猜牌 |
| 本分支 D 策略接入 | 对照 C `b75f292`、A 恢复版 `bebae8f`、B 第二阶段 `44db523` 的源码，用设备替身跑通两种玩法。验证纯策略心跳能满足 C 的 D 准入要求和机器人猜牌改口后的重算。以上提交是离线测试基线 |
| Roban 独立动作 | 12 月 3 日实际观察点头、摇头与播报配合，另验证抬头接回正，以及加快偷笑和示教鞠躬接新局。点头与摇头的 0.30 / 0.50 秒是动作脚本启动后再发起独立 TTS 请求的等待，正式对局的起声差仍待测 |
| 正式动作调度 | C `b75f292` 的正式服务关闭 `motion.execute` 派发。D 双队列客户端已用开启派发的隔离测试实例验证 nod/shake 回执与重播去重。真实派发、看牌姿态配合 B 采帧和双向整机仍待联合验收 |

遇到动作派发相关问题，可以继续使用 Windows 纯策略入口验证游戏流程。要测试自动点头摇头时，D 可在机器人上用同一脚本的 `--mode robot`，由 C 确认测试实例是否派发 motion，并在切换前复位旧 D 绑定。
