import os
import time
import uuid
import threading
from pathlib import Path

import cv2
import rospy

from collections import deque
from sensor_msgs.msg import Image
from cv_bridge import CvBridge
from stable_detector import StableDetector


class CameraCapture:

    def __init__(self, camera_topic="/camera/color/image_raw", required_frames=3, min_side=25):

        self.bridge = CvBridge()
        self.detector = StableDetector(required_frames, min_side)
        self.camera_topic = camera_topic

        # 保存相机发送的新图像
        self.frames = deque(maxlen=10)
        self.condition = threading.Condition()

        # 防止多个采集请求同时执行
        self.capture_lock = threading.Lock()

        # 创建私密证据保存目录
        base_dir = os.path.dirname(
            os.path.abspath(__file__)
        )

        self.evidence_dir = os.path.join(
            base_dir, "evidence"
        )

        os.makedirs(
            self.evidence_dir,
            mode=0o700,
            exist_ok=True
        )
        os.chmod(self.evidence_dir, 0o700)

        # 订阅第一阶段已经验证的相机话题
        self.subscriber = rospy.Subscriber(
            self.camera_topic,
            Image,
            self.image_callback,
            queue_size=1,
            buff_size=2**24
        )

    def image_callback(self, msg):

        # 记录图像到达的时间
        received_at = time.monotonic()

        with self.condition:
            self.frames.append((received_at, msg))
            self.condition.notify_all()

    def save_evidence(self, frame):

        # 使用随机文件名，避免覆盖及泄露牌值
        filename = uuid.uuid4().hex + ".jpg"

        path = os.path.join(
            self.evidence_dir, filename
        )

        success, encoded = cv2.imencode(".jpg", frame)

        if not success:
            raise IOError("证据图像保存失败")

        Path(path).write_bytes(encoded.tobytes())
        os.chmod(path, 0o600)

        return path

    def capture(self, game_id, request_id, timeout=5.0, cancel_event=None):

        with self.capture_lock:

            return self._capture(
                game_id, request_id, timeout, cancel_event
            )

    def _capture(self, game_id, request_id, timeout, cancel_event=None):

        # 记录本次采集请求的开始时间
        start_wall = time.monotonic()
        start_ros = rospy.Time.now()

        # 每次请求都重新进行稳定识别
        self.detector.reset()

        # 清除之前缓存的旧图像
        with self.condition:
            self.frames.clear()

        last_stamp = start_ros
        last_reason = "no_fresh_frame"
        received_frames = 0

        response = {
            "game_id": game_id,
            "request_id": request_id,
            "valid": False,
            "number": None,
            "reason": None,
            "capture_time": None,
            "evidence_path": None
        }

        while not rospy.is_shutdown():

            if cancel_event is not None and cancel_event.is_set():
                last_reason = "cancelled"
                break

            remaining = (
                timeout - (time.monotonic() - start_wall)
            )

            if remaining <= 0:
                break

            # 等待新图像，不进行空循环
            with self.condition:

                if not self.frames:
                    self.condition.wait(
                        timeout=min(remaining, 0.1)
                    )
                    continue

                received_at, msg = self.frames.popleft()

            stamp = msg.header.stamp

            # 拒绝请求之前到达的图像
            if received_at <= start_wall:
                continue

            # 拒绝旧帧、重复帧和无时间戳图像
            if stamp.to_sec() <= 0 or stamp <= last_stamp:
                continue

            last_stamp = stamp
            received_frames += 1

            try:

                frame = self.bridge.imgmsg_to_cv2(
                    msg,
                    desired_encoding="bgr8"
                )

                result = self.detector.detect(frame)

            except Exception:

                self.detector.reset()
                last_reason = "image_processing_error"
                continue

            last_reason = result["reason"]

            # 未达到连续三帧要求，继续采集
            if not result["valid"]:
                continue

            # 超时后不再接受识别结果
            if time.monotonic() - start_wall >= timeout:
                break

            try:
                evidence_path = self.save_evidence(frame)

            except Exception:
                last_reason = "evidence_save_failed"
                break

            response.update({
                "valid": True,
                "number": result["number"],
                "reason": "success",
                "capture_time": stamp.to_sec(),
                "frame_seq": int(msg.header.seq),
                "marker_id": result["number"] - 1,
                "consistent_frames": result["stable_count"],
                "evidence_path": evidence_path
            })

            break

        # 没有成功识别时返回失败原因
        if not response["valid"]:

            response["reason"] = (
                "shutdown"
                if rospy.is_shutdown()
                else last_reason
            )

        # 以下字段用于本地测试和性能统计
        response["received_frames"] = received_frames

        response["elapsed_seconds"] = round(
            time.monotonic() - start_wall,
            3
        )

        return response
