import unittest
from robot_strategy.head_motion import segments, trajectory


class HeadMotionTests(unittest.TestCase):
    def test_axes_and_return(self):
        for action, axis in (('nod', 1), ('shake', 0)):
            points = trajectory(action, [1., 2.])
            self.assertEqual(points[-1], (1., 2.))
            self.assertTrue(all(p[1-axis] == (1., 2.)[1-axis] for p in points))
            self.assertLess(max(abs(b[axis]-a[axis]) for a,b in zip(points, points[1:])), .3)

    def test_center(self):
        self.assertEqual(trajectory('center', [3., -2.])[-1], (0., 0.))
        points = trajectory('center', [-17., 0.])
        self.assertEqual(points[-1], (0., 0.))
        self.assertTrue(all(-17 <= p[0] <= 0 and p[1] == 0 for p in points))
        self.assertLessEqual(max(abs(b[0]-a[0]) * 50 for a,b in zip(points, points[1:])), 7.51)
        with self.assertRaises(ValueError):
            trajectory('nod', [-17., 0.])
        with self.assertRaises(ValueError):
            trajectory('center', [-31., 0.])

    def test_limits(self):
        for start, amplitude in (([float('nan'), 0], 5), ([0, 0], 21), ([14, 0], 20)):
            with self.assertRaises(ValueError):
                trajectory('shake', start, amplitude)

    def test_revised_parameters(self):
        nod = trajectory('nod', [0., 0.], 10., 1.)
        shake = trajectory('shake', [0., 0.], 12., 1.)
        self.assertEqual(len(nod), 100)
        self.assertEqual(max(p[1] for p in nod), 10.)
        self.assertEqual(len(shake), 150)
        self.assertEqual((min(p[0] for p in shake), max(p[0] for p in shake)), (-12., 12.))

    def test_lively_answers_and_expressions_have_distinct_turns(self):
        expected = {'nod': [(0, 14), (0, 0), (0, 9), (0, 0)],
                    'shake': [(13, 0), (-13, 0), (8, 0), (0, 0)],
                    'think': [(12, 8), (12, 8), (0, 0)],
                    'celebrate': [(0, -12), (0, -4), (0, -9), (0, 0)]}
        for action, turns in expected.items():
            paths = list(segments(action, (0., 0.), 10., 1., lively=True))
            self.assertEqual([path[-1] for path in paths], turns)

    def test_card_view_holds_until_center(self):
        paths = list(segments('look_at_cards', (4., 0.), 10., 1., card_target=(-25., 13.)))
        self.assertEqual(paths[-1][-1], (-25., 13.))
        self.assertEqual(trajectory('center', paths[-1][-1])[-1], (0., 0.))
        for target in (None, (32., 0.), (0., float('nan'))):
            with self.assertRaises(ValueError):
                list(segments('look_at_cards', (0., 0.), 10., 1., card_target=target))
