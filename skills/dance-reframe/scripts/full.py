"""Render a full source_pts plan to a NEW directory. Requires Python 3.10+,
PyAV with libx264, NumPy, SciPy, OpenCV, ffmpeg and ffprobe.

One zero-origin progressive 8-bit limited BT.709 yuv420p track and one
zero-origin AAC track in MP4. No display transforms. Missing SAR means 1:1.
Use duration_ts * time_base of VIDEO for duration and final key, in seconds.
Coordinates are coded pixels, including for non-square SAR. No audio trimming.
"""
import argparse
import csv
import json
import math
import subprocess as sp
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

import av
import cv2
import numpy as np
from scipy.interpolate import PchipInterpolator

import roll


from media_input import classify, metadata, probe


def inspect(path, *, preparing=False, assume_bt709=False):
    v, a, sar, info = classify(metadata(path), assume_bt709)
    if not preparing and not info['direct']:
        raise ValueError('Run prepare.py before rendering: ' + ' '.join(info['notes']))
    packets = probe(path, '-select_streams', 'v:0', '-show_entries', 'packet=pts,duration')['packets']
    if not packets or any('pts' not in packet for packet in packets):
        raise ValueError('Missing display timestamps')
    packets.sort(key=lambda x: x['pts'])
    pts = np.array([p['pts'] for p in packets], dtype=np.int64)
    if (not len(pts) or pts[0] != 0 or pts[-1] >= v['duration_ts']
            or (np.diff(pts) <= 0).any() or len(pts) != int(v.get('nb_frames', len(pts)))):
        raise ValueError('Invalid video packet count, PTS or endpoint')
    audio = probe(path, '-select_streams', 'a:0', '-show_data_hash', 'sha256',
                  '-show_entries', 'packet=pts,dts,duration,data_hash:packet_side_data')['packets']
    if not audio or any(not p.get('data_hash') or p.get('duration', 0) <= 0
                        or 'pts' not in p or 'dts' not in p for p in audio):
        raise ValueError('Missing AAC packet data or timing')
    audio_info = [a[k] for k in ('time_base', 'duration_ts', 'sample_rate', 'channels')]
    return v, sar, pts, packets, (audio_info, audio)


def trajectory(plan, v, pts):
    w, h = v['width'], v['height']
    hz = Fraction(v['time_base']).denominator
    seconds = v['duration_ts'] / hz
    if (plan['size'] != [w, h] or plan['fps'] != 'source_pts' or plan['start'] != 0
            or not math.isclose(plan['duration'], seconds, rel_tol=0, abs_tol=1e-9)):
        raise ValueError(f'Need size [{w}, {h}], fps source_pts, start 0, duration {seconds}')
    roll.aspect(plan, v)
    if 'roll' in plan:
        from review import evaluate
        boxes = evaluate(plan, pts / hz)
        return (boxes[:, 2] - boxes[:, 0]) / w, boxes
    keys = np.array(plan['keys'], dtype=float)
    if (keys.ndim != 2 or keys.shape[1] != 4 or len(keys) < 2 or not np.isfinite(keys).all()
            or keys[0, 0] != 0 or abs(keys[-1, 0] - seconds) > 1e-9
            or (np.diff(keys[:, 0]) <= 0).any() or (keys[:, 1] < 1).any()):
        raise ValueError('Need increasing [seconds, zoom >= 1, cx, bottom] keys covering the video')
    keys[:, 1] = 1 / keys[:, 1]
    lens = PchipInterpolator(keys[:, 0], keys[:, 1:], extrapolate=False)
    for times in (keys[:, 0], pts / hz):
        scale, cx, bottom = lens(times).T
        boxes = np.column_stack((cx - w*scale/2, bottom - h*scale, cx + w*scale/2, bottom))
        invalid = (~np.isfinite(boxes) | (boxes < -1e-5)
                   | (boxes > np.array([w, h, w, h]) + 1e-5)).any(axis=1)
        if invalid.any():
            i = np.flatnonzero(invalid)[0]
            raise ValueError(f'Out of bounds at {times[i]:.7f}s: {boxes[i]}')
    return scale, boxes


