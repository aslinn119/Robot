# 2026-12-05 实机联调 A 语音源码快照

本目录逐字节保存 `/home/lemon/robot_speech_deploy_20261203` 中本次联调使用的 18 个 Python 源文件。刘杰反馈本轮语音识别已明显改善，因此独立留档，避免被其他分支或后续修改覆盖。文件清单和 SHA256 见 MANIFEST.json。

## 版本关系
- 本目录是机器人部署目录的源码快照，**不是直接用 A 分支替换 main 中的 robot_speech**。
- C 裁判的当前源码仍在根目录 `robot_referee/network_service`；本次揭牌超时与提示修正对应 main 提交 81cf0a9。
- 根目录 robot_speech、A 的修复分支和该实机部署快照存在差异；需要复现本次 A 行为时，明确使用本目录，不能混用其中部分文件。
- 当前机器人目录没有被本次上传改写，也没有重启其进程。快照记录的是当时磁盘源码，不能作为 Python 进程内存快照或完整实机验收证明。

## 从仓库启动此 A 版本
在机器人 Linux 上进入该快照目录，先按成员 A 的既有方式加载自己的 ROBAN_TOKEN_A（不要在群里或命令参数中粘贴令牌），再执行：
```bash
source ~/robot_ros_application/catkin_ws/devel/setup.bash
export ROS_NAMESPACE=/
export ROBAN_BASE_URL=http://10.129.108.111:8780
export ROBAN_RUNTIME_MODE=robot
python3 scripts/speech_agent.py
```
需要机器人原有 ROS/AIUI 运行环境。C 重启后需生成新实例号，启动客户端时按现有逻辑处理。不在同一角色上同时启动多个客户端。

## 保存和验证范围
18 个文件与捕获时机器人源码哈希一致，Python 3.8 语法检查通过。没有上传令牌、日志、照片、模型权重、虚拟环境、缓存或 `.before_*` 备份。

用户已观察到该轮语音改善，但未据此宣称全部口音/噪声条件通过。猜牌流程中的 B 揭牌 NO_CARD 属于另一个待实机验证的环节，不能把语音改善当作完整项目验收完成。
