#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A 的 TEAM_INTERFACE v1.0 客户端入口：拉命令、执行、回传。

与旧的 `speech_node.py` 的区别：
- 旧节点自己编排「提议 → 复述 → 确认」（v0.2 进程内接口，已由规范取代）；
- 本脚本只做 C 派的 `speech.say` / `speech.listen` 两条命令，**顺序由 C 决定**。

启动（机器人上，先 source 环境）：

    export ROBAN_BASE_URL=http://<C的局域网IP>:8780
    export ROBAN_TOKEN_A=<A 的令牌>
    python3 scripts/speech_agent.py

离线模拟（Windows/无 ROS 环境，对接本地 C 服务）：

    python3 scripts/speech_agent.py --mock --base-url http://127.0.0.1:8780 --token <令牌>

可选环境变量：
    ROBAN_RUNTIME_MODE   mock / robot（默认 robot；传 --mock 强制为 mock）
    ROBAN_LOG_PATH       事件日志路径；默认 ~/.ros/robot_speech/agent-<run_id>.jsonl
    ROBAN_LOG_RAW_TEXT   1 时记录原始语音文本
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from typing import Optional, Sequence

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.join(os.path.dirname(_HERE), "src")
for _path in (_HERE, _SRC):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from robot_speech import (  # noqa: E402
    CommandAgent,
    EventLog,
    HttpRefereeClient,
    QueueInput,
    ScriptedInput,
    SimulatedSpeaker,
    default_handlers,
)
from robot_speech.http_client import RefereeHttpError  # noqa: E402
from robot_speech.team_protocol import SOURCE_A  # noqa: E402


def _fatal(message: str) -> int:
    print(f"[错误] {message}", file=sys.stderr)
    return 2


class _PrintingMockSpeaker(SimulatedSpeaker):
    """离线模拟播报：在终端打印机器人说的话，同时返回 COMPLETED。"""

    def speak(self, text: str):
        print(f"[A-mock 播报] {text}", flush=True)
        return super().speak(text)


def _start_stdin_feeder(target: QueueInput) -> threading.Thread:
    """后台读 stdin 推入非阻塞队列，避免 input() 卡死超时与取消检查。"""

    def _read() -> None:
        while True:
            line = sys.stdin.readline()
            if not line:
                return
            text = line.strip()
            if text:
                target.push(text)

    thread = threading.Thread(target=_read, name="mock-stdin", daemon=True)
    thread.start()
    return thread


def _build_devices(runtime_mode: str, log: EventLog, script_inputs: Sequence[str]):
    if runtime_mode == "mock":
        speaker = _PrintingMockSpeaker()
        if script_inputs:
            input_source = ScriptedInput(script_inputs)
        else:
            input_source = QueueInput(drain_before_listen=True)
            _start_stdin_feeder(input_source)
            print("[A-mock] 已启用非阻塞终端输入：需要模拟玩家说话时直接输入一行回车", flush=True)
        return speaker, input_source

    if runtime_mode != "robot":
        raise RuntimeError(f"不支持的 ROBAN_RUNTIME_MODE={runtime_mode!r}（仅支持 robot / mock）")

    import rospy  # noqa: E402
    from speech_node import RosInput, RosSpeaker  # noqa: E402

    # 必须先初始化 ROS 节点，再创建订阅器与服务代理
    if not rospy.core.is_initialized():
        rospy.init_node("robot_speech_agent", anonymous=False)
    speaker = RosSpeaker(log=log)
    if os.environ.get("ROBAN_ASR_BACKEND") == "qwen":
        from qwen_ros_input import QwenRosInput
        input_source = QwenRosInput(log=log)
    else:
        input_source = RosInput(lambda: None, log=log)
    return speaker, input_source


def _parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="A 模块 TEAM_INTERFACE v1.0 命令代理")
    parser.add_argument("--mock", action="store_true", help="使用离线模拟设备（不依赖 ROS）")
    parser.add_argument("--base-url", default=None, help="C 服务地址，默认读取 ROBAN_BASE_URL")
    parser.add_argument("--token", default=None, help="A 的令牌，默认读取 ROBAN_TOKEN_A")
    parser.add_argument(
        "--input",
        dest="inputs",
        action="append",
        default=[],
        help="仅 mock 模式：预置一句模拟玩家语音，可多次传入",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_args(argv)
    base_url = (args.base_url or os.environ.get("ROBAN_BASE_URL", "")).strip()
    token = (args.token or os.environ.get("ROBAN_TOKEN_A", "")).strip()
    runtime_mode = "mock" if args.mock else os.environ.get("ROBAN_RUNTIME_MODE", "robot").strip().lower()

    if not base_url:
        return _fatal("未设置 ROBAN_BASE_URL，例如 http://192.168.1.20:8780")
    if not token:
        return _fatal("未设置 ROBAN_TOKEN_A（令牌不要写进代码或日志）")

    run_id = time.strftime("%Y%m%d-%H%M%S")
    log_path = os.environ.get("ROBAN_LOG_PATH") or os.path.expanduser(
        f"~/.ros/robot_speech/agent-{run_id}.jsonl"
    )
    os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
    log = EventLog(
        open(log_path, "a", encoding="utf-8"),
        session=f"a-{run_id}",
        include_text=os.environ.get("ROBAN_LOG_RAW_TEXT") == "1",
    )
    log.anchor()

    end_reason = "exit"
    try:
        client = HttpRefereeClient(base_url, token, source=SOURCE_A)
        print(f"C = {base_url}  模式 = {runtime_mode}  实例 {client.instance_id}  日志 {log_path}")

        try:
            health = client.health()
        except RefereeHttpError as exc:
            end_reason = f"health_failed:{exc.code}"
            return _fatal(f"连不上 C：{exc}")

        print(f"health: {health.get('data', {}).get('service_status')}")

        try:
            speaker, input_source = _build_devices(runtime_mode, log, args.inputs)
        except Exception as exc:
            end_reason = f"device_init_failed:{type(exc).__name__}"
            return _fatal(f"初始化设备（mode={runtime_mode}）失败：{exc}")

        rejected_log_path = os.environ.get("ROBAN_REJECTED_LOG_PATH") or (
            os.path.splitext(log_path)[0] + "-rejected.jsonl"
        )
        agent = CommandAgent(
            client,
            default_handlers(speaker, input_source, log=log),
            source=SOURCE_A,
            log=log,
            runtime_mode=runtime_mode,
            rejected_log_path=rejected_log_path,
            device_degraded_check=lambda: bool(getattr(input_source, "device_degraded", False)),
        )

        if runtime_mode == "robot":
            import rospy  # noqa: E402

            rospy.on_shutdown(agent.stop)

        print("开始拉取命令（Ctrl-C 退出）")
        try:
            agent.run_forever()
        except KeyboardInterrupt:
            end_reason = "keyboard_interrupt"
            print("\n已停止")
        return 0
    finally:
        log.emit("session.end", data={"reason": end_reason})
        log.close()


if __name__ == "__main__":
    raise SystemExit(main())
