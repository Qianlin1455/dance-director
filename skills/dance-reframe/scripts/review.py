"""Preview a plan on source timestamps, report camera extremes and test marked content."""
import argparse
import csv
import json
import math
from pathlib import Path
import subprocess as sp
from fractions import Fraction

import cv2
import numpy as np
from scipy.interpolate import PchipInterpolator

import roll


def require(condition, message):
    if not condition:
        raise ValueError(message)


def clock(src, p):
    args = ['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
            'stream=width,height,sample_aspect_ratio,start_time,duration_ts,time_base:stream_side_data=rotation:packet=pts,pts_time',
            '-of', 'json', str(src)]
    data = json.loads(sp.check_output(args))
    stream = data['streams'][0]
    roll.aspect(p, stream)
    require(p['size'] == [stream['width'], stream['height']], 'Source size mismatch')
    require(not any(s.get('rotation') for s in stream.get('side_data_list', [])),
            'Use upright source coordinates')
    require(float(stream.get('start_time', 0)) == 0, 'Expected zero video origin')
    pts = np.sort(np.array([float(pk['pts_time']) for pk in data['packets']]))
    require(len(pts) >= 2 and pts[0] == 0 and np.isfinite(pts).all() and np.all(np.diff(pts) > 0),
            'Need unique, increasing presentation timestamps from zero')
    start, duration, fps = p['start'], p['duration'], p['fps']
    require(start >= 0 and duration > 0, 'Invalid clip interval')
    if fps == 'source_pts':
        base = Fraction(stream['time_base'])
        end = start + duration
        require(end <= float(stream['duration_ts'] * base) + 1e-9, 'Plan extends beyond source')
        pts = np.sort(np.array([int(pk['pts']) for pk in data['packets']])) * base.numerator / base.denominator
        first, last = np.searchsorted(pts, [start, end - 1e-10])
        require(last - first >= 2, 'Need two or more source frames in the requested interval')
        return pts[first:last]-start, pts[first:last], int(first)
    require(isinstance(fps, (float, int)) and fps > 0, 'Invalid fps')
    n = round(duration * fps)
    require(2 <= n <= len(pts) and abs(n - duration * fps) < 1e-6, 'Need whole frames')
    first = int(np.argmin(abs(pts - start)))
    selected = pts[first:first+n]
    ts = np.arange(n) / fps
    require(len(selected) == n and np.max(abs(selected - start - ts)) <= .501 / fps,
            'Timing mismatch. Use source_pts for full clips')
    return ts, selected, first


def evaluate(p, ts):
    w, h = p['size']
    k = np.array(p['keys'], dtype=float)
    require(k.ndim == 2 and k.shape[1] == 4 and len(k) >= 2 and np.isfinite(k).all(),
            'Expected finite [time,zoom,cx,bottom] keys')
    require(k[0, 0] == 0 and abs(k[-1, 0] - p['duration']) <= 1e-9 and np.all(np.diff(k[:, 0]) > 0)
            and np.min(k[:, 1]) >= 1, 'Invalid times or zoom')
    k[:, 1] = 1 / k[:, 1]
    def path(t):
        scale, cx, bottom = PchipInterpolator(k[:, 0], k[:, 1:], axis=0)(t).T
        return np.column_stack((cx-w*scale/2, bottom-h*scale, cx+w*scale/2, bottom))
    box = path(ts)
    for t, b in [(ts, box), (k[:, 0], path(k[:, 0]))]:
        bad = np.flatnonzero(((b < -1e-6) | (b > np.array([w,h,w,h]) + 1e-6)
                              | ~np.isfinite(b)).any(axis=1))
        if len(bad):
            raise ValueError(f'Outside source at {t[bad[0]]:.5f}s')
    if 'roll' in p:
        # A brief peak may land between displayed frames. Test knots too.
        times = np.unique(np.concatenate([k[:, 0], *(t for t, _ in roll.blocks(p))]))
        roll.check(p, times, path(times))
        roll.check(p, ts, box)
    return box


