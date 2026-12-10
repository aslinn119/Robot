> 2026-12-10: Task-specific fault guidance in the console. Refresh with Ctrl+F5; no C restart required. See [FAULT_GUIDANCE.md](docs/FAULT_GUIDANCE.md).

> 2026-12-10: End-of-game acceptance summary with pause and motion receipt counters, included in public exports. See [ACCEPTANCE_SUMMARY.md](docs/ACCEPTANCE_SUMMARY.md).

> 2026-12-10: Per-game motion degradation and operator re-enable. Voice and strategy continue after known ordinary motion failure; unknown executors still pause. See [MOTION_DEGRADATION.md](docs/MOTION_DEGRADATION.md).

> 2026-12-10: Unified C startup: `bash start_referee.sh --check` then `bash start_referee.sh`. See [UNIFIED_STARTUP.md](docs/UNIFIED_STARTUP.md).

> 2026-12-10: Resume repeats the interrupted question or pending final confirmation without counting again. See [PAUSE_RESUME_ACCEPTANCE.md](docs/PAUSE_RESUME_ACCEPTANCE.md).

> 2026-12-10: Ordinary questions and yes/no answers submit directly; final guess, reveal and exit still require confirmation. See [DIRECT_QUESTION_FLOW.md](docs/DIRECT_QUESTION_FLOW.md).

> 2026-12-10: B capture window 45s; private confirmation 60s. See [B_WAIT_WINDOWS.md](docs/B_WAIT_WINDOWS.md). Restart C for new task settings.

> 2026-12-10：C 台词改为轻松俏皮风格，保留精确是/不是、确认词和动作时序。见 [PLAYFUL_DIALOGUE.md](docs/PLAYFUL_DIALOGUE.md)。需协调重启 C 加载。

> 2026-12-10：C 已支持可选 look_at_person/search_card、搜牌阶段约束及 B 可选坐标。新功能默认关闭，需 D 实现能力与 settled 回执后协同启用。见 [VISUAL_ATTENTION_C.md](docs/VISUAL_ATTENTION_C.md)。

> 2026-12-10：修正暂停后自动开 A 收音的设计，暂停期间由工作台恢复/结束，并直接显示最初暂停原因。见 [PAUSE_QUIET.md](docs/PAUSE_QUIET.md)。需协调重启 C 生效。

> 2026-12-05：以动作版 C 为基线，新增下一步负责方、开局自检和可撤销的恢复收尾请求。详见 [OPERATOR_FLOW.md](docs/OPERATOR_FLOW.md)。后端需协调重启生效。

> 2026-12-05：新增真实对局验收记录只读导出，区分实机配置、模拟、正常胜负及退出中断。见 [REAL_ACCEPTANCE.md](docs/REAL_ACCEPTANCE.md)。不需重启服务。

> 2026-12-05：修正揭牌 5 秒窗口过短和暂停时泛化重说提示，识牌 20 秒另加 5 秒回传余量，详见 [REVEAL_RECOVERY.md](docs/REVEAL_RECOVERY.md)。需协调重启生效。

> 2026-12-05：新增 A/B/D 自己可读的故障提示通道与终端监听脚本，见 [MODULE_NOTICES.md](docs/MODULE_NOTICES.md)。后端需协调重启启用。

> 2026-12-05：新增独立 HTTP 模拟验收与 Markdown/JSON 报告；不连接正式 8780，不占用 A/B/D。见 [MOCK_ACCEPTANCE.md](docs/MOCK_ACCEPTANCE.md)。

> 2026-12-05：C 重启后强制 A/B/D 使用新实例号重连，旧实例心跳被拒绝；与仅结束一局保持在线分开处理。需协调重启启用。

> 2026-12-05：结束本局自动清理旧任务，局间离线空闲实例可自动接替；本局联调记录默认折叠。后端规则需协调重启生效。

> 2026-12-05：新增暂停原因、任务时间线和 C 专用诊断 JSON 导出，参见 [DIAGNOSTICS.md](docs/DIAGNOSTICS.md)。需协调重启后端启用记录，不中断活动对局。

> 2026-12-05：工作台已增加暂停诊断与恢复失败详情，区分模块就绪和任务终态；浏览器强制刷新生效，无需重启裁判。

> 2026-12-03：机器人猜牌时，明确回答直接提交；显式更正上一答的字段与边界见 [ANSWER_FLOW.md](ANSWER_FLOW.md)。语音改口需 A 解析器配合。

> 2026-12-03：已修复静默后自动暂停和暂停窗口终态被拒绝的问题。默认收音 30 秒、回传余量 5 秒，NO_SPEECH 最多提示重试两次。见 [LISTEN_RECOVERY.md](docs/LISTEN_RECOVERY.md)。

> 2026-12-03：控制台支持公开验收记录导出（Markdown/CSV/JSON）及最近对局汇总。见 [PUBLIC_REPORT_EXPORT.md](docs/PUBLIC_REPORT_EXPORT.md) 和 [C_ACCEPTANCE_CHECKLIST.md](docs/C_ACCEPTANCE_CHECKLIST.md)。

