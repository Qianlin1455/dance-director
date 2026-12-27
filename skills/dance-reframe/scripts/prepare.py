"""Prepare a decision copy in SDR without changing the source, display clock or AAC payload."""
import argparse
from fractions import Fraction
import json
import math
from pathlib import Path
import subprocess as sp
from tempfile import TemporaryDirectory

import av
import numpy as np

import full
from media_input import report


def filters(info, width, height):
    # An unknown stream flag alone is not enough to assume a progressive source.
    # If select discards an interlaced frame, the packet-count check below fails.
    chain = [r'select=eq(interlace_type\,PROGRESSIVE)']
    if info['kind'] in ('HLG', 'PQ'):
        # Convert the explicitly tagged base layer to linear RGB, then tone map.
        # This preview look assumes a 1,000-nit peak and 140-nit nominal luminance.
        chain.extend([f'zscale=w={width}:h={height}:f=lanczos:t=linear:npl=140',
                      'format=gbrpf32le', 'zscale=p=bt709',
                      'tonemap=tonemap=reinhard:param=0.48:desat=0:peak=7.142857',
                      'zscale=t=bt709:m=bt709:r=limited:d=ordered'])
    elif [width, height] != info['size']:
        chain.append(f'scale={width}:{height}:flags=lanczos:in_range=tv:out_range=tv')
    chain.append('format=yuv420p')
    chain.append('setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709')
    return ','.join(chain)


def prepare(src, dest, width=None, assume_bt709=False):
    if dest.exists():
        raise FileExistsError('Choose a new output directory')
    src = src.resolve(strict=True)
    info = report(src, assume_bt709)
    v, sar, pts, _, sound = full.inspect(src, preparing=True, assume_bt709=assume_bt709)
    w, h = info['size']
    width = w if width is None else width
    height, rem = divmod(width * h, w)
    if rem or width < 2 or height < 2 or width > w or width % 2 or height % 2:
        raise ValueError('Choose an even width giving the exact source aspect ratio and even height. '
                         'Omit --width to retain the original resolution.')
    if info['kind'] != 'SDR':
        capabilities = sp.check_output(['ffmpeg', '-hide_banner', '-filters'], text=True, errors='replace')
        if not all(name in capabilities.split() for name in ('zscale', 'tonemap')):
            raise ValueError('HDR preparation requires FFmpeg with zscale and tonemap filters')
    video_clock = Fraction(v['time_base'])
    hz = video_clock.denominator
    durations = np.diff(pts, append=v['duration_ts'])
    by_pts = dict(zip(pts.tolist(), durations.tolist()))
    spec = filters(info, width, height)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        encoded, ready = Path(tmp)/'silent.mp4', Path(tmp)/'source.mp4'
        # No GPU required. Disable auto rotation and strip source metadata.
        sp.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-n', '-noautorotate',
                '-i', str(src), '-map', '0:v:0', '-an', '-map_metadata', '-1',
                '-map_chapters', '-1', '-filter_threads', '6', '-vf', spec,
                '-fps_mode:v', 'passthrough', '-enc_time_base:v', f'1:{hz}',
                '-c:v', 'libx264', '-threads:v', '6', '-crf', '15', '-preset', 'veryfast',
                '-bf', '0', '-color_primaries', 'bt709', '-colorspace', 'bt709',
                '-color_trc', 'bt709', '-color_range', 'tv',
                '-video_track_timescale', str(hz), '-movie_timescale', str(hz),
                str(encoded)], check=True)
        full.mux(encoded, src, ready, video_clock, by_pts, sound)
        out, actual_sar, ticks, packets, actual_audio = full.inspect(ready)
        if (actual_sar != sar or (out['width'], out['height']) != (width, height)
                or out['time_base'] != v['time_base'] or out['duration_ts'] != v['duration_ts']
                or not np.array_equal(pts, ticks)
                or not np.array_equal(durations, [p['duration'] for p in packets])):
            raise ValueError('Changed source timing, dimensions or sample aspect ratio')
        if not full.same_audio(sound, actual_audio):
            raise ValueError('Changed AAC payload, timing or playback endpoint')
        full.verify_decode(ready, hz)
        duration = info['video_seconds']
        plan = dict(size=[width, height], start=0, duration=duration, fps='source_pts',
                    keys=[[t, 1, width/2, height] for t in (0, duration)])
        details = dict(input=info, output=report(ready), filters=spec, frames=len(ticks),
                       video_end_ticks=out['duration_ts'], last_frame_ticks=int(durations[-1]),
                       aac_packets=len(sound[1]), audio_end_ticks=sound[0][1], audio_clock=sound[0][0],
                       verified=['pts', 'video_end', 'display_durations', 'sar', 'aac_bytes',
                                 'aac_timestamps', 'audio_end', 'decode'])
        dest.mkdir(exist_ok=False)
        for name, obj in [('plan.json', plan), ('report.json', details)]:
            (dest/name).write_text(json.dumps(obj, indent=2, allow_nan=False)+'\n', encoding='utf-8')
        ready.rename(dest/'source.mp4')
    print(f"{info['kind']} -> limited BT.709 SDR {width}x{height}. "
          f"{len(pts)} frames and {len(sound[1])} AAC packets verified.")
    print('source.mp4 is the working copy. plan.json starts at full frame. Design the shots before rendering.')
    return details


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path, help='New folder for source.mp4, report.json and plan.json')
    parser.add_argument('--width', type=int, help='Exact even working width, no upscaling')
    parser.add_argument('--assume-bt709', action='store_true',
                        help='Only for known limited BT.709 8-bit SDR with missing tags')
    args = parser.parse_args()
    try:
        prepare(args.source, args.output, args.width, args.assume_bt709)
    except (OSError, ValueError, sp.CalledProcessError) as exc:
        parser.exit(2, f'Preparation failed: {exc}\n')

