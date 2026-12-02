import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path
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