> 2026-12-03：新增裁判控制台，更新并重启服务后访问 `/console/`。用现有 C 令牌解锁；使用说明见 [REFEREE_CONSOLE.md](docs/REFEREE_CONSOLE.md)。

> 2026-11-27：已补模块复位和 robot 模式准入，见 [MODULE_RESET_AND_ROBOT_MODE.md](docs/MODULE_RESET_AND_ROBOT_MODE.md)。首轮动作禁用。

> 当前卡牌规则与 D 新版统一策略已更新，联调前必读 [CARD_GAME_RULES.md](docs/CARD_GAME_RULES.md)。机器人猜牌先盲猜、最后揭牌；玩家猜牌先让机器人识牌记住。旧进程需要结束旧局后重启才生效。

# Roban 裁判网络服务

负责人：C 刘杰。接口版本：1.0。两种玩法已完成软件模拟集成；真机模式尚未开放。

## 统一位置

Windows 挂载路径：`Z:\team_project_ws\src\Robot_checkout\robot_referee\network_service`

机器人路径：`/home/lemon/team_project_ws/src/Robot_checkout/robot_referee/network_service`

| 位置 | 用途 |
|---|---|
| `src/network_v1/` | C 裁判、任务队列、日志、视觉证据及 D 接口适配 |
| `src/vendor_d/strategy.py` | D 交付的纯策略原样快照；来源及哈希见 docs |
| `tools/run_referee_server.py` | 启动 C 裁判服务 |
| `tools/run_d_strategy_client.py` | 拉取 D 策略任务并调用 D 算法；不执行动作 |
| `tools/run_tests.py` | 自动测试入口 |
| `docs/HTTP_INTERFACE_V1.md` | 全组正式 HTTP 接口规范 |
| `docs/D_STRATEGY_INTEGRATION.md` | D 策略字段映射与验证说明 |
| `runtime/` | 私密日志，Git 忽略；禁止作为交付物转发 |

## 机器人上准备环境

在 SSH 的 Linux 终端运行：

```bash
cd /home/lemon/team_project_ws/src/Robot_checkout/robot_referee/network_service
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python tools/run_tests.py
```

首次运行才需建虚拟环境、安装依赖。如果系统提示缺少 python3-venv，先由机器人维护者安装该系统组件；不使用系统 pip 覆盖厂商依赖。

## C 启动服务

同一运行目录只启动一个裁判进程。C 为 A/B/C/D 生成四个不同的令牌，各成员只配置自己的令牌。令牌不要写入仓库或群内公开文档。

```bash
export ROBAN_TOKEN_A="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
export ROBAN_TOKEN_B="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
export ROBAN_TOKEN_C="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
export ROBAN_TOKEN_D="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
.venv/bin/python tools/run_referee_server.py
```

默认仅本机 `http://127.0.0.1:8780`。同一机器人上的模块可以直接使用该地址。需要从其他电脑连接时，由 C 使用 `--host 0.0.0.0` 启动，队友改用 `http://10.129.108.111:8780`，并确保访问的是这台机器人。当前只用于受控实验室网络。

## D 启动策略客户端

在另一个 SSH 终端进入本目录，设置与 C 完全相同的 D 令牌，然后：

```bash
export ROBAN_TOKEN_D='由C单独提供的D令牌'
.venv/bin/python tools/run_d_strategy_client.py --server http://127.0.0.1:8780
```

客户端只拉取 `strategy` 队列。它调用 D 已交付的 `suggest`、`answer_suggestion` 函数。动作队列仍由 D 的动作端负责；本客户端不会点头、摇头或播放动作。

同一角色只允许运行一个实例；重启客户端发生 MODULE_CONFLICT 时，不要反复改实例抢占。现在可由 C 操作员核对旧进程停止、设备空闲后使用 control.module_reset 单独复位；详见新说明。服务器重启仍会把未完成局归档为中断。

## A、B 调用方式

- A：配置 A 令牌，心跳注册后拉取 `/api/v1/modules/A/commands/next?lane=main`，按正式文档回报任务阶段和结果。
- B：配置 B 令牌，拉取 B/main；采集证据先上传，再回报 capture 结果；登记只在 B 私密界面确认。
- C：使用 C 令牌创建 mock 对局及管理暂停、恢复、退出。
- D：策略脚本可直接使用；motion 队列需 D 的动作客户端另行对接。

默认只允许 mock；启动加 `--enable-robot` 后，满足能力、模式和心跳检查才允许 robot 新局。服务不会自动执行厂商 ROS 动作。实际语音、识牌和动作仍需分别验收。

## 已验证与未验证

已接入 D 新版统一入口：D 全开场验证 582 条路径通过；C/D 固定局号完整对局 58 条路径通过，最多七问。共享部署代码会再次以 Z 盘代码运行测试。

Windows 测试不等同于机器人 Linux 环境运行验证。本次同步不会自动安装机器人依赖或启动机器人服务；上述 Linux 启动步骤需在 SSH 终端执行。
