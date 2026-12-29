"""Make anonymous, real-time local comparison clips from source_pts plans."""
import argparse
import hashlib
import json
import math
import random
import string
import subprocess as sp
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

import av
import cv2
import numpy as np

import full
import review
import roll


FF = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-n']


def evaluate(plan, v, pts, window):
    """Validate on the original plan clock, then slice. Never refit cropped keys."""
    w, h = v['width'], v['height']
    hz = Fraction(v['time_base']).denominator
    start, end = plan['start'], plan['start'] + plan['duration']
    review.require(plan['fps'] == 'source_pts' and plan['size'] == [w, h],
                   'Use source_pts plans at coded source dimensions')
    review.require(0 <= start <= window[0] < window[1] <= end + 1e-9
                   and end <= v['duration_ts'] / hz + 1e-9,
                   'All plans must cover the same source window')
    seconds = pts / hz
    i, j = np.searchsorted(seconds, [start, end - 1e-10])
    a, b = np.searchsorted(seconds, [window[0], window[1] - 1e-10])
    review.require(i <= a and a + 2 <= b <= j, 'Need two or more frames per comparison')
    times = seconds[i:j] - start
    roll.aspect(plan, v)
    boxes = review.evaluate(plan, times)
    review.protect(plan, times, boxes, seconds[i:j])
    return int(a), int(b), boxes[a-i:b-i]


def encode(src, video, v, sar, ticks, boxes, options, angles=None):
    """Seek to a preceding keyframe and preserve every selected presentation interval."""
    clock = Fraction(v['time_base'])
    durations = dict(zip((ticks[:-1] - ticks[0]).tolist(), np.diff(ticks).tolist()))
    with av.open(str(src)) as inp, av.open(str(video), 'w', options=options) as out:
        source = inp.streams.video[0]
        source.codec_context.thread_count = 4
        inp.seek(int(ticks[0]), stream=source, backward=True)
        stream = out.add_stream('libx264', rate=Fraction(v['r_frame_rate']))
        ctx = stream.codec_context
        ctx.width, ctx.height, ctx.pix_fmt = v['width'], v['height'], 'yuv420p'
        stream.time_base = ctx.time_base = clock
        ctx.sample_aspect_ratio = sar
        ctx.color_range = ctx.colorspace = ctx.color_primaries = ctx.color_trc = 1
        ctx.thread_count = 4
        ctx.options = {'crf': '15', 'preset': 'veryfast', 'x264-params': 'bframes=0:aq-mode=3'}

        def emit(frame):
            for packet in stream.encode(frame):
                review.require(packet.time_base == clock and packet.pts == packet.dts,
                               'Encoder changed timestamps')
                packet.duration = durations[packet.pts]
                out.mux(packet)

        index = 0
        for frame in inp.decode(video=0):
            if frame.pts < ticks[0]:
                continue
            review.require(frame.pts == ticks[index] and frame.time_base == clock
                           and frame.format.name == 'yuv420p' and not frame.is_corrupt
                           and (frame.width, frame.height) == (ctx.width, ctx.height),
                           'Source frame mismatch or decode failure')
            x, y, right, _ = boxes[index]
            angle = angles[index] if angles is not None else 0.
            result = full.crop(frame, (right - x) / ctx.width, x, y, angle, sar)
            result.pts, result.time_base = int(frame.pts - ticks[0]), clock
            result.duration = durations[result.pts]
            emit(result)
            index += 1
            if index == len(boxes):
                break
        review.require(index == len(boxes), 'Source ended early')
        emit(None)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sample_rate(sound):
    info, packets = sound
    rate = int(info[2])
    # atrim counts decoded samples, so reject clocks with gaps or overlaps.
    review.require(Fraction(info[0]) * rate == 1 and packets[0]['pts'] <= 0
                   and all(p['pts'] + p['duration'] == q['pts']
                           for p, q in zip(packets, packets[1:]))
                   # Last packet can include padding after the MP4 edit-list end.
                   and packets[-1]['pts'] < info[1] <= packets[-1]['pts'] + packets[-1]['duration'],
                   'Need a continuous AAC sample clock')
    return rate


