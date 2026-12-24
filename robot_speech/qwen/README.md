# 千问离线语音识别

A 收到 speech.listen 后才从 /audio/stream 采集 16 kHz 单声道 PCM。最长录音 7 秒，检测到说话后静音约 0.6 秒可提前结束。电脑只负责转写，机器人复用 A 的解析、播报、心跳和任务回传。请求编号不匹配、过期或取消的结果不会用于下一轮。

## 启动

1. 在有 NVIDIA GPU 的电脑上准备 Python 3.11 和本地 Qwen3-ASR-0.6B 权重。实验环境使用 PyTorch 2.6.0 + CUDA 12.6、torchaudio 2.6.0。按显卡环境安装 PyTorch，再在本目录执行以下 PowerShell 命令。模型路径按实际位置设置。

~~~powershell
python -m pip install -r requirements.txt
$env:ROBAN_QWEN_MODEL = 'D:/RobanASR/models/Qwen3-ASR-0.6B'
python qwen_asr_server.py
~~~

2. 电脑另开终端，将下方 user@robot 替换为机器人 SSH 地址。电脑服务只监听回环地址。保持隧道开启。

~~~sh
ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -R 127.0.0.1:18781:127.0.0.1:18781 user@robot
~~~

3. 机器人加载 ROS 和工作空间环境，保留麦克风与 AIUI 节点。在 robot_speech 目录执行以下检查。确认 ready 为 true、音频话题持续出帧，按小组配置设置 ROBAN_BASE_URL 和 ROBAN_TOKEN_A。先停止原 A 实例，只启动一个代理。

~~~sh
curl --noproxy '*' --max-time 3 http://127.0.0.1:18781/health
rostopic hz /audio/stream
# 确认频率后按 Ctrl+C，再运行下一行
ROBAN_RUNTIME_MODE=robot ROBAN_ASR_BACKEND=qwen python3 -u scripts/speech_agent.py
~~~

若机器人端口被占用，只修改隧道左侧端口，同时在机器人设置 ROBAN_ASR_PORT。回退时停止代理，取消 ROBAN_ASR_BACKEND 后按原命令重启。录音失败诊断在 ~/.ros/robot_speech/qwen-input-diagnostics.jsonl。不要提交录音、诊断或令牌。

## 验证

从 robot_speech 目录运行 python -m pytest tests 和 python -m unittest discover -s qwen。前者覆盖命令调度、识别窗口、取消和回执，后者覆盖本机工具与 HTTP 服务。测试使用替身，不代表真实 GPU、机器人和现场网络已验收。

local_yes_no.py 用于本地麦克风验证。robot_bridge.py --host 机器人地址 是单独的 SSH 录音实验，不与代理同时使用。lab_check.py 可选读取本机 Downloads/robot_answer.wav。asr_session.py 和 speech_contract.py 用于独立调用。早期云端验证脚本 qwen_yes_no.py 仅供单独试验，直接运行它需要 openai 包、DASHSCOPE_API_KEY 和 QWEN_ASR_BASE_URL，会将音频发往所配置的服务。离线流程不调用云端。