def peaks(ts, box, count, angles=None):
    # Compare with the adjacent frame in units of the current viewport.
    span = box[:, 2:] - box[:, :2]
    center = (box[:, 2:] + box[:, :2]) / 2
    dt = np.diff(ts)
    drift = np.diff(center, axis=0) / ((span[1:] + span[:-1]) / 2) / dt[:, None]
    rates = {'zoom_log_per_s': -np.diff(np.log(span[:, 0])) / dt,
             'pan_widths_per_s': drift[:,0], 'tilt_heights_per_s': drift[:,1]}
    if angles is not None:
        rates['roll_cw_deg_per_s'] = np.diff(angles)/dt
    out = {}
    for label, r in rates.items():
        selected = []
        for i in np.argsort(-abs(r)):
            if abs(r[i]) < 1e-6 or len(selected) >= count:
                break
            if all(abs(ts[i+1] - item['t']) >= .75 for item in selected):
                selected.append({'t': float(ts[i+1]), 'rate': round(float(r[i]), 4)})
        out[label] = selected
    return out


def sample(ts, t, duration):
    require(math.isfinite(t) and 0 <= t < duration, f'Check time outside clip: {t}')
    return int(np.argmin(abs(ts-t)))


def motion_summary(times, boxes, source_width, angles=None):
    """Report the sampled move, including its first turn even on a round trip."""
    widths = boxes[:, 2] - boxes[:, 0]
    zoom = source_width / widths
    cx = (boxes[:, 0] + boxes[:, 2]) / (2 * source_width)
    def first(values):
        ids = np.flatnonzero(values > 1e-8)
        return float(times[ids[0] + 1]) if len(ids) else None
    def span(values):
        return [round(float(v), 6) for v in (values[0], values[-1])]
    summary = dict(start_t=float(times[0]), last_t=float(times[-1]),
                zoom=span(zoom), center_x_source=span(cx),
                first_push_t=first(np.diff(zoom)), first_pull_t=first(-np.diff(zoom)),
                tightest_t=float(times[np.argmax(zoom)]),
                max_zoom=round(float(zoom.max()), 6))
    if angles is not None:
        summary.update(
            roll_cw_deg=span(angles),
            roll_cw_range_deg=[round(float(fn(angles)), 5) for fn in (np.min, np.max)],
            first_cw_t=first(np.diff(angles)), first_ccw_t=first(-np.diff(angles)),
            most_cw_t=float(times[np.argmax(angles)]) if np.any(angles > 1e-8) else None,
            most_ccw_t=float(times[np.argmin(angles)]) if np.any(angles < -1e-8) else None)
    return summary


def focus_observation(item, row, w, h):
    """Compare the same source landmark in the original and the planned frame."""
    l, top, r, bottom = item['rect']
    source = {'x': (l+r)/(2*w), 'height_fraction': (bottom-top)/h}
    basis = item.get('focus_basis', 'unspecified')
    require(basis in ('intent', 'regression', 'measure', 'unspecified'), 'Invalid focus_basis')
    limits = {k: item[k] for k in ('x_range', 'height_range') if k in item}
    require(not (basis == 'measure' and limits), 'Measurement-only rows cannot set target ranges')
    outside, centered = [], []
    for key, bounds in limits.items():
        field = 'x' if key == 'x_range' else 'height_fraction'
        low, high = bounds
        if not low <= source[field] <= high:
            outside.append(key)
        # A rounding match is an audit prompt, never proof of how targets were set.
        if abs(row[field] - (low+high)/2) <= .00055:
            centered.append(key)
    return dict(label=row['label'], frame=row['frame'], actual_t=row['actual_t'],
                source_pts=row['source_pts'], rect=item['rect'], basis=basis,
                source={k:round(v,5) for k,v in source.items()},
                planned={k:row[k] for k in source},
                delta_pp={k:round(100*(row[k]-v),2) for k,v in source.items()},
                limits=limits, source_outside=outside, midpoint_matches=centered,
                verify_basis=bool(limits and basis=='unspecified' and len(centered)==len(limits)))


