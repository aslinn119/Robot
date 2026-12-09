"""头部视觉伺服控制器纯函数与状态机的离线单测。"""
import math
import unittest

from robot_strategy import gaze_controller as gc


class PixelErrorTest(unittest.TestCase):
    def test_error_is_center_minus_target(self):
        self.assertEqual(gc.pixel_error((320, 240)), (0.0, 0.0))
        # 目标偏右 30px：error_pan 为负
        self.assertEqual(gc.pixel_error((350, 240)), (-30.0, 0.0))
        # 目标偏上 20px：error_tilt 为正（center_y 240 - target_y 220）
        self.assertEqual(gc.pixel_error((320, 220)), (0.0, 20.0))


class AngleEstimateTest(unittest.TestCase):
    def test_pixel_to_angle_uses_focal_length(self):
        # atan2(30, 581.53) 度 ≈ 2.956
        angle = gc.angle_from_pixels(30.0)
        self.assertAlmostEqual(angle, math.degrees(math.atan2(30, gc.FX)), places=6)
        self.assertAlmostEqual(gc.angle_from_pixels(0.0), 0.0, places=6)


class ControlStepTest(unittest.TestCase):
    def test_deadband_suppresses_small_error(self):
        self.assertEqual(gc.control_step(10.0), 0.0)
        self.assertEqual(gc.control_step(-10.0), 0.0)

    def test_gain_scales_error(self):
        self.assertAlmostEqual(gc.control_step(100.0, deadband=0.0), 1.0, places=6)

    def test_max_step_clamps(self):
        self.assertAlmostEqual(gc.control_step(1000.0, deadband=0.0), 2.0, places=6)
        self.assertAlmostEqual(gc.control_step(-1000.0, deadband=0.0), -2.0, places=6)


class SmoothTest(unittest.TestCase):
    def test_ema_dampens_step_change(self):
        # 从 0 到 30，首帧平滑值只前进 30%
        self.assertAlmostEqual(gc.smooth(30.0, 0.0), 9.0, places=6)
        # 连续收敛
        v = 0.0
        for _ in range(20):
            v = gc.smooth(30.0, v)
        self.assertGreater(v, 29.0)


class ClampTest(unittest.TestCase):
    def test_clamp_bounds(self):
        self.assertEqual(gc.clamp_angle(120.0, 90.0), 90.0)
        self.assertEqual(gc.clamp_angle(-120.0, 90.0), -90.0)
        self.assertEqual(gc.clamp_angle(10.0, 90.0), 10.0)


class PickTargetTest(unittest.TestCase):
    def test_no_targets_returns_none(self):
        self.assertIsNone(gc.pick_target([], None))

    def test_chooses_nearest_to_center_when_no_history(self):
        targets = [(400, 240), (200, 240), (330, 240)]
        self.assertEqual(gc.pick_target(targets, None), (330, 240))

    def test_prefers_continuity_with_last_target(self):
        last = (400, 240)
        targets = [(410, 240), (100, 240)]
        self.assertEqual(gc.pick_target(targets, last), (410, 240))


class GazeStateMachineTest(unittest.TestCase):
    def test_target_at_center_holds(self):
        c = gc.GazeController()
        pan, tilt = c.step((320, 240))
        self.assertEqual(c.state, 'hold')
        self.assertEqual((pan, tilt), (0.0, 0.0))

    def test_off_center_target_tracks(self):
        c = gc.GazeController()
        # 目标偏右 100px，多次平滑后超过死区，进入 track 并朝目标方向调整
        for _ in range(10):
            pan, tilt = c.step((420, 240))
        self.assertEqual(c.state, 'track')
        self.assertNotEqual(pan, 0.0)

    def test_lost_holds_then_searches(self):
        c = gc.GazeController()
        c.step((320, 240))  # hold
        # 丢失后短暂保持
        for _ in range(gc.LOST_HOLD_FRAMES - 1):
            c.step(None)
            self.assertIn(c.state, ('lost', 'hold'))
        # 超时进入搜索
        c.step(None)
        self.assertEqual(c.state, 'search')

    def test_search_stops_when_target_found(self):
        c = gc.GazeController()
        c.start()  # search
        self.assertEqual(c.state, 'search')
        # 搜索中检测到目标，立即切到 track/hold
        c.step((320, 240))
        self.assertIn(c.state, ('track', 'hold'))

    def test_search_exhausts_and_goes_idle(self):
        c = gc.GazeController()
        c.start()
        for _ in range(len(gc.SEARCH_PATH) + 1):
            c.step(None)
        self.assertEqual(c.state, 'idle')

    def test_stop_releases_to_idle(self):
        c = gc.GazeController()
        c.start()
        c.stop()
        self.assertEqual(c.state, 'idle')


if __name__ == '__main__':
    unittest.main()
