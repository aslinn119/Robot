# C 独立模拟验收

用于 A 调试语音期间，独立验证裁判和协议流程，不依赖真实语音、视觉或机器人。

## 执行
在机器人 SSH 中（不会连接正式 8780）：
```bash
cd ~/roban_integration_20261203/Robot/robot_referee/network_service
.venv/bin/python tools/run_mock_acceptance.py
```
在 Windows 的独立 C 项目：
```powershell
cd D:\RobanGuessCard_C_Liujie
.\.venv\Scripts\python.exe tools/run_mock_acceptance.py
```
工具只接受可选 `--output` 报告目录参数，不提供服务器地址、令牌或 robot 模式选项。每个用例使用临时日志、随机测试令牌，以及仅绑定 127.0.0.1 的随机端口；所有交互通过 HTTP，结束后关闭服务和删除临时数据。不启动额外的正式 A/B/D，不改变正式裁判。

## 覆盖范围
1. 机器人猜牌：全真回答，调用仓库内 D 策略并最终揭牌。
2. 机器人猜牌：第一次回答故意取反，核验一次假话。
3. 玩家猜牌：合成 JPEG 识牌结果、私密确认、提问、最终猜测确认。
4. 显式改口：更新上一答，次数不变，下一次 D 请求带更新后历史。
5. 单独“不是”属于当前题。
6. 同 request_id 重复投递答案，不重复计次。
7. 不明确意图重答不扣次。
8. 暂停后未结束任务阻止恢复；模拟取消终态收到后允许恢复。
9. 结束后正常新开局，在线实例不需复位。
10. C 重启后拒绝旧 A/B/D，接受新实例重连。

## 产物
默认目录：`runtime/mock_acceptance/<执行时间>/`，含 `report.json` 和 `report.md`。
记录用例结果、每个检查点的预期/实际布尔结果、最终公开状态、HTTP 请求数、耗时、检出提交与实际 Python 源码摘要。源码摘要标识真实部署文件：Z 盘可能直接更新过，不能只凭 git 提交号判断文件版本。

报告明确标识 SIMULATED_SOFTWARE_ONLY、hardware_verified=false、asr_verified=false。A 使用固定脚本回执，B 使用合成图片和结果；这不会验证 A 的中文理解、同句改口解析、声学识别，也不会验证真实相机识牌或动作。不能将这些结果写成实机通过。临时令牌不输出到报告；正式团队令牌从不读取。

全部通过退出码为 0；存在失败退出码为 1。每项独立运行，一项失败后继续其余用例并输出报告。运行不要求重启正式裁判。
