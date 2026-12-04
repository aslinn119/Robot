# B 模块实验室联调指南

## 出发前

在 feature/robot-cards 分支获取最新代码。保留整个 robot_cards 目录，不能只复制 stage2，否则模拟 cards/ 素材缺失。
从仓库根目录运行：

```bash
python -m unittest discover -s robot_cards/stage2/tests -v
```

需要 NumPy 和含 aruco 的 OpenCV。不要在机器人上盲目升级系统 OpenCV/ROS；先核对平台依赖。

复制 `robot_cards/stage2/interface.example.json` 为同目录 `interface.local.json`，填写刘杰提供的 C 局域网地址。保持 module=B、protocol_version=1.0、token_env=ROBAN_TOKEN_B；阈值和备用话题只按全组共享配置调整。
示例的 127.0.0.1 只用于本机服务，机器人连接队友电脑必须改为 C 实际 IPv4。
真实 Token 只设置在 ROBAN_TOKEN_B 环境变量中，不输入公开日志、截图或仓库。

## 到实验室后的顺序

1. C 确认 8780 已启动、B Token 已配置、网络互通，上一 B 实例已停止并按协议复位；不要同时运行两个 B worker。
2. 在机器人加载实验室已有 ROS 环境，检查相机话题有新图像且时间戳正常。
3. 在藏牌玩家专用的私密终端执行预检（不公开投屏）：

```bash
python3 robot_cards/stage2/worker.py --mode robot --config robot_cards/stage2/interface.local.json --check
```

预检仅确认配置、ArUco、ROS 模块可导入及 C 协议，不证明相机有帧、Token 权限或终端交互已通过。

4. 先与 C 跑明确标注的 mock 模式，确认任务格式、证据上传与私密确认。mock 不能与 robot 模式回执混用：

```bash
python3 robot_cards/stage2/worker.py --mode mock --config robot_cards/stage2/interface.local.json
```

5. 停止 mock，通知 C 核对空闲并复位 B 实例后，运行真实模式：

```bash
python3 robot_cards/stage2/worker.py --mode robot --config robot_cards/stage2/interface.local.json
```

6. C 下发登记命令；展示单张牌并保持稳定。B 上传证据后，C 下发私密确认；藏牌者输入 y/n。最终猜测锁定后 C 再下发揭牌命令。B 不创建游戏、不自动判胜负。

## 必测与记录

- 正常：登记→确认→揭牌，每次独立证据；十张牌映射正确，公开页无登记值。
- 确认：拒绝、30 秒超时、取消；均由 C 决定重试或暂停，不能默认确认。
- 图像：无牌、多牌（含相同 ID）、未知 ID、遮挡/过小、旧帧、超时。
- 网络：重复命令、上传回执丢失、结果回执丢失、C 重启、取消后的迟到回执。
- 全组：双向玩法、揭牌冲突、连续新局及异常专项，核对计次和结果。

每项记录日期、双方提交版本、预期与实际、耗时、是否人工介入和脱敏日志。真实证据仅保存在私密位置，不提交 Git。

## 中断与恢复

结果已生成但回执不明：保持 B 进程，结果原事件编号有限重传；不会再次采集或再次询问。
C 服务重启：B 停止旧流程，由 C 按中断局处理；不要拿旧登记值恢复新局。
接单/开工回执不明、认证失败、重复实例、长时间断网：停止操作，由 C 检查任务状态与执行器空闲，再按 control.module_reset 复位旧实例，重启 B。
Ctrl+C 退出后也要通知 C，不直接启动第二个实例；进程退出不保留私密结果账本，不承诺续局。
