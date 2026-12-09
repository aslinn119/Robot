# 联调诊断与时间线

C 专用只读接口：`GET /api/v1/operator/diagnostics`，使用原 C Bearer 令牌；无令牌返回 401，其他成员令牌返回 403。

返回 format_version、服务实例、生成时间、当前局号/代次/阶段、模块与阻塞任务快照，以及当前局最近最多 200 条 events。工作台展示最近 20 条，解锁 C 后可导出 JSON。

事件包含暂停、恢复、结束、任务接收/启动/终态、任务回执拒绝。暂停原因区分 TASK_TIMEOUT、TASK_FAILED、MODULE_OFFLINE、EXPLICIT_PAUSE；任务失败记录白名单错误码，不保存自由文本错误信息。source 为 A/B/C/D 或 system，表示触发该动作的请求来源或系统检测，不标识具体个人。暂停记录展示的是当时触发原因；当前阻塞任务可能随后变化。

回执拒绝不改变游戏结果、任务状态和计次。绑定错误记录 game_id/input_epoch 和语音窗口 question_id/pending_id/pending_version 的差异；只保留 UUID、整数或 null，其他值统一替换成 <invalid>。仅已绑定实例对自己已知任务的回执可产生拒绝诊断，同一模块同一 request_id 同一错误码去重。拒绝诊断在业务回滚之后单独持久化，记录失败不得覆盖原协议错误。

诊断不包含令牌、原始语音、原始回执、牌值、特征向量或图片。保留最近最多 2000 条诊断事件写入原私有日志；重启保留，但当前接口只导出当前局，旧事件不会伪造成新局原因。软件回归不能代替实机收音和视觉验收。

## 启用
本次涉及 Python 后端，需要在对局结束、模块任务空闲后协调重启裁判。仅刷新网页无法让旧进程增加诊断接口；旧服务时页面会显示升级提示。不能为了启用诊断中途杀掉活动对局，也不自动恢复、复位或重放任务。新进程不续跑旧局，按原中断规则归档。

SSH 裁判终端 Ctrl+C 结束后，在正确目录重新加载配置：
```bash
cd ~/roban_integration_20261203/Robot/robot_referee/network_service
set -a
source runtime/team_tokens.sh
set +a
.venv/bin/python tools/run_referee_server.py --host 0.0.0.0 --port 8780 --enable-robot
```
重新启动 A/B/D 客户端后，浏览器 Ctrl+F5 并解锁 C；旧实例绑定按原协议处理。


## 页面显示
联调时间线默认折叠为“本局联调记录（点击展开）”；仅包含当前局，切换新局自动收起。展开状态在同一局轮询期间保留；历史记录浏览不混入当前局诊断。