def compare(src, dest, plans, window, reference=False):
    review.require(len(plans) == 1 if reference else 2 <= len(plans) <= 26,
                   'Use 2–26 plans, or --reference for one')
    if dest.exists():
        raise FileExistsError('Choose a new destination')
    v, sar, pts, _, sound = full.inspect(src)
    hz = Fraction(v['time_base']).denominator
    rate = sample_rate(sound)
    movie_hz = math.lcm(hz, rate)
    review.require(movie_hz <= 2147483647, 'Combined movie clock too large')
    variants, protections = [], set()
    for path in plans:
        raw = path.read_bytes()
        plan = json.loads(raw.decode('utf-8-sig'))
        a, b, boxes = evaluate(plan, v, pts, window)
        times = pts[a:b]/hz - plan['start']
        signature = roll.signature(plan, times, boxes)
        review.require(not any(np.allclose(signature, old[2], atol=1e-6, rtol=0) for old in variants),
                       'Duplicate trajectory in requested window')
        checks = plan.get('checks', [])
        protections.add(json.dumps([plan['start'], checks], sort_keys=True))
        if not checks:
            print('Warning: unmarked plan. Review composition and coverage manually.')
        variants.append((boxes, dict(plan=str(path.resolve()), sha256=digest(raw),
                                     checks=len(checks)), signature, roll.degrees(plan, times)))
    if len(protections) > 1:
        print('Warning: plans differ in origin or checks. Verify shared protection manually.')
    random.SystemRandom().shuffle(variants)
    ticks = np.append(pts[a:b], pts[b] if b < len(pts) else v['duration_ts'])
    lo, hi = (round(Fraction(int(t), hz) * rate) for t in ticks[[0, -1]])
    review.require(0 <= lo < hi <= Fraction(sound[0][0]) * sound[0][1] * rate,
                   'Source audio does not cover the whole selected interval')
    options = dict(video_track_timescale=str(hz), movie_timescale=str(movie_hz))
    dar = Fraction(v['width'], v['height']) * sar
    cv2.setNumThreads(4)
    dest.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(dir=dest) as tmp:
        root = Path(tmp)
        public, private = root / '看片', root / '揭晓'
        public.mkdir()
        private.mkdir()
        audio = root / 'audio.m4a'
        # Trim once on the zero-origin sample clock. Reuse exactly these packets.
        sp.run(FF + ['-i', str(src), '-map', '0:a:0', '-map_metadata', '-1', '-map_chapters', '-1', '-af',
                    f'atrim=start_sample={lo}:end_sample={hi},asettb=1/{rate},asetpts=N',
                    '-c:a', 'aac', '-b:a', '192k', '-movie_timescale', str(movie_hz),
                    str(audio)], check=True)
        mapping = {}
        baseline = None
        for label, (boxes, info, _, angles) in zip(string.ascii_uppercase, variants):
            mapping[label] = info
            video, movie = root / f'{label}.mp4', public / f'{label}.mp4'
            encode(src, video, v, sar, ticks, boxes, options, angles)
            sp.run(FF + ['-i', str(video), '-i', str(audio), '-map', '0:v:0', '-map', '1:a:0',
                        '-map_metadata', '-1', '-c', 'copy', '-aspect', f'{dar.numerator}:{dar.denominator}',
                        '-video_track_timescale', str(hz), '-movie_timescale', str(movie_hz),
                        '-movflags', '+faststart', str(movie)], check=True)
            stream, ratio, actual, packets, copied = full.inspect(movie)
            review.require(all(stream[k] == v[k] for k in ('width', 'height', 'time_base'))
                           and ratio == sar and stream['duration_ts'] == ticks[-1] - ticks[0]
                           and np.array_equal(actual, ticks[:-1] - ticks[0])
                           and np.array_equal([p['duration'] for p in packets], np.diff(ticks)),
                           'Video timing, SAR or size changed')
            if baseline is None:
                baseline = copied
            review.require(copied == baseline and copied[0][2:] == sound[0][2:]
                           and Fraction(copied[0][0]) * copied[0][1] * rate == hi - lo,
                           'AAC clock, duration, sample rate, channels or packets changed')
            full.verify_decode(movie, hz)
        report = dict(source=str(src.resolve()), requested_window=window,
                      first_frame=a, end_frame_exclusive=b, frames=b-a, clock_hz=hz,
                      first_pts=int(ticks[0]), end_pts_exclusive=int(ticks[-1]),
                      sample_rate=rate, start_sample=lo, end_sample_exclusive=hi,
                      aac_packets=len(baseline[1]), aac_manifest_sha256=digest(json.dumps(baseline).encode()),
                      verified=['pts', 'durations', 'size', 'sar', 'aac', 'decode'],
                      same_origin_and_checks=len(protections) == 1,
                      playback_review='pending', mapping=mapping)
        (private / '核对.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        header = '代号,观看者,播放条件与倍速,听到原声,第一眼跟谁,发力与制动,何时交给谁,主体手脚与关键动作,画边与舒适度,保留或否决及理由'
        (public / '复审.csv').write_text(header + '\n' + ''.join(k + ','*9 + '\n' for k in mapping),
                                        encoding='utf-8-sig')
        private.rename(dest / private.name)
        public.rename(dest / public.name)
        print(f'OK {len(mapping)} clips, {b-a} frames each, {hi-lo} samples each. Playback review pending.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('plans', type=Path, nargs='+')
    parser.add_argument('--window', type=float, nargs=2, required=True, metavar=('SOURCE_START', 'SOURCE_END'))
    parser.add_argument('--reference', action='store_true', help='Single reference, no blind comparison')
    args = parser.parse_args()
    compare(args.source, args.destination, args.plans, args.window, args.reference)
