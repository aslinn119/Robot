# B 卡牌视觉模块

负责人：刘九尔。第一阶段成果保留，第二阶段代码位于 stage2/。

- 第一阶段：generate_cards.py、mapping.json、cards/、verify_cards.py 与 detect_camera.py。
- 第二阶段：[运行与接口说明](stage2/README.md)、[开发总结](stage2/DEVELOPMENT_SUMMARY.md)、[测试记录](stage2/TEST_RECORD.md)。
- 协议以刘杰发布的 TEAM_INTERFACE.md v1.0（2026-11-26）为准，旧 docs/interfaces.md 不作为新 HTTP 接口依据。

当前状态：第二阶段核心功能及本地模拟闭环已通过、B 与 C 的 HTTP 心跳连接成功（负责人反馈）；两种玩法完整联调及异常专项验收待完成。

第一阶段脚本保留原平台 OpenCV 接口，部分脚本须在 robot_cards 目录下启动；新版 ArUco 兼容和不依赖工作目录的模拟素材引用在 stage2 中实现。

不得提交私密 evidence/、Token、本地配置或 Python 缓存。cards/ 为公开制卡素材。
