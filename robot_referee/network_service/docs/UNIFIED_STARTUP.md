# C 裁判统一启动入口

所有命令都可以在机器人任意目录执行；无需手动进入目录、激活虚拟环境或重新复制令牌。

当前含动作的部署入口：

```bash
# 只检查，不启动、不重启、不修改对局日志
bash ~/team_project_d/next_game_auto_1g7xIY/robot_referee/network_service/start_referee.sh --check

# 正式启动：实机 + 原有动作，原 think，寻牌关闭
bash ~/team_project_d/next_game_auto_1g7xIY/robot_referee/network_service/start_referee.sh

# D 单独验证注视动作后，显式启用看向玩家
bash ~/team_project_d/next_game_auto_1g7xIY/robot_referee/network_service/start_referee.sh --thinking-action look_at_person
```

原命令 `bash ~/team_project_d/next_game_auto_1g7xIY/start_c.sh` 也转到统一入口；参数透传。`rollback` 兼容为基础 C 的 `--profile robot`（无自动动作），不回退代码、不删除日志。

基础 C 目录也有相同入口：

```bash
bash ~/roban_integration_20261203/Robot/robot_referee/network_service/start_referee.sh --profile robot
```

## 配置规则

| 项目 | 规则 |
|---|---|
| 令牌 | 优先显式 `ROBAN_TOKEN_FILE`，其次原基础目录 `runtime/team_tokens.sh`，最后当前目录同名文件；没有文件时使用终端已有四个变量。沿用原值，不生成、不显示。 |
| 虚拟环境 | 优先显式 `ROBAN_PYTHON`，其次当前 `.venv/bin/python`，最后基础目录 `.venv/bin/python`；不自动安装依赖。 |
| 日志 | 优先 `--journal-dir`，其次 `ROBAN_JOURNAL_DIR`，默认复用基础 C 的 `runtime/network_private`（基础目录不存在才使用当前目录）。 |
| 网络 | 默认 `0.0.0.0:8780`，可显式改 host/port。端口不可绑定则拒绝启动，不停止任何进程。 |
| 配置 | 默认 `robot-motion`；`robot` 关闭自动动作；`mock` 禁止实机对局。注视及寻牌选项只允许 `robot-motion`。 |
| 版本 | 显示实际 C 源文件和启动器的 SHA256 指纹，避免机器人目录 Git HEAD 过旧造成误判。它不是 Git 提交号。 |

`--check` 不构建裁判对象、不创建日志目录、不加载或归档旧对局、不启动服务。它不代表 A/B/D 已就绪，也不验证真机识别质量、动作方向或停稳。服务启动后仍由现有开局自检检查模块。

正式启动前自动将现有私密日志备份到同目录 `startup_backups/`；失败则拒绝启动。备份包含私密内容，与原日志同样只留本机，不提交 GitHub。端口检查和正式绑定之间仍存在很小的竞争窗口，不允许同时启动多份 C。

## 重启

先结束对局，确认机器人任务收尾，再在旧 C 终端 Ctrl+C。随后运行统一启动命令。新 C 启动后 A/B/D 需按现有规则使用新实例号重新连接。

不再需要手动 source 令牌；启动器不会修改 A/B/D 的代码、令牌或启动方式。
