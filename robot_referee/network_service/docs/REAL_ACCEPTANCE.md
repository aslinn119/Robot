# 真实对局验收记录导出

本工具只读 C 私有日志，导出白名单公开字段；不导出私密牌值、图片、特征、令牌、语音原文或原始任务 payload。报告区分 mock 与 robot、正常胜负与退出/中断/活动局。配置为 robot 不独立证明真实设备质量，需现场证据配合。旧代次动作完成单独计数，不算本局有效动作；动作回执不替代物理观察。

原现场 C 目录或动作版均可调用工具，但必须指向实际日志：
```bash
.venv/bin/python tools/export_real_acceptance.py --journal /home/lemon/roban_integration_20261203/Robot/robot_referee/network_service/runtime/network_private/network_private.json
```
默认输出工具目录的 runtime/real_acceptance/时间戳/ 下 report.md、report.json、games.csv；也可 --output 指定路径。工具不启动服务，不触发动作，不改动 A/B/D。日志是单次读取的时间点快照，新对局完成后可重新导出。

2026-12-05 的读取快照：14 条记录中 robot 8 条、mock 6 条。robot 正常胜负 4 条，均为机器人猜牌；另有退出 2 条、中断 2 条。玩家猜牌尚无正常完局记录。不能把这些分母混算为语音模型成功率。
