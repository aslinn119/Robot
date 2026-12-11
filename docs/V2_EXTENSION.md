# V2 可配置规则与自适应策略 · 候选分支说明

> 分支：`feat/v2-integration`（基线 `main @ 4b4693d`）
> 性质：V2 可选拓展候选，不改动原 V1「七问一谎」默认流程；由 D（吴零）提前准备，供队友审查。

## 一、这是做什么的

原团队版本固定「七问一谎」。本分支增加可配置规则与自适应策略，让游戏在正常运行之外具有持续挑战性与个性化体验：

- 自定义提问次数、谎言额度（C 候选适配）。
- S0/S1/S2/S_first 欺骗策略 + 画像驱动的策略选择（D）。
- 推理复盘、跨局记忆、动态难度等（编排组件，见 §四，未进本分支）。

## 二、基线

- 基线：`main @ 4b4693d`（2026-12-11 团队最新主线，含 C 最新稳定性修复）。
- 本分支在其上叠加两项：① C 候选适配（可配置规则补丁）；② D 增强策略文件。未动 A/B 代码，未覆盖队友成果。

## 三、改动范围

### 1. C 候选适配（`robot_referee/`）

以 `C_4b4693d_configured_rules.patch` 形式整理（基于 `4b4693d`，可 `git apply` 复现）：

- `network_v1/{coordinator,managed,player,reports,durable,d_strategy_adapter}.py`：可配置提问次数/谎言额度、规则校验与冻结、正式超额说谎核验、报告适配。
- `vendor_d/{configured_rules,configured_strategy,configured_analysis}.py`：通用参数化容错推理（与 D 侧同源，SHA256 校验一致）。
- `tools/{run_referee_server,run_d_strategy_client,open_configured_game}.py`：`--enable-configurable-rules` 开关 + 配置开局脚本。

启用：`run_referee_server.py --enable-configurable-rules`；不启用时行为与 V1 一致（原七问一谎流程不变）。

### 2. D 增强策略（`robot_strategy/src/robot_strategy/`）

- `configured_rules.py`：参数化规则 + 候选推理（与 C `vendor_d` 同源）。
- `configured_strategy.py`：机器人藏牌回答策略（经 `ROBAN_STRATEGY_FILE` 注入策略名）。
- `lie_strategy.py`：S0/S1/S2/S_first 说谎策略；仅「机器人藏牌 + 一谎」使用，其余规则组合回退通用有界随机策略（S2 在 `max_questions<7` 短局保守回退 S1）。

策略注入：开局前写 `strategy.json`（`{"strategy": "<名>"}`），环境变量 `ROBAN_STRATEGY_FILE` 指向它；缺配置/不适用时行为与原有 `robot_lie_plan` 完全一致，可无感回退。

## 四、编排组件（未进本分支，见个人实验区）

复盘、跨局记忆、画像、动态难度等编排组件与统一试玩入口在个人实验区（不进团队仓库）：

- `期末拓展实验/18_R01_统一试玩入口/`：`director.py`（画像→策略/难度推荐）、`session.py`（匿名会话+记忆）、`behavior.py`（双角色行为理解）、`report_adapter.py`、`driver.py`、`play.py`。
- `期末拓展实验/14_复盘与S2补充验证/`、`15_跨局记忆/`、`16_S3_动态难度/`。

这些组件复用本分支的 `configured_rules` 与 `lie_strategy`，尚未正式接入 `d_team_agent.py` 客户端，属 R05 待接入项（接入方式见团队交付说明 MD）。

## 五、测试

- 本分支的 C/D 候选在实验区通过统一试玩冒烟（13 例，含双角色复盘、超额说谎核验、策略注入真实 D、NO_SPEECH 重试、难度冷却、S2 短局回退）。
- 冒烟入口：`期末拓展实验/18_R01_统一试玩入口/smoke_test.py`（`D:/Anaconda/python.exe -X utf8`）。

## 六、回退

- 删除本分支或 `git revert` 本提交即回到 `main @ 4b4693d`。
- C 不启用 `--enable-configurable-rules` 时行为与 V1 一致；D 不设 `ROBAN_STRATEGY_FILE` 时行为与原有策略一致。