def examine(p, ts, box, pts, window=None, *, observations=None):
    w, h = p['size']
    results = []
    angles = roll.degrees(p, ts)
    sar = roll.aspect(p)
    for item in p.get('checks', []):
        start = item['t']
        require(0 <= start < p['duration'], 'Check outside plan')
        if 'until' in item:
            end = item['until']
            require(start < end <= p['duration'], 'Empty or invalid protection interval')
            if window and (end <= window[0] or start >= window[1]):
                continue
            ids = np.flatnonzero((ts >= start) & (ts < end))
            if window and not len(ids):
                continue
            require(len(ids), 'Protection interval contains no frames')
        else:
            if window and not window[0] <= start < window[1]:
                continue
            ids = np.array([sample(ts, start, p['duration'])])
        rect = np.array(item['rect'], float)
        require(rect.shape == (4,) and 0 <= rect[0] < rect[2] <= w
                and 0 <= rect[1] < rect[3] <= h, 'Invalid source rect')
        shown = roll.projected(rect, box[ids], angles[ids], sar)
        gaps = (shown - box[ids]) * [1, 1, -1, -1]
        margin = gaps.min(axis=1)
        policy = item.get('edge_policy', 'inside')
        require(policy in ('inside', 'whole_or_out'), 'Unknown edge_policy')
        if policy == 'whole_or_out':
            require('x_range' not in item and 'height_range' not in item,
                    'Use an inside check for placement or height')
            # Only lateral exits qualify. Losing a head or foot never counts as an exit.
            outside_x = np.maximum(box[ids, 0] - shown[:, 2], shown[:, 0] - box[ids, 2])
            inside = margin >= -1e-5
            outside_x_ok = outside_x >= -1e-5
            margin = np.maximum(margin, outside_x)
        cropped = margin < -1e-5
        bad = cropped.copy()
        reasons = []
        if cropped.any():
            reasons.append('partial_edge' if policy == 'whole_or_out' else 'crop')
        width = box[ids, 2]-box[ids, 0]
        x = (shown[:, 0] + shown[:, 2] - 2*box[ids, 0]) / (2*width)
        height = box[ids, 3]-box[ids, 1]
        fraction = (shown[:, 3] - shown[:, 1]) / height
        for key, values, units, reason in (
                ('x_range', x, width, 'placement'),
                ('height_range', fraction, height, 'height')):
            if key not in item:
                continue
            low, high = item[key]
            require(0 <= low <= high <= 1, f'{key} must be in [0,1]')
            gap = np.minimum(values-low, high-values)*units
            outside = gap < 0
            if outside.any():
                reasons.append(reason)
            bad |= outside
            margin = np.minimum(margin, gap)
        j = int(np.argmin(np.where(bad, margin, np.inf) if bad.any() else margin))
        i = int(ids[j])
        results.append(dict(label=item['label'], t=start, until=item.get('until'),
                            frames_checked=len(ids), frames_failed=int(bad.sum()),
                            frame=i, actual_t=ts[i], source_pts=pts[i],
                            x=round(float(x[j]), 4), height_fraction=round(float(fraction[j]), 4),
                            gaps_ltrb=gaps[j].round(2).tolist(),
                            issues=reasons))
        if policy == 'whole_or_out':
            cut = ts[ids[cropped]]
            results[-1]['edge'] = dict(inside=int(inside.sum()),
                                       outside=int(outside_x_ok.sum()),
                                       partial=len(cut),
                                       first_partial=float(cut[0]) if len(cut) else None,
                                       last_partial=float(cut[-1]) if len(cut) else None)
        if 'until' in item:
            results[-1]['motion'] = motion_summary(
                ts[ids], box[ids], w, angles[ids] if p.get('roll') else None)
        if p.get('roll'):
            results[-1]['roll_cw_deg'] = round(float(angles[i]), 5)
        if any(k in item for k in ('focus_basis','x_range','height_range')):
            require(policy == 'inside', 'Mark the subject separately from an optional companion')
            observation = focus_observation(item, results[-1], w, h)
            if observations is not None:
                observations.append(observation)
    return results


