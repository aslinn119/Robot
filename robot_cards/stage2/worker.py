import os
import time
import threading
import argparse
import uuid
from configuration import load_config

from http_client import HttpClient, ProtocolError
from vision_service import VisionService


# 将内部错误原因转换为统一协议错误码
ERROR_CODES = {
    "no_card": "NO_CARD",
    "multiple_cards": "MULTIPLE_CARDS",
    "unknown_id": "UNKNOWN_MARKER",
    "unstable": "UNSTABLE_IMAGE",
    "timeout": "TIMEOUT",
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
        self.pending_results = {}
        self.result_ids = {}

        self.server_id = None

    def send_result(self, command, terminal):
        cid = command["command_id"]
        self.pending_results[cid] = (command, terminal)
        request_id = self.result_ids.setdefault(cid, uuid.uuid4().hex)
        try:
            receipt = self.client.event("task.result", terminal, command, request_id=request_id)
        except ProtocolError:
            if command.get("command_type") == "registration.confirm":
                print("确认回执尚未送达；保留原结果等待重试，请勿重复操作。", flush=True)
            raise
        self.pending_results.pop(cid, None)
        if command.get("command_type") == "registration.confirm":
            disposition = (receipt or {}).get("disposition", "unknown")
            print("C已收到私密确认任务回执，处理状态:", disposition, "；等待裁判推进。", flush=True)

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

                if self.client.health()["server_instance_id"] != self.server_id:
                    self.stop_event.set()
                    cancel_event.set()
                    return
                state = self.client.command_status(command_id)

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
            self.send_result(command, self.completed[cid])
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

            self.send_result(command, terminal)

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

                # 必须与启动时共享配置一致，不能静默执行不同参数
                if (
                    payload.get("dictionary") != "DICT_4X4_50"
                    or payload.get("camera_topic") != getattr(self.service.camera, "camera_topic", "/camera/color/image_raw")
                    or payload.get("min_consistent_frames") != getattr(self.service.camera.detector, "required_frames", 3)
                    or payload.get("min_marker_side_px") != getattr(self.service.camera.detector, "min_side", 25)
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

                print("等待藏牌玩家在本私密窗口按 Y/N，无需回车。", flush=True)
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

        if kind == "registration.confirm":
            if result["ok"]:
                print("已选择，正在提交裁判……" if result["result"]["confirmed"] else
                      "已拒绝候选，正在通知裁判重新采集……", flush=True)
            else:
                print("本次私密确认未完成:", result["reason"], flush=True)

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
        if health.get("protocol_version") != "1.0":
            raise ProtocolError("UNSUPPORTED_VERSION")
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

                try:
                    for pending_command, terminal in list(self.pending_results.values()):
                        self.send_result(pending_command, terminal)
                    command = self.client.next_command()
                    if command is not None:
                        self.execute(command)
                except ProtocolError as exc:
                    if exc.code != "SERVICE_UNAVAILABLE" or not self.pending_results:
                        raise
                    # 只重传已缓存的终态，不再采集或再次询问玩家。
                    self.stop_event.wait(1.0)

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
        default=None
    )

    parser.add_argument("--config", help="共享 interface.local.json 路径")
    parser.add_argument("--check", action="store_true", help="只检查配置、依赖及 C 健康状态")
    args = parser.parse_args()
    config = load_config(args.config)
    base_url = args.base_url or config["base_url"]

    token = os.environ.get("ROBAN_TOKEN_B")

    if not token:
        raise SystemExit(
            "请先配置 ROBAN_TOKEN_B"
        )

    client = HttpClient(base_url, token, config["connect_timeout_ms"] / 1000,
                        config["read_timeout_ms"] / 1000)
    if args.check:
        import cv2
        from stable_detector import StableDetector
        StableDetector(config["min_consistent_frames"], config["min_marker_side_px"])
        if args.mode == "robot":
            import rospy
            import cv_bridge
            from sensor_msgs.msg import Image
        health = client.health()
        if health["protocol_version"] != "1.0":
            raise SystemExit("C 协议版本不兼容")
        print("配置与 ArUco 正常；C 服务状态:", health.get("service_status", "unknown"))
        return

    if args.mode == "robot":

        import rospy
        from camera_capture import CameraCapture

        rospy.init_node("roban_vision_b")
        camera = CameraCapture(config["camera_topic"], config["min_consistent_frames"], config["min_marker_side_px"])

    else:

        from mock_camera import MockCamera
        camera = MockCamera(config["camera_topic"], config["min_consistent_frames"], config["min_marker_side_px"])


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
