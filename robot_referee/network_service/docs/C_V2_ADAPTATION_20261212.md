# C 侧 V2 适配与交接（2026-12-12）

候选基点：D 的 feat/v2-integration@0b61896。C 修正分支：fix/c-v2-rules-console-20261212。

本分支不合入 main，不覆盖 Z 盘的 V1 稳定部署，也不修改 D 的复盘或策略代码。

## C 已补齐

1. 工作台显示实际提问上限、说谎额度和合法问法，支持 0～32 问；旧 V1 无 rules 字段时仍按 7 问 1 谎显示。字段异常则标为待核对，不静默回落到原版。
2. 普通工作台创建按钮明确为原版；自定义规则、跨局记忆和难度建议仍由对应 V2 操作端发起，避免看似启用了 V2 实际仍在玩 V1。
3. 无动作模式下，允许 D 的纯策略 mock 同时声明 configured_rules/v2_session 能力；含动作能力的 mock 仍不能通过实机动作自检。
4. 统一启动入口透传 --enable-configurable-rules、--enable-v2-session；增强会话必须同时开启可配置规则。候选要求不同于 8780 的端口和显式独立 --journal-dir，拒绝复用稳定版私密日志目录。
5. 恢复对局时不再播报固定“七次问题问完”；基础自定义开局脚本补 X-Roban-Instance。

## 留给 D 的修正

- 未揭牌的退出/中断局不能说“全程实话”；没有 final_submission 不能说“第几问后提交”。
- 第一次谎言在最后一题时，不能模板化声称“后面的回答暴露矛盾”；需要用真实候选演化证明，或删去该句。

建议先试基础自定义规则，异常局复盘修正后再试完整会话。软件测试通过不能替代真实 A/B、语音续局或动作组合验收。

## 机器人上的候选准备（尚未自动部署）

先保留原稳定服务目录。以下是新目录操作，不是覆盖原项目：

```bash
git clone --branch fix/c-v2-rules-console-20261212 https://github.com/aslinn119/Robot.git ~/roban_v2_candidate_20261212
cd ~/roban_v2_candidate_20261212/robot_referee/network_service

# 使用原有令牌文件与基础 .venv，仅检查，不开启服务
bash start_referee.sh --profile robot --port 18781 \
  --journal-dir "$HOME/roban_v2_runtime_20261212/c" \
  --enable-configurable-rules --check
```

准备切换时先结束 V1 对局、停止旧 A/B/D 客户端并核对任务已结束。候选与 V1 不同时控制同一套设备。

正式启动基础 V2：沿用上面的命令去掉 --check。工作台为 `http://机器人IP:18781/console/`。D 从同一候选检出运行 `d_team_agent.py --server http://127.0.0.1:18781 --strategy-only --configured-rules`，A/B 改为连接 18781 并使用新实例。选择 `--profile robot` 表示首轮不自动执行动作。

完整 V2 在同一 C 命令上增加 --enable-v2-session，D 使用 --v2-session，操作端使用 run_v2_session.py；不能只按工作台“创建原版对局”就认定记忆或动态难度已经启用。
