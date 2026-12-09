import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


script = Path(__file__).resolve().parents[1] / 'scripts/game_gesture.py'
spec = importlib.util.spec_from_file_location('game_gesture', script)
gesture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gesture)


class GestureProjectionTest(unittest.TestCase):
    def test_two_vendor_formats_move_arms_and_return_to_the_same_pose(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'action').mkdir()
            demo_source = root / 'action/demo_frame.py'
            stretch_source = root / '伸展手臂.py'
            speech = []
            for angle in (0, 20, 10, 35, 0):
                pose = [90.] * 12 + [angle, angle, 0., 0., 0., 0.] + [90.] * 4
                speech.append((pose, 1000, 0))
            demo_source.write_text('class DemoFrame:\n    anthropomorphic_speech = ' + repr(speech), encoding='utf-8')
            stretch = {str(i): [[(0, 55 if i % 2 else -55)], [(3000, 0)]] for i in range(13, 19)}
            stretch_source.write_text('u4f38u5c55u624bu81c2_frames = ' + repr(stretch), encoding='utf-8')
            for action, source, constant in (
                    ('greet', demo_source, 'DEMO_SHA256'), ('win_open', stretch_source, 'STRETCH_SHA256')):
                checksum = hashlib.sha256(source.read_bytes()).hexdigest()
                with patch.object(gesture, constant, checksum):
                    plan = gesture.arm_plan(action, root, run=True)
                base = list(range(22))
                poses = gesture.arm_frames(plan['arm_offsets'], base)
                self.assertEqual(sum(move + hold for _, move, hold in poses), plan['timeline_end_ms'])
                self.assertEqual(poses[-1][0], base)
                self.assertNotEqual(poses[0][0][12:18], base[12:18])
                for pose, _, _ in poses:
                    self.assertEqual(pose[:12] + pose[18:], base[:12] + base[18:])
                    self.assertLessEqual(max(abs(a - b) for a, b in zip(pose, base)), 30.)

    def test_missing_vendor_source_is_a_preview_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertFalse(gesture.arm_plan('greet', root)['source_checked'])
            with self.assertRaises(FileNotFoundError):
                gesture.arm_plan('greet', root, run=True)

    def test_cheer_plan_lifts_both_shoulders_and_returns(self):
        plan = gesture.cheer_plan(100., 0., 500)
        base = [0.] * 22
        poses = gesture.arm_frames(plan['arm_offsets'], base)
        self.assertEqual(plan['timeline_end_ms'],
                         sum(move + hold for _, move, hold in plan['arm_offsets']))
        self.assertEqual(poses[0][0][12], -100.)  # ID13 右肩侧举，负值向上
        self.assertEqual(poses[0][0][15], 100.)   # ID16 左肩侧举，正值向上
        self.assertEqual(poses[-1][0], base)
        for pose, _, _ in poses:
            self.assertEqual(pose[:12] + pose[18:], base[:12] + base[18:])
            self.assertLessEqual(max(abs(a) for a in pose[12:18]), gesture.CHEER_MAX_DEG)

    def test_cheer_plan_rejects_out_of_range_inputs(self):
        for kwargs in ({'raise_deg': 0}, {'raise_deg': 121}, {'elbow_deg': 41},
                       {'hold_ms': 3001}, {'pump': 2}, {'shoulder_ids': (13, 17)}):
            with self.assertRaises(ValueError):
                gesture.cheer_plan(**kwargs)

    def test_cheer_plan_can_swap_shoulder_pair_and_flip_signs(self):
        plan = gesture.cheer_plan(60., 0., 0, shoulder_ids=(14, 17), flipped=True)
        first = plan['arm_offsets'][0][0]
        self.assertEqual(first[1], 60.)    # ID14
        self.assertEqual(first[4], -60.)   # ID17

    def test_full_body_completion_requires_duration_empty_queues_and_cache(self):
        idle = SimpleNamespace(data='pause', poseQueueSize=0, jointQueueSize=0)
        queued = SimpleNamespace(data='pause', poseQueueSize=1, jointQueueSize=0)
        target = [0.] * 22
        with patch.object(gesture.time, 'monotonic', return_value=0.045):
            with self.assertRaisesRegex(RuntimeError, 'SDK 过早返回'):
                gesture.confirm_managed_completion('lose', target, 0, 4.1,
                                                   lambda: idle, lambda: target, lambda: False)
        statuses = iter((queued, idle, idle, idle))
        caches = iter(([1.] * 22, target, target, target))
        with patch.object(gesture.time, 'monotonic', return_value=4.2), patch.object(gesture.time, 'sleep'):
            feedback = gesture.confirm_managed_completion('lose', target, 0, 4.1,
                                                          lambda: next(statuses), lambda: next(caches), lambda: False)
        self.assertEqual(feedback['status'], 'controller_completed')
        self.assertEqual(feedback['final_cache'], target)
        self.assertFalse(feedback['physical_verified'])
