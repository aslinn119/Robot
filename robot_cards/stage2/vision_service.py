from datetime import datetime
import time

from private_confirm import private_confirm


class VisionService:

    def __init__(self, camera, upload_evidence):

        self.camera = camera

        # 证据上传函数由通信适配层提供
        self.upload_evidence = upload_evidence

    def handle_capture(
        self, game_id, command_id,
        input_epoch, payload, timeout=5.0, cancel_event=None
    ):

        started = time.monotonic()
        purpose = payload["purpose"]

        if purpose not in ("registration", "reveal"):
            raise ValueError("未知的采集任务")

        # 登记和揭牌都必须重新采集
        result = self.camera.capture(
            game_id=game_id,
            request_id=command_id,
            timeout=timeout,
            cancel_event=cancel_event
        )

        if not result["valid"]:

            return {
                "ok": False,
                "reason": result["reason"]
            }

        if cancel_event is not None and cancel_event.is_set():
            return {"ok": False, "reason": "cancelled"}

        # 上传本次采集的证据
        evidence_id = self.upload_evidence(
            game_id,
            command_id,
            input_epoch,
            result["evidence_path"]
        )

        if cancel_event is not None and cancel_event.is_set():
            return {"ok": False, "reason": "cancelled"}
        if time.monotonic() - started >= timeout:
            return {"ok": False, "reason": "timeout"}

        # 转换成带时区的标准时间字符串
        captured_at = datetime.fromtimestamp(
            result["capture_time"]
        ).astimezone().isoformat()

        # 按照统一接口构造成功结果
        return {
            "ok": True,
            "result": {
                "purpose": purpose,
                "value": result["number"],
                "marker_id": result["marker_id"],
                "consistent_frames": (
                    result["consistent_frames"]
                ),
                "frame_seq": result["frame_seq"],
                "captured_at": captured_at,
                "evidence_id": evidence_id
            }
        }

    def handle_confirm(self, payload, timeout=30.0, cancel_event=None):

        try:

            result = private_confirm(
                payload, timeout, cancel_event
            )

            return {
                "ok": True,
                "result": result
            }

        except InterruptedError:
            return {
                "ok": False,
                "reason": "cancelled"
            }

        except TimeoutError:

            return {
                "ok": False,
                "reason": "confirmation_timeout"
            }

        except (RuntimeError, EOFError):

            return {
                "ok": False,
                "reason": "confirmation_unavailable"
            }