def crop(frame, scale, x, y, angle=0., sar=1.):
    result = av.VideoFrame(frame.width, frame.height, 'yuv420p')
    for src, dst, d in zip(frame.planes, result.planes, (1, 2, 2)):
        data = np.frombuffer(src, np.uint8).reshape(src.height, src.line_size)[:, :src.width]
        out = np.frombuffer(dst, np.uint8).reshape(dst.height, dst.line_size)[:, :dst.width]
        offset = (scale - 1) / 2
        if angle:
            box = [x/d, y/d, x/d+scale*dst.width, y/d+scale*dst.height]
            matrix = roll.inverse(box, dst.width, dst.height, angle, float(sar))
        else:
            matrix = np.array([[scale, 0, x/d + offset], [0, scale, y/d + offset]])
        cv2.warpAffine(data, matrix, (dst.width, dst.height), dst=out,
                       flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
    return result


def mux(encoded, src, dest, video_clock, durations, sound):
    """Set the last video delta and the final playable AAC sample explicitly."""
    audio_clock = Fraction(sound[0][0])
    end = sound[0][1]
    hz = video_clock.denominator
    movie = math.lcm(hz, audio_clock.denominator)
    if movie > 2147483647:
        raise ValueError('Combined time base is too large for MP4')
    options = dict(video_track_timescale=str(hz), movie_timescale=str(movie), movflags='+faststart')
    with (av.open(str(encoded)) as video, av.open(str(src)) as source,
          av.open(str(dest), 'w', options=options) as out):
        vs, au = video.streams.video[0], source.streams.audio[0]
        ov = out.add_stream_from_template(vs)
        oa = out.add_stream_from_template(au)
        ov.time_base, oa.time_base = video_clock, audio_clock
        vread = (p for p in video.demux(vs) if p.dts is not None)
        aread = (p for p in source.demux(au) if p.dts is not None)
        x, y = next(vread, None), next(aread, None)
        index = 0
        while x is not None or y is not None:
            if x is not None and (y is None or x.dts * video_clock <= y.dts * audio_clock):
                if (x.pts != x.dts or x.time_base != video_clock or x.pts not in durations):
                    raise ValueError('The SDR encoder changed the video time base or display order')
                x.duration = durations[x.pts]
                x.stream = ov
                out.mux(x)
                x = next(vread, None)
                index += 1
            else:
                if y.time_base != audio_clock or y.pts is None or y.pts >= end:
                    raise ValueError('Unsupported AAC timing or padding beyond the edit list')
                y.duration = min(y.duration, end - y.pts)
                if y.duration <= 0:
                    raise ValueError('Invalid AAC duration')
                y.stream = oa
                out.mux(y)
                y = next(aread, None)
        if index != len(durations):
            raise ValueError('Missing video frames. Verify progressive scan and presentation timestamps.')


def same_audio(expected, actual):
    """An edit list can trim padding at the end of a complete compressed packet."""
    if expected[0] != actual[0] or len(expected[1]) != len(actual[1]):
        return False
    end = expected[0][1]
    for _, packets in (expected, actual):
        tail = packets[-1]
        if not tail['pts'] < end <= tail['pts'] + tail['duration']:
            return False
    for i, (a, b) in enumerate(zip(expected[1], actual[1])):
        if i == len(expected[1]) - 1:
            a = dict(a, duration=min(a['duration'], end - a['pts']))
            b = dict(b, duration=min(b['duration'], end - b['pts']))
        if a != b:
            return False
    return True


def verify_decode(movie, hz):
    # The null muxer can round distinct VFR frames to the same nominal tick.
    sp.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(movie),
            '-map', '0:v:0', '-map', '0:a:0', '-enc_time_base:v', f'1:{hz}',
            '-f', 'null', '-'], check=True)


