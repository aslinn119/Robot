> 2026-12-05 实机语音联调版本已单独留档：[A 语音源码快照与启动说明](deployments/2026-12-05_robot_speech_working/README.md)。请明确区分快照与根目录 robot_speech，避免混用。

# Roban 多轮猜牌机器人

课程小组项目。规则与阶段验收以根目录项目方案 PDF 为准。

## 正式联调

本分支是完整 V2 联调候选。默认从同一正式入口启动裁判和 D，复用团队 A/B 客户端。

[全功能启动](docs/正式联调启动.md) · [V1/V2 交付索引](docs/RELEASES.md) · [验收记录](docs/records/2026-12-12_D_full_runtime_release.md)

[12 月 23 日 V2 实机录制基线](deployments/2026-12-23_v2_recording/README.md)

| 包 | 负责人 | 职责 |
| --- | --- | --- |
| robot_speech | A | 句式解析、语音输入、确认与播报反馈 |
| robot_cards | B | 卡牌识别、登记揭牌证据、私密确认 |
| robot_referee | C | 状态机、计次、去重、秘密隔离与结果核验 |
| robot_strategy | D | 候选推理、回答策略、自动动作与人脸注视 |
| robot_interfaces | 全组 | 接口冻结后添加消息与服务 |
| robot_bringup | 全组 | 整机启动与配置 |

业务包的 src/包名/ 存核心 Python 逻辑，scripts/ 存 ROS 入口，tests/ 存独立测试。设备依赖放在适配层，核心逻辑尽量离线运行。

先阅读 [协作说明](docs/development.md)、[接口草案](docs/interfaces.md)、[部署说明](docs/deployment.md)。进度见 [进度表](docs/progress.md)。
