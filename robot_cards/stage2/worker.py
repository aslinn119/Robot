import os
import time
import threading
import argparse

from http_client import HttpClient, ProtocolError
from vision_service import VisionService


# 将内部错误原因转换为统一协议错误码
ERROR_CODES = {
    "no_card": "NO_CARD",
    "multiple_cards": "MULTIPLE_CARDS",
    "unknown_id": "UNKNOWN_MARKER",
    "unstable": "UNSTABLE_IMAGE",
    "marker_too_small": "UNSTABLE_IMAGE",
    "invalid_frame": "UNSTABLE_IMAGE",
    "no_fresh_frame": "CAMERA_UNAVAILABLE",
    "image_processing_error": "CAMERA_UNAVAILABLE",
    "evidence_save_failed": "EVIDENCE_FAILED",
    "confirmation_timeout": "TIMEOUT",
    "confirmation_unavailable": "CAPABILITY_UNAVAILABLE",
    "cancelled": "CANCELLED",
    "shutdown": "CANCELLED"
}


def failed(code):

    return {
        "status": (
            "cancelled"
            if code == "CANCELLED"
            else "failed"
        ),
        "result": None,
        "error": {
            "code": code,
            "message": code
        }
    }


class Worker:

    def __init__(self, client, service, mode):

        self.client = client
        self.service = service
        self.mode = mode

        self.stop_event = threading.Event()
        self.active_id = None

        # 保存本进程中已执行的命令
        self.completed = {}

        self.server_id = None

    def heartbeat_loop(self):

        while not self.stop_event.is_set():

            active = self.active_id

            try:

                self.client.heartbeat(
                    active_ids=[active] if active else [],
                    runtime_mode=self.mode
                )

            except ProtocolError as exc:

                if exc.code == "MODULE_CONFLICT":
                    self.stop_event.set()
                    return

            self.stop_event.wait(2.0)

    def check_cancel(
        self, command_id, cancel_event,
        monitor_stop
    ):

        while not monitor_stop.wait(0.3):

            if self.stop_event.is_set():
                cancel_event.set()
                return

            try:

                state = self.client.command_status(
                    command_id
                )

                if (
                    state["cancel_requested"]
                    or state["remaining_ms"] <= 0
                    or state["status"] in (
                        "cancelled", "expired"
                    )
                ):
                    cancel_event.set()
                    return

            except ProtocolError:
                # 状态不明确时停止当前采集
                cancel_event.set()
                return

    def execute(self, command):

        cid = command["command_id"]

        # 重复命令不重新执行相机
        if cid in self.completed:
            self.client.event(
                "task.result",
                self.completed[cid],
                command
            )
            return

        self.active_id = cid

        cancel_event = threading.Event()
        monitor_stop = threading.Event()
        monitor = None

        try:

            self.client.event(
                "task.accepted", {}, command
            )

            state = self.client.command_status(cid)

            if (
                state["cancel_requested"]
                or state["status"] in (
                    "cancelled", "expired"
                )
            ):

                terminal = failed("CANCELLED")

            elif state["status"] != "accepted":

                # 未处于允许开工状态，不执行
                return

            else:

                self.client.event(
                    "task.started", {}, command
                )

                timeout = (
                    command["timeout_ms"] / 1000.0
                )

                monitor = threading.Thread(
                    target=self.check_cancel,
                    args=(
                        cid, cancel_event,
                        monitor_stop
                    ),
                    daemon=True
                )
                monitor.start()

                terminal = self.run_task(
                    command, timeout, cancel_event
                )

                if cancel_event.is_set():
                    terminal = failed("CANCELLED")

            monitor_stop.set()

            # 先缓存结果，再尝试发送
            self.completed[cid] = terminal

            self.client.event(
                "task.result", terminal, command
            )

            # 不在普通日志中输出牌值及证据
            print(
                "任务结束:",
                command["command_type"],
                terminal["status"]
            )

        finally:

            monitor_stop.set()
            self.active_id = None

    def run_task(
        self, command, timeout, cancel_event
    ):

        kind = command["command_type"]
        payload = command["payload"]

        try:

            if kind == "vision.capture":

                # 当前实现只支持已验证的默认参数
                if (
                    payload.get("dictionary") != "DICT_4X4_50"
                    or payload.get("camera_topic") != "/camera/color/image_raw"
                    or payload.get("min_consistent_frames") != 3
                    or payload.get("min_marker_side_px") != 25
                ):
                    return failed(
                        "CAPABILITY_UNAVAILABLE"
                    )

                result = self.service.handle_capture(
                    command["game_id"],
                    command["command_id"],
                    command["input_epoch"],
                    payload,
                    timeout,
                    cancel_event
                )

            elif kind == "registration.confirm":

                result = self.service.handle_confirm(
                    payload,
                    timeout,
                    cancel_event
                )

            else:
                return failed("CAPABILITY_UNAVAILABLE")

        except ProtocolError:
            if kind == "vision.capture":
                return failed("EVIDENCE_FAILED")
            return failed("INTERNAL_ERROR")

        except Exception:
            return failed("INTERNAL_ERROR")

        if result["ok"]:

            return {
                "status": "success",
                "result": result["result"],
                "error": None
            }

        code = ERROR_CODES.get(
            result["reason"],
            "INTERNAL_ERROR"
        )

        return failed(code)

    def run(self):

        health = self.client.health()
        self.server_id = health["server_instance_id"]

        self.client.heartbeat(
            runtime_mode=self.mode
        )

        heartbeat = threading.Thread(
            target=self.heartbeat_loop,
            daemon=True
        )
        heartbeat.start()

        print("B 模块启动，运行模式:", self.mode)

        try:

            while not self.stop_event.is_set():

                health = self.client.health()

                if (
                    health["server_instance_id"]
                    != self.server_id
                ):
                    print("C 服务已重启，停止旧任务")
                    self.completed.clear()
                    break

                command = self.client.next_command()

                if command is not None:
                    self.execute(command)

                self.stop_event.wait(0.3)

        except ProtocolError as exc:

            print("通信已停止:", exc.code)

        finally:

            self.stop_event.set()


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--mode",
        choices=["robot", "mock"],
        default="mock"
    )

    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8780"
    )

    args = parser.parse_args()

    token = os.environ.get("ROBAN_TOKEN_B")

    if not token:
        raise SystemExit(
            "请先配置 ROBAN_TOKEN_B"
        )

    if args.mode == "robot":

        import rospy
        from camera_capture import CameraCapture

        rospy.init_node("roban_vision_b")
        camera = CameraCapture()

    else:

        from mock_camera import MockCamera
        camera = MockCamera()

    client = HttpClient(
        args.base_url, token
    )

    service = VisionService(
        camera,
        client.upload_evidence
    )

    worker = Worker(
        client,
        service,
        args.mode
    )

    try:
        worker.run()
    except KeyboardInterrupt:
        worker.stop_event.set()


if __name__ == "__main__":
    main()