def render(src, plan, dest):
    if dest.exists():
        raise FileExistsError('Choose a new output directory')
    v, sar, pts, _, sound = inspect(src)
    config = json.loads(plan.read_text(encoding='utf-8-sig'))
    scale, boxes = trajectory(config, v, pts)
    clock = Fraction(v['time_base'])
    hz = clock.denominator
    angles = roll.degrees(config, pts / hz)
    if config.get('checks'):
        from review import protect
        protect(config, pts / hz, boxes, pts / hz)
    durations = np.diff(pts, append=v['duration_ts'])
    by_pts = dict(zip(pts.tolist(), durations.tolist()))
    movie_hz = math.lcm(hz, Fraction(sound[0][0]).denominator)
    if movie_hz > 2147483647:
        raise ValueError('Combined movie clock too large for MP4')
    cv2.setNumThreads(6)
    dest.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(dir=dest) as tmp:
        video, log, movie = (Path(tmp) / name for name in ('video.mp4', '轨迹.csv', '运镜.mp4'))
        options = {'video_track_timescale': str(hz), 'movie_timescale': str(movie_hz)}
        with (av.open(str(src)) as inp, av.open(str(video), 'w', options=options) as out,
              log.open('x', encoding='utf-8', newline='') as fh):
            inp.streams.video[0].codec_context.thread_count = 4
            stream = out.add_stream('libx264', rate=Fraction(v['r_frame_rate']))
            ctx = stream.codec_context
            ctx.width, ctx.height, ctx.pix_fmt = v['width'], v['height'], 'yuv420p'
            stream.time_base = ctx.time_base = clock
            ctx.sample_aspect_ratio = sar
            ctx.color_range = ctx.colorspace = ctx.color_primaries = ctx.color_trc = 1
            ctx.thread_count = 6
            # No reordering: MP4 decode deltas equal actual display durations, including the tail.
            ctx.options = {'crf': '15', 'preset': 'veryfast', 'x264-params': 'bframes=0:aq-mode=3'}

            def emit(frame):
                for packet in stream.encode(frame):
                    if packet.time_base != clock or packet.pts != packet.dts:
                        raise ValueError('Unexpected encoder clock or reordering')
                    packet.duration = by_pts[packet.pts]
                    out.mux(packet)

            writer = csv.writer(fh)
            writer.writerow(['frame', f'pts_{hz}', 'time', 'zoom', 'left', 'top', 'right', 'bottom']
                            + (['roll_cw_deg'] if config.get('roll') else []))
            for i, (frame, t) in enumerate(zip(inp.decode(video=0), pts, strict=True)):
                if (frame.pts != t or frame.time_base != clock or frame.format.name != 'yuv420p'
                        or frame.width != ctx.width or frame.height != ctx.height or frame.is_corrupt):
                    raise ValueError(f'Source timing, format or decode error at frame {i}')
                result = crop(frame, scale[i], *boxes[i, :2], angles[i], sar)
                result.pts, result.duration, result.time_base = int(t), int(durations[i]), clock
                emit(result)
                writer.writerow([i, t, round(t/hz, 7), round(1/scale[i], 7), *boxes[i].round(4)]
                                + ([round(float(angles[i]), 7)] if config.get('roll') else []))
                if i % 1000 == 0:
                    print(f'{i}/{len(pts)}', flush=True)
            emit(None)

        tail = sound[1][-1]
        if (tail['pts'] + tail['duration'] > sound[0][1]
                or len(sound[1]) > 1 and tail['duration'] < sound[1][-2]['duration']):
            # A stream-copy command can extend the source edit list by AAC padding.
            mux(video, src, movie, clock, by_pts, sound)
        else:
            ff = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-n']
            dar = Fraction(v['width'], v['height']) * sar
            sp.run(ff + ['-i', str(video), '-i', str(src), '-map', '0:v:0', '-map', '1:a:0',
                         '-map_metadata', '-1', '-map_chapters', '-1', '-c', 'copy', '-aspect', f'{dar.numerator}:{dar.denominator}',
                         '-video_track_timescale', str(hz), '-movie_timescale', str(movie_hz),
                         '-movflags', '+faststart', str(movie)], check=True)
        check, ratio, actual, packets, copied = inspect(movie)
        if (ratio != sar or any(check[k] != v[k] for k in ('width', 'height', 'time_base', 'duration_ts'))
                or not np.array_equal(actual, pts)
                or not np.array_equal([p.get('duration') for p in packets], durations)):
            raise ValueError('Output dimensions, SAR, frame PTS or durations changed')
        if not same_audio(sound, copied):
            raise ValueError('AAC timing, metadata or packet content changed')
        verify_decode(movie, hz)
        log.rename(dest / log.name)
        movie.rename(dest / movie.name)
        print(f'OK {len(pts)} frames, clock {clock}, end {v["duration_ts"]}, '
              f'SAR {sar}, {len(sound[1])} matching AAC packets, full decode passed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'plan', 'destination'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    render(args.source.resolve(strict=True), args.plan.resolve(strict=True), args.destination.resolve())
