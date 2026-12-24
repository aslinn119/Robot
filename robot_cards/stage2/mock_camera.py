import os
import cv2
import time
import uuid
from pathlib import Path
import numpy as np

from stable_detector import StableDetector


class MockCamera:

    def __init__(self, camera_topic="/camera/color/image_raw", required_frames=3, min_side=25):

        self.detector = StableDetector(required_frames, min_side)
        self.camera_topic = camera_topic
        self.base_dir = os.path.dirname(
            os.path.abspath(__file__)
        )

        self.evidence_dir = os.path.join(
            self.base_dir, "evidence"
        )

        os.makedirs(
            self.evidence_dir,
            mode=0o700,
            exist_ok=True
        )
        os.chmod(self.evidence_dir, 0o700)

        self.frame_seq = 0

        # 默认模拟识别数字7
        self.number = int(
            os.environ.get("ROBAN_MOCK_CARD", "7")
        )

    def capture(
        self, game_id, request_id,
        timeout=5.0, cancel_event=None
    ):

        self.detector.reset()

        path = os.path.join(
            self.base_dir,
            "..", "cards",
            "card_%02d.png" % self.number
        )

        # 相对脚本定位卡牌，不依赖启动目录；字节解码兼容 Windows 中文路径
        try:
            image = cv2.imdecode(
                np.frombuffer(Path(path).read_bytes(), dtype=np.uint8),
                cv2.IMREAD_COLOR
            )
        except OSError:
            image = None

        if image is None:
            return {
                "valid": False,
                "reason": "no_card"
            }

        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:

            if cancel_event is not None:
                if cancel_event.wait(0.05):
                    return {
                        "valid": False,
                        "reason": "cancelled"
                    }
            else:
                time.sleep(0.05)

            self.frame_seq += 1
            result = self.detector.detect(image)

            if not result["valid"]:
                continue

            evidence_path = os.path.join(
                self.evidence_dir,
                uuid.uuid4().hex + ".jpg"
            )

            encoded_ok, encoded = cv2.imencode(".jpg", image)
            if not encoded_ok:
                return {
                    "valid": False,
                    "reason": "evidence_save_failed"
                }

            try:
                Path(evidence_path).write_bytes(encoded.tobytes())
                os.chmod(evidence_path, 0o600)
            except OSError:
                return {"valid": False, "reason": "evidence_save_failed"}

            return {
                "valid": True,
                "number": result["number"],
                "marker_id": result["number"] - 1,
                "consistent_frames":
                    result["stable_count"],
                "frame_seq": self.frame_seq,
                "capture_time": time.time(),
                "evidence_path": evidence_path,
                "reason": "success"
            }

        return {
            "valid": False,
            "reason": "unstable"
        }
