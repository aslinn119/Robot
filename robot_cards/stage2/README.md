# B 模块第二阶段：采集与模拟接口闭环

负责人：刘九尔。协议基线为刘杰发布的 TEAM_INTERFACE.md v1.0（2026-11-26）。
本目录保留实验室传回代码中的中文注释；第一阶段脚本和 cards/ 不覆盖。

## 当前状态

- 按负责人反馈：第二阶段核心功能及本地模拟闭环已通过，B 与 C 的 HTTP 心跳连接成功。
- 两种玩法完整联调、真实 C 任务队列下的采集/证据/确认全链路、异常专项验收待完成。
- 独立测试的具体环境、覆盖范围与结果见 [测试记录](TEST_RECORD.md)，不据模拟结果声称整机完成。

## 文件职责

| 文件 | 用途 |
| --- | --- |
| stable_detector.py | 固定字典与映射、三帧一致、单牌与最小边长判定 |
| camera_capture.py | ROS 新帧队列、时间戳检查、取消/超时与私密证据保存 |
| mock_camera.py | 以公开 cards/ 图片模拟输入，默认数字 7 |
| vision_service.py | 登记/揭牌采集、上传证据后构造结果、私密确认适配 |
| private_confirm.py | Linux 独立私密终端的 y/n 确认、超时和取消 |
| http_client.py | HTTP 消息、心跳、任务拉取、事件回传与 JPEG 上传 |
| worker.py | 单通道任务执行、结果缓存、取消监测及服务重启检查 |
| mock_test.py | ROS 实相机 + 模拟上传函数的人工闭环，并非纯离线测试 |
| test_camera_capture.py | ROS 实相机的独立交互采集测试 |
| tests/test_stage2.py | 无 ROS 的自动回归，含本机 HTTP 假服务 |

## 依赖与运行

Python 3、NumPy、带 aruco 的 OpenCV。真实机器人另需 ROS、rospy、sensor_msgs、cv_bridge，使用平台已有兼容环境。
本次 Windows 自动回归环境为 Python 3.11、OpenCV 4.10.0。稳定检测器兼容新旧 ArUco 构造接口；第一阶段脚本保留原平台接口。

从仓库根目录执行：

```bash
python -m unittest discover -s robot_cards/stage2/tests -v
python robot_cards/stage2/worker.py --mode mock --base-url http://<C电脑局域网IPv4>:8780
```

启动 worker 前，在本进程环境中安全设置 `ROBAN_TOKEN_B`；不将实际值写进代码、命令示例或 Git。
本机假服务才使用 127.0.0.1；不要用该地址访问队友的电脑。可通过环境变量 `ROBAN_MOCK_CARD` 选择 1～10。
mock 模式仍需要 C 服务；上述 unittest 自带临时假服务，不依赖 C。

在机器人已加载 ROS 环境的独立私密终端运行：

```bash
python3 robot_cards/stage2/test_camera_capture.py
python3 robot_cards/stage2/mock_test.py
python3 robot_cards/stage2/worker.py --mode robot --base-url http://<C电脑局域网IPv4>:8780
```

登记确认使用 select 监听终端输入，当前面向 Linux TTY；Windows 下自动测试使用替身验证确认结果和错误映射，未验证原生交互终端。不得公开投屏该终端。

## 卡牌路径与模拟边界

模拟相机按 `__file__` 查找 `stage2/../cards/card_XX.png`，即 `robot_cards/cards/`；与启动工作目录无关。
图片通过字节解码读取，证据通过 JPEG 编码写入，支持 Windows 中文目录。
mock 会重复提供同一张静态图片并递增模拟帧号，只验证稳定计数与服务逻辑，不能证明真实相机三张新帧或运动/照明稳定性。
相机适配层才负责真实消息时间戳、新帧与重复帧过滤。

## 数据与接口

`DICT_4X4_50`，ID 0～9 对应数字 1～10；至少三帧一致、单牌、最小边长 25 px。
worker 拉取 B/main 命令，回传 accepted/started/result；正常日志不打印牌值或证据。
JPEG 上传成功并核对 SHA-256 后才返回 evidence_id，本地 evidence_path 不出现在网络成功结果中。
登记拒绝是 confirmed=false，不自行改候选值；胜负、登记锁定和揭牌冲突处理由 C 承担。

`stage2/evidence/` 是私密运行产物，已在 B 的 .gitignore 中排除。公开的 cards/ 是制卡素材，允许提交。
Token、本地配置、缓存、私密截图及真实采集证据不得加入 Git。

## 联调准备更新（2026-12-04）

配置、启动与故障恢复步骤见 [实验室联调指南](LAB_GUIDE.md)。新增统一配置校验、备用相机话题、2/5 秒连接/读取超时、有限网络重试、429 退避、结果发件箱及原事件编号重传。
Windows 私密终端已补输入分支，但真实 Windows/Linux TTY 交互均需人工验收；自动测试使用替身。
14 项独立测试通过，不代表真实机器人、C 完整队列或双向玩法完成。

断网导致结果回执不明时，进程内保存结果并重传，不再采集；接单/开工状态不明或 C 重启时保守停止。长期断网、认证冲突或进程退出后需 C 操作员核对并重置，不能承诺崩溃续局。
