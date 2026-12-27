"""Classify a local MP4 for planning, direct rendering or SDR preparation."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import subprocess as sp


TAG_NAMES = ('color_range', 'color_space', 'color_transfer', 'color_primaries')
SDR = ('tv', 'bt709', 'bt709', 'bt709')
TRANSFERS = {'arib-std-b67': 'HLG', 'smpte2084': 'PQ'}


def probe(path, *args):
    # Do not pass a user-supplied URI or a leading "-" to ffprobe.
    path = Path(path).resolve(strict=True)
    return json.loads(sp.check_output(['ffprobe', '-v', 'error', '-of', 'json',
                                      *args, str(path)]))


def metadata(path):
    return probe(path, '-show_streams', '-show_entries', 'format=format_name')


def classify(meta, assume_bt709=False):
    videos, audios = ([s for s in meta['streams'] if s['codec_type'] == kind]
                      for kind in ('video', 'audio'))
    if ('mp4' not in meta['format']['format_name'].split(',') or len(videos) != 1
            or len(audios) != 1 or audios[0]['codec_name'] != 'aac'):
        raise ValueError('Expected one video and one AAC stream in MP4')
    v, a = videos[0], audios[0]
    if any(s.get('start_pts') != 0 or s.get('duration_ts', 0) <= 0
           or Fraction(s['time_base']).numerator != 1 for s in (v, a)):
        raise ValueError('Expected zero starts, positive durations and 1/N clocks')
    sides = v.get('side_data_list', [])
    if float(v.get('tags', {}).get('rotate', 0)) or any(
            'displaymatrix' in d or d.get('rotation') for d in sides):
        raise ValueError('Apply the display transform before planning. Do not discard rotation tags.')
    if v['width'] % 2 or v['height'] % 2:
        raise ValueError('Need even coded dimensions')
    fields = v.get('field_order')
    if fields not in ('progressive', None, 'unknown'):
        raise ValueError('Deinterlace before preparing a working copy')
    sar = Fraction(v.get('sample_aspect_ratio', '1:1').replace(':', '/'))
    if sar <= 0 or max(sar.numerator, sar.denominator) > 65535:
        raise ValueError('Unsupported H.264 sample aspect ratio')
    dv = [d for d in sides if 'dv_profile' in d or 'DOVI' in d.get('side_data_type', '')]
    tags = tuple(v.get(name) for name in TAG_NAMES)
    missing = [k for k, t in zip(TAG_NAMES, tags) if t in (None, 'unknown', 'unspecified')]
    note = []
    fmt = v['pix_fmt']
    if fmt == 'yuv420p' and not dv and all(t == expected or name in missing
            for name, t, expected in zip(TAG_NAMES, tags, SDR)):
        if missing:
            if not assume_bt709:
                raise ValueError('Missing ' + ', '.join(missing) + '. Verify the source. Only for '
                                 'confirmed limited BT.709 SDR use prepare --assume-bt709.')
            note.append('Confirmed missing limited BT.709 fields: ' + ', '.join(missing))
        kind = 'SDR'
    elif (fmt == 'yuv420p10le' and tags[0:2] == ('tv', 'bt2020nc')
          and tags[3] == 'bt2020' and tags[2] in TRANSFERS):
        if assume_bt709:
            raise ValueError('Never use --assume-bt709 on HDR footage')
        kind = TRANSFERS[tags[2]]
        if dv:
            if len(dv) != 1 or dv[0].get('dv_profile') != 8 or not dv[0].get('bl_present_flag') or (
                    dv[0].get('dv_bl_signal_compatibility_id') != {'HLG': 4, 'PQ': 1}[kind]):
                raise ValueError('No supported Dolby Vision compatible base layer')
            note.append('Using the compatible base layer only. No Dolby Vision dynamic metadata.')
        note.append('Convert 10-bit ' + kind + ' to 8-bit limited BT.709 SDR.')
    else:
        raise ValueError(f'Unsupported color encoding {fmt}, {tags}. Expected limited 8-bit '
                         'BT.709 SDR or 10-bit BT.2020 non-constant HLG/PQ. Verify all color tags.')
    if fields != 'progressive':
        note.append('Field order unspecified. Preparation checks for interlaced frames.')
    return v, a, sar, dict(kind=kind, direct=(kind == 'SDR' and not missing and fields == 'progressive'),
                           color=dict(zip(TAG_NAMES, tags)), notes=note)


def report(path, assume_bt709=False):
    v, a, sar, info = classify(metadata(path), assume_bt709)
    duration = float(Fraction(v['time_base']) * v['duration_ts'])
    return dict(**info, size=[v['width'], v['height']], sar=str(sar),
                video_clock=v['time_base'], video_seconds=duration,
                audio_seconds=float(Fraction(a['time_base']) * a['duration_ts']),
                frames=int(v['nb_frames']) if v.get('nb_frames') else None,
                next_step='review' if info['direct'] else 'prepare')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(report(args.source), indent=2))
    except (OSError, ValueError, sp.CalledProcessError) as exc:
        parser.exit(2, f'Input check failed: {exc}\n')

