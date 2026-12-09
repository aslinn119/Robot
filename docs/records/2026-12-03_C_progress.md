# C 裁判进度与验收边界

负责人：刘杰。日期：2026-12-03。仅更新 C 已有实现与证据，不代其他模块宣布硬件验收完成。

已实现 8780 HTTP 裁判、双向新卡牌流程、确认与计次、请求去重、日志/超时、人工模块复位、robot 准入及无动作模式。控制台已完成软件测试，用户反馈页面、解锁/锁定、历史和按钮状态正常。

已跑通 B/C/D 的 mock 网络对局：A 为文本模拟，B 为模拟牌 7，四问后猜出 7，最终猜测锁定后揭牌，正确结束。记录见 [C 验收清单](../../robot_referee/network_service/docs/C_ACCEPTANCE_CHECKLIST.md)。

新补公开验收记录导出：单局 Markdown/CSV/JSON，最近对局 CSV；仅导出公开白名单，区分 mock/robot 和异常结束，不自动认证硬件效果。

当前阶段是 M2 主要闭环已通过、进入 M3 真实设备联调；C 已提前实现部分 M4/M5 软件工作。真实语音、真实视觉、双向完整实机、连续十局和动作均不能据此标为完成。

独立测试入口：`robot_referee/network_service/tools/run_tests.py`。前端逻辑测试为 `node --test robot_referee/network_service/tests/console_model.test.mjs`，机器人运行服务不依赖 Node。

验收对照：以 [CARD_GAME_RULES.md](../../robot_referee/network_service/docs/CARD_GAME_RULES.md) 的新开局/揭牌规则为准，旧任务书中的随机秘密数和机器人猜牌开局登记已被替换。
