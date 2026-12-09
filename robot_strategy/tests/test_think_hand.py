import importlib.util
import unittest
from pathlib import Path


script = Path(__file__).resolve().parents[1] / 'scripts/think_hand.py'
spec = importlib.util.spec_from_file_location('think_hand', script)
think_hand = importlib.util.module_from_spec(spec)
spec.loader.exec_module(think_hand)


class ThinkHandTest(unittest.TestCase):
    def test_raise_target_only_changes_right_arm(self):
        base = list(range(22))
        raised = think_hand.raise_target(base)
        self.assertEqual(len(raised), 22)
        self.assertEqual(raised[12:15], list(think_hand.DEFAULT_TARGET))
        for i in range(22):
            if i not in think_hand.RIGHT_ARM_IDX:
                self.assertEqual(raised[i], base[i])

    def test_raise_target_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            think_hand.raise_target([0.0] * 21)
        with self.assertRaises(ValueError):
            think_hand.raise_target([0.0] * 22, (1.0, 2.0))

    def test_plan_lifts_then_returns_to_same_base(self):
        base = think_hand.STAND
        p = think_hand.plan(base)
        raise_frame = p['raise_frames'][0]
        self.assertEqual(raise_frame[0][12:15], list(think_hand.DEFAULT_TARGET))
        for i in range(22):
            if i not in think_hand.RIGHT_ARM_IDX:
                self.assertEqual(raise_frame[0][i], base[i])
        self.assertEqual(p['lower_frames'][0][0], base)
        self.assertEqual(p['timeline_ms'], p['up_ms'] + p['hold_ms'] + p['down_ms'])

    def test_plan_rejects_bad_timing(self):
        base = [0.0] * 22
        for kwargs in ({'up_ms': 50}, {'down_ms': 50}, {'up_ms': 5001}, {'hold_ms': -1}):
            with self.assertRaises(ValueError):
                think_hand.plan(base, **kwargs)

    def test_glance_hits_glance_holds_and_returns_to_start(self):
        segs = list(think_hand.glance_segments((0.0, 0.0)))
        self.assertEqual(len(segs), 3)
        self.assertEqual(segs[0][-1], (8.0, 5.0))   # yaw=0 -> +8
        self.assertEqual(segs[1][-1], (8.0, 5.0))   # 停留段终点仍是 glance
        self.assertEqual(segs[2][-1], (0.0, 0.0))   # 回中
        for seg, dur in zip(segs, think_hand.GLANCE_WAYPOINTS):
            self.assertEqual(len(seg), round(dur * 50))

    def test_glance_flips_side_by_start_yaw(self):
        segs = list(think_hand.glance_segments((3.0, 0.0)))
        self.assertEqual(segs[0][-1], (-5.0, 5.0))  # yaw>0 -> -8


if __name__ == '__main__':
    unittest.main()
