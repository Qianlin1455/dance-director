"""Regression for a retake that changes anonymous labels in an otherwise unchanged group."""
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/dance-reframe/scripts'))
import audition as ad

SOURCE = ROOT / 'examples/source.mp4'


class Retakes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.first, cls.next = cls.root / 'first', cls.root / 'next'
        base = dict(size=[960,540], fps='source_pts', start=0, duration=12,
                    keys=[[t,1,480,540] for t in (0,2,3,4,6,7,12)])
        groups = [
            dict(span=[0,2], alternatives=[dict(keys=[[1,2,480,405]],
                 checks=[dict(label='hands', t=1, rect=[360,210,600,330])])]),
            dict(span=[4,6], alternatives=[dict(keys=[[5,1.5,480,450]])])]
        ad.save(cls.root/'base.json', base)
        # Force both permutations in the test only. The rendered clips and mergers are real.
        for i, pack in enumerate((cls.first, cls.next)):
            if i:
                groups[1]['alternatives'][0]['keys'] = [[5,2,600,450]]
            path = cls.root/f'groups{i}.json'
            ad.save(path, groups)
            with patch.object(ad.compare.random.SystemRandom, 'shuffle',
                              lambda self, seq: seq.reverse() if i else None):
                ad.build(SOURCE, cls.root/'base.json', path, pack)
        cls.old = ad.read(cls.first/'blind/ballot.json')
        cls.new = ad.read(cls.next/'blind/ballot.json')

    def setUp(self):
        tmp = TemporaryDirectory(dir=self.root)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.output = self.folder/'result.json'

    def votes(self, name, data, a, b):
        path = self.folder/name
        items = deepcopy(data)
        for group, label in zip(('01', '02'), (a,b)):
            items[group].update(choice=label, reason='test subject', cost='test context')
        ad.save(path, items)
        return path

    def test_stale_row_rejected_even_with_fresh_second_vote(self):
        mixed = {'01':self.old['01'], '02':self.new['02']}
        ballot = self.votes('votes', mixed, 'B', 'A')
        with self.assertRaisesRegex(ValueError, '01: vote'):
            ad.merge(SOURCE, self.next, ballot, self.output)
        self.assertFalse(self.output.exists())

    def test_carry_relabels_unchanged_group_and_preserves_checks(self):
        path = self.votes('votes', self.old, 'B','NONE')
        draft = self.folder/'draft.json'
        ad.carry(self.first, path, self.next, draft)
        rows = ad.read(draft)
        self.assertEqual(rows['01']['choice'], 'A')
        self.assertEqual(rows['01']['notes_from']['choice'], 'B')
        self.assertEqual(rows['01']['notes_from']['review_id'], self.old['01']['review_id'])
        self.assertEqual(rows['01']['review_id'], self.new['01']['review_id'])
        self.assertEqual(rows['02'], self.new['02'])
        with self.assertRaisesRegex(ValueError, '02: unresolved'):
            ad.merge(SOURCE, self.next, draft, self.output)
        rows['02'].update(choice='A', reason='new test', cost='new context')
        ad.save(self.folder/'final', rows)
        ad.merge(SOURCE, self.next, self.folder/'final', self.output)
        plan = ad.read(self.output)
        self.assertIn([1,2,480,405], plan['keys'])
        self.assertIn([5,2,600,450], plan['keys'])
        self.assertEqual(plan['checks'][0]['label'], 'hands')
        self.assertEqual(ad.read(path)['01']['choice'], 'B')

    def test_wrong_folder_and_repeated_translation(self):
        with self.assertRaisesRegex(ValueError, 'audition build'):
            ad.load_pack(self.folder)
        path = self.votes('votes', self.old, 'B', 'NONE')
        first = self.folder/'draft'
        ad.carry(self.first, path, self.next, first)
        ad.carry(self.next, first, self.first, self.output)
        row = ad.read(self.output)['01']
        self.assertEqual(row['carried_from']['choice'], 'A')
        self.assertEqual(row['notes_from']['choice'], 'B')
        self.assertEqual(row['choice'], 'B')
        self.assertEqual(row['reason'], ad.read(path)['01']['reason'])

    def test_changed_carried_letter_requires_new_decision(self):
        votes = self.votes('votes', self.old, 'B', 'NONE')
        draft = self.folder/'draft'
        ad.carry(self.first, votes, self.next, draft)
        rows = ad.read(draft)
        rows['01']['choice'] = 'B'
        rows['02'].update(choice='A', reason='test', cost='test')
        ad.save(self.folder/'edited', rows)
        with self.assertRaisesRegex(ValueError, 'carried vote was edited'):
            ad.merge(SOURCE, self.next, self.folder/'edited', self.output)
        self.assertFalse(self.output.exists())

    def test_changed_group_is_not_carried_even_if_previously_accepted(self):
        path = self.votes('votes', self.old, 'A', 'B')
        ad.carry(self.first, path, self.next, self.output)
        result = ad.read(self.output)
        self.assertEqual(result['02'], self.new['02'])
        self.assertEqual(result['01']['choice'], 'B')

    def test_unchanged_pack_and_unbound_votes(self):
        path = self.votes('votes', self.old, 'B', 'A')
        ad.merge(SOURCE, self.first, path, self.output)
        self.assertIn([1,2,480,405], ad.read(self.output)['keys'])
        old = ad.read(path)
        old['01'].pop('review_id')
        bare = self.folder/'unbound'
        ad.save(bare, old)
        for action in (lambda:ad.merge(SOURCE, self.first, bare, self.folder/'bad'),
                       lambda:ad.carry(self.first, bare, self.next, self.folder/'bad')):
            with self.assertRaisesRegex(ValueError,'01: vote'):
                action()
        self.assertFalse((self.folder/'bad').exists())

    def test_source_span_protection_and_film_affect_identity(self):
        original = ad.read(self.first/'private/manifest.json')
        for key in ('source','window','span','plan','clip'):
            changed = deepcopy(original)
            if key == 'source':
                changed['source'] = 'another input'
            elif key in ('span','window'):
                changed['groups']['01'][key][0] = 0.1
            else:
                which = 'private/01/1.json' if key=='plan' else 'blind/01/B.mp4'
                changed['files'][which] = 'another check or render'
            self.assertNotEqual(ad.blank_vote(changed,'01'), self.old['01'])
        self.assertEqual(ad.blank_vote(changed,'02'), self.old['02'])


if __name__ == '__main__':
    unittest.main()
