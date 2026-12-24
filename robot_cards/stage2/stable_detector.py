import os
import json
import cv2
import numpy as np


class StableDetector:

    def __init__(self, required_frames=3, min_side=25):

        # 读取第一阶段的卡牌映射
        base_dir = os.path.dirname(
            os.path.abspath(__file__)
        )

        with open(
            os.path.join(base_dir, "mapping.json"),
            "r"
        ) as f:
            config = json.load(f)

        self.mapping = {
            int(k): int(v)
            for k, v in config["id_to_number"].items()
        }

        # 保持与第一阶段相同的 ArUco 字典
        self.aruco_dict = (
            cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
            if hasattr(cv2.aruco, "getPredefinedDictionary")
            else cv2.aruco.Dictionary_get(cv2.aruco.DICT_4X4_50)
        )

        self.parameters = (
            cv2.aruco.DetectorParameters()
            if hasattr(cv2.aruco, "DetectorParameters")
            else cv2.aruco.DetectorParameters_create()
        )

        if config.get("dictionary") != "DICT_4X4_50" or self.mapping != dict(enumerate(range(1, 11))):
            raise ValueError("卡牌映射不符合统一协议")

        # 稳定识别参数
        self.detector = (
            cv2.aruco.ArucoDetector(self.aruco_dict, self.parameters)
            if hasattr(cv2.aruco, "ArucoDetector") else None
        )
        self.required_frames = required_frames
        self.min_side = min_side

        self.reset()

    def reset(self):
        # 清空上一次识别的状态
        self.last_id = None
        self.count = 0

    def failure(self, reason):
        # 无效帧会中断连续帧计数
        self.reset()

        return {
            "valid": False,
            "number": None,
            "reason": reason,
            "stable_count": 0
        }

    def update_ids(self, detected_ids):

        # 没有识别到卡牌
        if len(detected_ids) == 0:
            return self.failure("no_card")

        # 同时识别到多张卡牌
        if len(detected_ids) != 1:
            return self.failure("multiple_cards")

        marker_id = int(detected_ids[0])

        # 检查是否属于规定的十张牌
        if marker_id not in self.mapping:
            return self.failure("unknown_id")

        # 判断是否与上一帧一致
        if marker_id == self.last_id:
            self.count += 1
        else:
            self.last_id = marker_id
            self.count = 1

        # 判断是否达到连续帧要求
        stable = self.count >= self.required_frames

        return {
            "valid": stable,
            "number": (
                self.mapping[marker_id]
                if stable else None
            ),
            "reason": (
                "success"
                if stable else "unstable"
            ),
            "stable_count": self.count
        }

    def _detect_markers(self, frame):
        if self.detector is not None:
            return self.detector.detectMarkers(frame)
        return cv2.aruco.detectMarkers(frame, self.aruco_dict, parameters=self.parameters)

    def detect(self, frame):

        if frame is None or frame.size == 0:
            return self.failure("invalid_frame")

        # 使用 ArUco 检测图像中的卡牌
        corners, ids, rejected = self._detect_markers(frame)

        if ids is None or ids.size == 0:
            return self.failure("no_card")

        detected_ids = [
            int(x) for x in ids.flatten()
        ]

        # 不去重，防止两张相同ID的牌被当成一张
        if len(detected_ids) != 1:
            return self.failure("multiple_cards")

        if detected_ids[0] not in self.mapping:
            return self.failure("unknown_id")

        # 计算 ArUco 标记的四条边长
        points = corners[0].reshape(4, 2)

        side_lengths = [
            np.linalg.norm(
                points[i] - points[(i + 1) % 4]
            )
            for i in range(4)
        ]

        # 标记过小，不接受本次识别
        if min(side_lengths) < self.min_side:
            return self.failure("marker_too_small")

        return self.update_ids(detected_ids)
