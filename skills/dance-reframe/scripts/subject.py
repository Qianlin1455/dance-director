"""Compare a marked subject's horizontal path with a frame crop on the plan clock."""
import argparse
import json
import math
from pathlib import Path

import numpy as np
import roll
from review import clock, evaluate, require, sample


def turns(values, tolerance):
    """Report extrema only after the approach and return both exceed marking noise."""
    lo = hi = 0
    direction = 0
    result = []
    for i, x in enumerate(values):
        if x < values[lo]:
            lo = i
        if x > values[hi]:
            hi = i
        if direction == 0 and values[hi] - values[lo] >= tolerance:
            direction = 1 if hi > lo else -1
        if direction == 1 and values[hi] - x >= tolerance:
            result.append(hi)
            direction, lo = -1, i
        elif direction == -1 and x - values[lo] >= tolerance:
            result.append(lo)
            direction, hi = 1, i
    return result


def summarize(rows, tolerance):
    """Use the symmetric product identity for differences of (x-center) * scale."""
    x, center, width = np.array([[r['x'], r['center_px'], r['width_px']] for r in rows]).T
    inv = 1 / width
    scale = (inv[1:] + inv[:-1]) / 2
    raw = np.diff(x) * scale
    pan = -np.diff(center) * scale
    zoom = np.diff(inv) * ((x - center)[1:] + (x - center)[:-1]) / 2
    # Compare with the same crop held level. Include vertical motion and SAR in its offset.
    offsets = [r.get('roll_offset_x', 0.) for r in rows]
    src = [r['source_fraction'] for r in rows]
    screen = [r['screen_fraction'] for r in rows]
    pivots = turns(screen, tolerance)
    legs = []
    for a, b in zip([0] + pivots, pivots + [len(rows)-1]):
        if a == b:
            continue
        legs.append(dict(start=rows[a]['actual_t'], end=rows[b]['actual_t'],
                         screen=screen[b]-screen[a], source_at_crop_scale=float(raw[a:b].sum()),
                         pan=float(pan[a:b].sum()), zoom=float(zoom[a:b].sum())))
        if 'roll_offset_x' in rows[a]:
            legs[-1]['roll'] = offsets[b]-offsets[a]
    return dict(points=rows, enough_for_turn=len(rows) >= 3,
                source_turns=[rows[i]['actual_t'] for i in turns(src, tolerance)],
                screen_turns=[rows[i]['actual_t'] for i in pivots],
                screen_span=max(screen)-min(screen), legs=legs)


def analyze(p, marks, ts, pts, boxes):
    gap, tolerance = marks['max_gap'], marks['tolerance']
    require(math.isfinite(gap) and gap > 0 and 0 < tolerance <= 1,
            'Set max_gap in seconds and tolerance in fractions of a frame width')
    require(marks['segments'], 'No marked segments')
    width, height = p['size']
    angles, sar = roll.degrees(p, ts), roll.aspect(p)
    output = []
    for segment in marks['segments']:
        rows, runs, breaks = [], [], []
        previous = -1
        require(segment['label'] and segment['points'], 'Empty segment or missing label')
        for point in segment['points']:
            require(isinstance(point, list) and len(point) in (2, 3),
                    'Expected [time, x] or [time, x, y]')
            t, x = point[:2]
            y = point[2] if len(point) == 3 else None
            i = sample(ts, t, p['duration'])
            require(i > previous, 'Each segment must follow strictly increasing, distinct frames')
            previous = i
            if x is None or (rows and ts[i] - rows[-1]['actual_t'] > gap + 1e-9):
                breaks.append(dict(t=t, reason='missing' if x is None else 'gap'))
                if rows:
                    runs.append(summarize(rows, tolerance))
                    rows = []
            if x is None:
                continue
            require(type(x) in (int, float) and 0 <= x <= width, 'Expected x within encoded width')
            require(y is None or (type(y) in (int, float) and 0 <= y <= height),
                    'Expected y within encoded height')
            require(not angles[i] or y is not None, 'Rotating view needs [time, x, y]')
            left, top, right, bottom = boxes[i]
            rows.append(dict(t=t, actual_t=float(ts[i]), source_pts=float(pts[i]), x=x,
                             source_fraction=x/width, center_px=float((left+right)/2),
                             width_px=float(right-left), screen_fraction=float((x-left)/(right-left)),
                             outside_x=bool(x < left or x > right)))
            if p.get('roll'):
                rows[-1].update(roll_cw_deg=float(angles[i]), roll_offset_x=0.)
            if y is not None:
                xx, yy = roll.rotate(np.array([[x, y]]), boxes[i:i+1], angles[i:i+1], sar)[0, 0]
                rows[-1].update(y=y, screen_fraction=float((xx-left)/(right-left)),
                                screen_y=float((yy-top)/(bottom-top)),
                                outside_x=bool(xx < left or xx > right),
                                outside_y=bool(yy < top or yy > bottom))
                if p.get('roll'):
                    rows[-1]['roll_offset_x'] = float((xx-x)/(right-left))
        if rows:
            runs.append(summarize(rows, tolerance))
        output.append(dict(label=segment['label'], breaks=breaks, runs=runs))
    return dict(max_gap=gap, tolerance=tolerance, segments=output)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'plan', 'marks', 'output'):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    p = json.loads(args.plan.read_text(encoding='utf-8-sig'))
    marks = json.loads(args.marks.read_text(encoding='utf-8-sig'))
    ts, pts, _ = clock(args.source, p)
    report = analyze(p, marks, ts, pts, evaluate(p, ts))
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output/'subject.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    runs = [run for seg in report['segments'] for run in seg['runs']]
    print(f"{len(runs)} continuous runs, {sum(len(r['screen_turns']) for r in runs)} "
          f"screen turns, {sum(not r['enough_for_turn'] for r in runs)} short runs. "
          "Inspection only. See subject.json for gaps and marked points.")


if __name__ == '__main__':
    main()
