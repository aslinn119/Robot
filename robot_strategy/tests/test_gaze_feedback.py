"""可重复的视觉反馈试验，使用每条命令即时作用到模拟相机的头部替身。"""
import math
import unittest
from unittest.mock import patch

from robot_strategy import gaze_runner as gaze


class Clock:
    def __init__(self):
        self.now = 0.
        self.stopped = False

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def is_set(self):
        return self.stopped

    def wait(self, seconds):
        self.sleep(seconds)


class Head:
    def __init__(self):
        self.point = (0., 0.)
        self.published = []
        self.stuck = False

    def read(self, deadline):
        return self.point

    def check(self, deadline, *, before_start=False):
        return 'running' if self.stuck else 'pause'

    def publish(self, point):
        self.published.append(point)
        if not self.stuck:
            self.point = point


class FeedbackLoopTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.head = Head()
        self.records = []
        self.reads = 0

    def detect(self, deadline):
        self.reads += 1
        yaw, pitch = self.head.point
        return (370 + 10*yaw, 210 - 10*pitch)

    def run_loop(self, read, deadline=12):
        class Reader:
            def read(self, deadline):
                return read(deadline)

        def report(status, **fields):
            self.records.append(dict(status=status, **fields))

        with patch.object(gaze, 'time', self.clock):
            return gaze.run_look_at_person(self.head, deadline, self.clock, report, make_reader=Reader)

    def test_repeated_commands_reduce_error_then_confirm_center(self):
        self.assertEqual(self.run_loop(self.detect), (None, None))
        tracks = [row for row in self.records if row['status'] == 'tracking_sample']
        self.assertGreater(len(tracks), 5)
        self.assertLess(tracks[1]['target'][0], 0)
        self.assertLess(tracks[1]['target'][1], 0)
        self.assertGreater(len({row['target'] for row in tracks}), 3)
        errors = [math.dist(row['center'], (320, 240)) for row in tracks]
        self.assertLess(errors[-1], errors[0] / 2)
        self.assertEqual(self.head.point, (0., 0.))

    def test_bodyhub_pitch_sign(self):
        from robot_strategy.gaze_controller import GazeController
        for y, direction in ((130, -1), (350, 1), (240, 0)):
            pan, pitch = GazeController().step((320, y))
            self.assertEqual(pan, 0)
            if direction:
                self.assertGreater(direction * pitch, 0)
            else:
                self.assertEqual(pitch, 0)

    def test_centered_face_produces_no_joint_writes(self):
        self.assertEqual(self.run_loop(lambda _: (323, 235)), (None, None))
        self.assertEqual(self.head.published, [])
        self.assertEqual(len([row for row in self.records if row['status'] == 'tracking_sample']), 3)

    def test_loss_ends_tracking_without_scan_and_returns(self):
        def lose(deadline):
            return self.detect(deadline) if self.reads < 4 else None

        self.assertEqual(self.run_loop(lose)[0], 'NO_FACE')
        tracked = [row for row in self.records if row['status'] == 'tracking_sample']
        self.assertEqual([row['center'] for row in tracked[-3:]], [None] * 3)
        self.assertEqual(len({row['target'] for row in tracked[-4:]}), 1)
        self.assertEqual(self.head.point, (0., 0.))

    def test_cancel_in_read_skips_late_frame_and_returns(self):
        def cancel(deadline):
            center = self.detect(deadline)
            if self.reads == 3:
                self.clock.stopped = True
            return center

        self.assertEqual(self.run_loop(cancel)[0], 'CANCELLED')
        self.assertEqual(len([row for row in self.records if row['status'] == 'tracking_sample']), 2)
        self.assertEqual(self.head.point, (0., 0.))

    def test_no_face_budget_and_unconfirmed_stop(self):
        self.assertEqual(self.run_loop(lambda _: None, deadline=6)[0], 'NO_FACE')
        self.assertEqual(self.head.published, [])
        self.clock.now = 0.

        def freeze(deadline):
            center = self.detect(deadline)
            if self.reads == 2:
                self.head.stuck = True
            return center if self.reads < 3 else None

        with self.assertRaises(TimeoutError):
            self.run_loop(freeze)


class FaceContractTest(unittest.TestCase):
    def test_vendor_result(self):
        from types import SimpleNamespace
        import time
        reader = gaze.FaceReader.__new__(gaze.FaceReader)
        for raw, expected in [((231.5, 102.5, 28561.), (463., 205.)),
                              ((160., 120., 0.), None)]:
            reader.proxy = lambda: SimpleNamespace(result=raw)
            self.assertEqual(reader.read(time.monotonic()+2), expected)
            self.assertEqual(reader.last_detection, raw)
        for raw in (None, [1], [320, 120, 1], [1, math.nan, 3], [1, 2, 0]):
            with self.assertRaises(gaze.FaceUnavailable):
                gaze.parse_face_response(raw)

    def test_timeout_is_not_empty(self):
        reader = gaze.FaceReader.__new__(gaze.FaceReader)
        reader.proxy = object()
        with patch.object(gaze, 'bounded', side_effect=TimeoutError):
            with self.assertRaisesRegex(gaze.FaceUnavailable, 'RPC_TIMEOUT'):
                reader.read(math.inf)
