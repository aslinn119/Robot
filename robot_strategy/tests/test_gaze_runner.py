"""视觉注视执行器纯函数部分的离线单测。"""
import unittest

from robot_strategy import gaze_runner


class ParseFaceResponseTest(unittest.TestCase):
    def test_area_zero_means_no_face(self):
        # facedetect_node 未检测到返回 [160, 120, 0]，area=0
        self.assertIsNone(gaze_runner.parse_face_response([160.0, 120.0, 0.0]))

    def test_area_positive_scales_to_640x480(self):
        # 检测在 resize 0.5 的 320×240 图上，×2 归一到 gaze_controller 的 640×480
        self.assertEqual(gaze_runner.parse_face_response([160.0, 120.0, 1000.0]), (320.0, 240.0))
        self.assertEqual(gaze_runner.parse_face_response([200.0, 100.0, 500.0]), (400.0, 200.0))

    def test_short_or_empty_data_returns_none(self):
        self.assertIsNone(gaze_runner.parse_face_response([160.0, 120.0]))
        self.assertIsNone(gaze_runner.parse_face_response([]))
        self.assertIsNone(gaze_runner.parse_face_response(None))

    def test_area_none_returns_none(self):
        self.assertIsNone(gaze_runner.parse_face_response([160.0, 120.0, None]))


if __name__ == '__main__':
    unittest.main()