def protect(p, ts, box, pts):
    failed = [m for m in examine(p, ts, box, pts) if m['issues']]
    if failed:
        raise ValueError('Review failed, inspect checks before rendering: ' +
                         ', '.join(f"{c['label']} @ {c['actual_t']:.4f}s" for c in failed))


def proof(src, box, ts, selected, offset, output, focus=None, plan=None):
    # Decode in display order. Avoid time-based seeking on VFR material.
    plan = plan or {}
    sar = roll.aspect(plan)
    angles = roll.degrees(plan, ts)
    corners = roll.footprint(plan, ts, box)
    cap = cv2.VideoCapture(str(src), cv2.CAP_FFMPEG)
    require(cap.isOpened(), 'Cannot decode source')
    rows = []
    prev = -1
    try:
        for i in sorted(set(selected)):
            for _ in range(prev + 1, offset + i + 1):
                require(cap.grab(), f'Cannot read frame {offset+i}')
            prev = offset + i
            ok, frame = cap.retrieve()
            require(ok, 'Unable to decode preview')
            left, top, right, bottom = box[i]
            h, w = frame.shape[:2]
            tw, th = 400, max(2, round(400*h/(w*sar)))
            matrix = roll.inverse(box[i], tw, th, angles[i], sar)
            cropped = cv2.warpAffine(frame, matrix, (tw,th),
                        flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
            raw = cv2.resize(frame, (tw,th), interpolation=cv2.INTER_AREA)
            for index, mark in (focus or {}).get(i, []):
                pair = []
                for img, bounds, name in ((raw, (0,0,w,h), 'source'),
                                          (cropped, box[i], 'planned')):
                    x1,y1,x2,y2 = bounds
                    l,t,r,b = mark['rect']
                    def pixel(x,y):
                        return (round((x-x1)*tw/(x2-x1)),round((y-y1)*th/(y2-y1)))
                    pic = img.copy()
                    xy = roll.points([l, t, r, b])
                    if name == 'planned':
                        xy = roll.rotate(xy, box[i:i+1], angles[i:i+1], sar)[0]
                    polygon = np.array([pixel(*pt) for pt in xy], np.int32)
                    cv2.polylines(pic, [polygon], True, (50,224,255), 1)
                    values = mark[name]
                    pad = np.full((27,tw,3),24,np.uint8)
                    msg = (f"{ts[i]:.3f} {name}   x {values['x']:.3f}"
                           f"   h {values['height_fraction']:.3f}")
                    cv2.putText(pad,msg,(6,19),0,.47,(240,240,240),1,cv2.LINE_AA)
                    pair.append(np.vstack([pad,pic]))
                cv2.imencode('.jpg', np.hstack(pair), [1,94])[1].tofile(
                    str(output / f'focus-{index:03d}.jpg'))
            poly = np.rint(corners[i]*[tw/w, th/h]).astype(np.int32)
            poly = np.clip(poly, 0, [tw-1, th-1]).astype(np.int32)
            cv2.polylines(raw, [poly], True, (95,245,175), 2)
            label = np.full((28,tw*2,3), 22, np.uint8)
            cv2.putText(label, f'{ts[i]:.3f}s    #{offset+i}    {w/(right-left):.2f}x'
                        f'    {right-left:.0f} x {bottom-top:.0f} px    {angles[i]:+.2f} deg', (10,20),0,.52,(245,245,245),1)
            rows.append(np.vstack([label,np.hstack([raw,cropped])]))
            if len(rows) == 4 or i == max(selected):
                path = output / f'proof-{i:06d}.jpg'
                cv2.imencode('.jpg', np.vstack(rows), [1,94])[1].tofile(str(path))
                rows.clear()
    finally:
        cap.release()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source', type=Path)
    cli.add_argument('plan', type=Path)
    cli.add_argument('output', type=Path)
    cli.add_argument('--proof', action='store_true')
    cli.add_argument('--at', nargs='+', type=float, help='Proof times in plan seconds')
    cli.add_argument('--window', nargs=2, type=float, metavar=('FROM','TO'),
                     help='Report only this half-open interval in plan seconds')
    cli.add_argument('--for-render', action='store_true',
                     help='Require direct SDR compatibility in addition to the plan checks')
    args = cli.parse_args()
    p = json.loads(args.plan.read_text(encoding='utf-8-sig'))
    from media_input import report
    try:
        media = report(args.source)
    except ValueError as exc:
        media = dict(direct=False, notes=[str(exc)])
    if not media['direct']:
        reason = ' '.join(media['notes'])
        if args.for_render:
            cli.exit(2, 'Input needs preparation before rendering. ' + reason + '\n')
        print('Geometry review only. Source not ready for full.py. ' + reason)
    ts, pts, offset = clock(args.source, p)
    box = evaluate(p, ts)
    start, end = args.window or (0, p['duration'])
    require(0 <= start < end <= p['duration'], 'Invalid --window')
    first, last = np.searchsorted(ts, [start, end-1e-10])
    require(last - first >= 2, 'Select at least two frames')
    if args.window:
        ts, pts, box = ts[first:last], pts[first:last], box[first:last]
        offset += int(first)
    if args.at:
        require(all(start <= t < end for t in args.at), 'Proof time outside review window')
    w, h = p['size']
    widths = box[:,2] - box[:,0]
    tight = int(np.argmin(widths))
    angles = roll.degrees(p, ts) if p.get('roll') else None
    metrics = peaks(ts, box, 4, angles)
    observations = []
    checks = examine(p, ts, box, pts, args.window, observations=observations)
    failures = sum(bool(c['issues']) for c in checks)
    record = dict(media=media, frames=len(ts), first_source_frame=offset, plan_window=[start,end],
                  source_start=p['start'], max_zoom=float(w/widths[tight]),
                  tightest_time=ts[tight], min_source_pixels=[round(widths[tight]),round(widths[tight]*h/w)],
                  peaks=metrics, checks=checks, flagged=failures, focus=observations)
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output/'review.json').write_text(json.dumps(record, ensure_ascii=False, indent=2,
                                                   allow_nan=False), encoding='utf-8')
    with (args.output/'path.csv').open('x', newline='', encoding='utf-8') as fh:
        table = csv.writer(fh)
        table.writerow(['frame','time','source_pts','zoom','left','top','right','bottom']
                       + (['roll_cw_deg'] if angles is not None else []))
        for i, b in enumerate(box):
            table.writerow([i,ts[i],pts[i],round(w/widths[i],7),*b.round(4)]
                           + ([round(float(angles[i]), 7)] if angles is not None else []))
    if args.proof or args.at:
        indices = [sample(ts,t,p['duration']) for t in args.at] if args.at else (
            [tight] + [c['frame'] for c in checks] +
            [sample(ts,e['t'],p['duration']) for group in metrics.values() for e in group[:2]])
        by_frame = {}
        for n, obs in enumerate(observations, 1):
            by_frame.setdefault(obs['frame'], []).append((n,obs))
        proof(args.source, box, ts, indices, offset, args.output, by_frame, p)
    pending = sum(o['verify_basis'] for o in observations)
    if pending:
        print(f'Check target origin for {pending} focus marks at range midpoints. '
              'A fitted range is a regression check, not independent evidence.')
    print(f"{len(ts)} frames. Tightest {record['min_source_pixels']} at {ts[tight]:.3f}s."
          f" {len(checks)} checks, {failures} flagged. Inspect review.json.")
    if failures:
        raise SystemExit(2)


if __name__ == '__main__':
    main()
