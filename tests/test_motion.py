"""Exercise the public roll example and intermediate action checks."""
import json
from pathlib import Path
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills' / 'dance-reframe' / 'scripts'))
import audition
import full
import review
import roll


class Motion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        example = ROOT / 'examples'
        cls.base = json.loads((example / 'plan.json').read_text(encoding='utf-8'))
        cls.groups = json.loads((example / 'roll.json').read_text(encoding='utf-8'))
        cls.video, _, cls.pts, _, _ = full.inspect(example / 'source.mp4')
        cls.times = np.arange(len(cls.pts)) / 24

    def test_angle_only_choice_preserves_the_path_and_landing(self):
        group = audition.alternatives(self.base, self.groups, self.video, self.pts)['01']
        level, tilted = group['plans']
        np.testing.assert_allclose(review.evaluate(level, self.times),
                                   review.evaluate(tilted, self.times))
        old = audition.checked_path(level, self.video, self.pts)
        new = audition.checked_path(tilted, self.video, self.pts)
        flat = (self.times <= 1.625) | (self.times >= 2.417)
        np.testing.assert_array_equal(old[flat], new[flat])
        self.assertGreater(np.abs(old[48] - new[48]).max(), 10)
        self.assertAlmostEqual(roll.degrees(tilted, self.times)[48], 4)

    def test_same_endpoints_distinct_intermediate_frames(self):
        mark = {'from': 1.5, 't': 2.5, 'label': 'Lift',
                'via': [{'t': 1.875, 'until': 2.125, 'label': 'Knee',
                         'rect': [342, 260, 480, 390]}]}
        plan = dict(self.base, audition_beats=[mark])
        group = audition.alternatives(plan, self.groups, self.video, self.pts)['01']
        via, = group['beats'][0]['via']
        self.assertEqual(via['checked'], 6)
        self.assertEqual(via['distinct_frames'], 6)
        self.assertEqual(via['frames'], [45, 50])
        self.assertTrue(all(c['frames_failed'] == 0 for c in via['options']))
        with self.assertRaises(ValueError):
            audition.alternatives(dict(plan, audition_beats=[{'from': 1.5, 't': 2.5}]),
                                  self.groups, self.video, self.pts)

    def test_handoff_observation_does_not_force_both_dancers_on_screen(self):
        cue = {'from': 1.5, 't': 2, 'handoff': {
            'focus': [358, 203, 566, 448], 'sound': 'Silent example', 'action': 'Right side',
            't': 2.5, 'until': 2.75, 'rect': [800, 205, 905, 401]}}
        plan = dict(self.base, audition_beats=[cue])
        wide = [{'span': [1.14, 3.77], 'alternatives': [{'keys': []}]}]
        group = audition.alternatives(plan, wide, self.video, self.pts)['01']
        report, = group['beats']
        self.assertEqual([x['missed'] for x in report['handoff']['options']], [6, 0])
        self.assertEqual(report['next_comparison']['distinct_frames'], 6)
        self.assertEqual(group['plans'][0]['checks'], self.base['checks'])

    def test_rotation_uses_display_aspect_and_preserves_frame_center(self):
        box = np.array([[40., 20., 280., 140.]])
        points = np.array([[[160., 80.], [190., 80.]]])
        turned = roll.rotate(points, box, np.array([90.]), 4/3)
        np.testing.assert_allclose(turned, [[[160., 80.], [160., 120.]]])
        np.testing.assert_allclose(roll.rotate(turned, box, np.array([-90.]), 4/3), points)
        with self.assertRaisesRegex(ValueError, 'pixel_aspect'):
            full.trajectory(dict(self.base, pixel_aspect='4:3'), self.video, self.pts)

    def test_unsafe_rotation_between_display_frames_fails(self):
        # The first full-width shot cannot turn even if its peak falls between frames.
        move = [[0, 0], [0.012, 4], [0.025, 0]]
        plan = dict(self.base, roll=[move])
        self.assertFalse(roll.degrees(plan, self.times).any())
        with self.assertRaisesRegex(ValueError, 'corner outside'):
            review.evaluate(plan, self.times)

    def test_partial_move_cannot_be_replaced(self):
        moves = self.groups[0]['alternatives'][0]['roll']
        plan = dict(self.base, roll=moves)
        with self.assertRaisesRegex(ValueError, 'complete roll'):
            roll.replace(plan, [1.14, 2], [])
        self.assertEqual(roll.replace(plan, [1.14, 3.77], []), [])
        self.assertEqual(roll.replace(plan, [4.24, 6.31], []), moves)


if __name__ == '__main__':
    unittest.main()
