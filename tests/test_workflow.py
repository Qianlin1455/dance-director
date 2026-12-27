"""Temporary, synthetic signals for a round-trip test. No private footage required."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
import unittest

import av
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills' / 'dance-reframe' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import full
import media_input as media
import prepare
import preview
import review

SOURCE = ROOT / 'examples' / 'source.mp4'
PLAN = ROOT / 'examples' / 'plan.json'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def chart(path, transfer=None):
    # Leave one hole in the 12 Hz grid. Use quiet seeded noise to exercise AAC payload checks.
    # The HDR encodings are test signals, not references for artistic grading.
    chain = [r'select=not(eq(n\,3))']
    fmt = 'yuv420p'
    if transfer:
        fmt = 'yuv420p10le'
        chain.extend(['format=' + fmt, 'setparams=range=limited:color_primaries=bt2020:'
                      'color_trc=' + transfer + ':colorspace=bt2020nc'])
    sp.run(['ffmpeg', '-nostdin', '-v', 'error', '-n', '-xerror', '-f', 'lavfi', '-i',
            'testsrc2=size=320x180:rate=12:duration=1', '-f', 'lavfi', '-i',
            'anoisesrc=r=48000:d=1:a=0.002:s=710', '-filter_threads', '2',
            '-vf', ','.join(chain), '-c:v', 'libx264', '-threads:v', '2', '-bf', '0',
            '-pix_fmt', fmt, '-fps_mode:v', 'passthrough', '-enc_time_base:v', '1:12000',
            '-video_track_timescale', '12000', '-movie_timescale', '48000',
            '-c:a', 'aac', '-metadata', 'title=Test temporary title', str(path)], check=True)


class InputPolicy(unittest.TestCase):
    def setUp(self):
        self.meta = media.metadata(SOURCE)
        self.v = next(s for s in self.meta['streams'] if s['codec_type'] == 'video')

    def test_sample_and_no_automatic_guess(self):
        self.assertTrue(media.classify(self.meta)[3]['direct'])
        del self.v['color_primaries']
        with self.assertRaisesRegex(ValueError, 'assume-bt709'):
            media.classify(self.meta)
        self.assertFalse(media.classify(self.meta, True)[3]['direct'])
        self.v['color_range'] = 'pc'
        with self.assertRaises(ValueError):
            media.classify(self.meta, True)

    def test_transforms_and_interlacing(self):
        self.v['side_data_list'] = [{'rotation': 90}]
        with self.assertRaisesRegex(ValueError, 'display transform'):
            media.classify(self.meta)
        self.v['side_data_list'] = []
        self.v['field_order'] = 'tt'
        with self.assertRaisesRegex(ValueError, 'Deinterlace'):
            media.classify(self.meta)
        self.v.pop('field_order')
        self.assertFalse(media.classify(self.meta)[3]['direct'])

    def test_dolby_vision_base_layer(self):
        self.v.update(pix_fmt='yuv420p10le', color_space='bt2020nc', color_primaries='bt2020',
                      color_transfer='arib-std-b67', side_data_list=[
                          dict(dv_profile=8, bl_present_flag=1, dv_bl_signal_compatibility_id=4)])
        self.assertEqual(media.classify(self.meta)[3]['kind'], 'HLG')
        with self.assertRaises(ValueError):
            media.classify(self.meta, True)
        self.v['color_transfer'] = 'smpte2084'
        with self.assertRaises(ValueError):
            media.classify(self.meta)
        self.v['side_data_list'][0]['dv_bl_signal_compatibility_id'] = 1
        self.assertEqual(media.classify(self.meta)[3]['kind'], 'PQ')
        self.v['side_data_list'][0]['dv_profile'] = 5
        with self.assertRaises(ValueError):
            media.classify(self.meta)

    def test_missing_audio_or_nonzero_time(self):
        self.v['start_pts'] = 1
        with self.assertRaises(ValueError):
            media.classify(self.meta)
        self.v['start_pts'] = 0
        self.meta['streams'] = [self.v]
        with self.assertRaisesRegex(ValueError, 'AAC'):
            media.classify(self.meta)

    def test_aac_padding_is_not_audio_loss(self):
        a = (['1/48000', 2000, '48000', 2],
             [dict(pts=0, dts=0, duration=1024, data_hash='a'),
              dict(pts=1024, dts=1024, duration=1024, data_hash='b')])
        trimmed = deepcopy(a)
        trimmed[1][1]['duration'] = 976
        self.assertTrue(full.same_audio(a, trimmed))
        for field, value in [('duration', 975), ('data_hash', 'x'), ('pts', 1025), ('dts', 1025)]:
            b = deepcopy(a)
            b[1][1][field] = value
            self.assertFalse(full.same_audio(a, b), field)
        b = deepcopy(a)
        b[0][1] -= 1
        self.assertFalse(full.same_audio(a, b))


class MediaRoundTrip(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='Dance Director ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def assert_preserved(self, source, output):
        before, after = full.inspect(source, preparing=True, assume_bt709=False), full.inspect(output)
        self.assertEqual(before[1], after[1])
        self.assertTrue(full.same_audio(before[4], after[4]))
        np.testing.assert_array_equal(before[2], after[2])
        for key in ('time_base', 'duration_ts'):
            self.assertEqual(before[0][key], after[0][key])
        self.assertEqual([p['duration'] for p in after[3]],
                         np.diff(before[2], append=before[0]['duration_ts']).tolist())

    def test_hdr_conversion_vfr_and_render(self):
        caps = sp.check_output(['ffmpeg', '-hide_banner', '-filters'], text=True, errors='replace')
        enc = sp.check_output(['ffmpeg', '-hide_banner', '-h', 'encoder=libx264'],
                              text=True, errors='replace')
        if not all(x in caps.split() for x in ('tonemap', 'zscale')) or 'yuv420p10le' not in enc:
            self.skipTest('Synthetic HDR test needs 10-bit libx264, zscale and tonemap in FFmpeg')
        lumas = []
        for kind, transfer in [('HLG', 'arib-std-b67'), ('PQ', 'smpte2084')]:
            with self.subTest(kind=kind):
                src, dest = self.root / (kind + '.mp4'), self.root / ('准备 ' + kind)
                chart(src, transfer)
                digest = hashlib.sha256(src.read_bytes()).digest()
                self.assertEqual(media.report(src)['kind'], kind)
                with self.assertRaisesRegex(ValueError, 'prepare'):
                    full.inspect(src)
                result = prepare.prepare(src, dest, width=160)
                self.assertEqual(hashlib.sha256(src.read_bytes()).digest(), digest)
                self.assertEqual(result['frames'], 11)
                self.assertEqual(result['output']['size'], [160, 90])
                sdr = dest / 'source.mp4'
                self.assert_preserved(src, sdr)
                self.assertEqual(set(np.diff(full.inspect(sdr)[2])), {1000, 2000})
                with av.open(str(sdr)) as f:
                    self.assertNotIn('title', f.metadata)
                    luma = next(f.decode(video=0)).to_ndarray(format='gray')
                    self.assertGreater(np.ptp(luma), 80)
                    lumas.append(luma)
                full.render(sdr, dest / 'plan.json', dest / 'render')
                self.assert_preserved(src, dest / 'render' / '运镜.mp4')
        if len(lumas) == 2:
            self.assertGreater(np.mean(np.abs(lumas[0].astype(float) - lumas[1])), 1)

    def test_confirmed_missing_tags(self):
        src, dest = self.root / 'untagged.mp4', self.root / 'prepared'
        chart(src)
        with self.assertRaisesRegex(ValueError, 'assume-bt709'):
            prepare.prepare(src, dest)
        self.assertFalse(dest.exists())
        result = prepare.prepare(src, dest, assume_bt709=True)
        self.assertTrue(result['output']['direct'])
        self.assertEqual(result['output']['kind'], 'SDR')
        self.assertTrue(full.same_audio(full.inspect(src, preparing=True, assume_bt709=True)[4],
                                        full.inspect(dest / 'source.mp4')[4]))
        check = sp.run([sys.executable, '-B', str(SCRIPTS / 'review.py'), str(src),
                        str(dest / 'plan.json'), str(self.root / 'check'), '--for-render'],
                       capture_output=True)
        self.assertEqual(check.returncode, 2)
        self.assertIn(b'assume-bt709', check.stderr)

    def test_preview_example_and_wrong_plan(self):
        dest = self.root / 'sample'
        with self.assertRaisesRegex(ValueError, 'numeric fps.*source_pts.*render'):
            preview.render(SOURCE, PLAN, dest)
        self.assertFalse(dest.exists())
        receipt = preview.render(SOURCE, ROOT/'examples'/'short.json', dest)
        self.assertEqual(receipt['frames'], 60)
        self.assertEqual(receipt['video_end_seconds'], 2.5)

    def test_short_reference_matches_the_render(self):
        dest = self.root / 'short'
        p = dict(size=[960, 540], fps=24, start=1, duration=1,
                 keys=[[0, 1, 480, 540], [1, 1.4, 480, 500]])
        plan = self.root / 'short.json'
        plan.write_text(json.dumps(p), encoding='utf-8')
        preview.render(SOURCE, plan, dest)
        receipt = read(dest/'verification.json')
        self.assertEqual(receipt['frames'], 24)
        self.assertTrue(receipt['full_decode'])
        self.assertGreater(receipt['audio_packets'], 0)
        versions = [full.inspect(dest / name) for name in ('原幅.mp4', '运镜.mp4')]
        self.assertEqual(len(versions[0][2]), 24)
        np.testing.assert_array_equal(versions[0][2], versions[1][2])
        self.assertTrue(full.same_audio(versions[0][4], versions[1][4]))
        with self.assertRaisesRegex(ValueError, 'frame count'):
            preview.verify_pair(dest/'运镜.mp4', SOURCE, p['size'], 24, 24, True)

    def test_preview_no_audio_and_fractional_second(self):
        silent = self.root/'silent.mp4'
        sp.run(['ffmpeg','-nostdin','-v','error','-i',str(SOURCE),'-map','0:v:0',
                '-c','copy',str(silent)], check=True)
        p = dict(size=[960,540], fps=24, start=0.5, duration=13/24,
                 keys=[[0,1,480,540],[13/24,1,480,540]])
        plan = self.root/'take.json'
        plan.write_text(json.dumps(p), encoding='utf-8')
        for i, src in enumerate((silent, SOURCE)):
            dest = self.root/f'take{i}'
            report = preview.render(src, plan, dest)
            self.assertEqual(report['frames'],13)
            self.assertEqual(report['audio_packets']>0, bool(i))
        with self.assertRaisesRegex(ValueError,'stream count'):
            preview.verify_pair(self.root/'take1/运镜.mp4', self.root/'take0/原幅.mp4',
                                p['size'],13,24,True)

    def test_avoid_upscaling_and_output_collision(self):
        with self.assertRaises(FileExistsError):
            prepare.prepare(SOURCE, self.root)
        with self.assertRaisesRegex(ValueError, 'width'):
            prepare.prepare(SOURCE, self.root / 'unused', width=1920)
        self.assertFalse((self.root / 'unused').exists())

    def test_all_example_intervals_and_negative_control(self):
        plan = read(PLAN)
        times, pts, _ = review.clock(SOURCE, plan)
        boxes = review.evaluate(plan, times)
        checks = review.examine(plan, times, boxes, pts, None)
        self.assertEqual(len(times), 288)
        self.assertEqual(len(checks), 10)
        self.assertTrue(all(not c['issues'] and c['frames_checked'] > 0 for c in checks))
        self.assertEqual(sum(c['frames_checked'] for c in checks), len(times))
        plan['checks'] = [dict(t=0, until=12, rect=[0, 0, 960, 540], label='Full width')]
        self.assertGreater(review.examine(plan, times, boxes, pts, None)[0]['frames_failed'], 0)
        with self.assertRaises(ValueError):
            review.protect(plan, times, boxes, pts)


if __name__ == '__main__':
    unittest.main()
