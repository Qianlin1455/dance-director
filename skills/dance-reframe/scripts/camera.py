"""Audit a single shot using two verified, rigid, near-vertical outer edges."""
import argparse
import csv
import json
from pathlib import Path

import cv2
import numpy as np

import roll
from review import clock, evaluate, require


def validate(c, size, duration):
    w, h = size
    start, stop = c['window']
    require(0 <= start < stop <= duration, 'Bad plan window')
    at = c['at']
    require(len(at) >= 2 and start <= at[0] and at[-1] < stop and
            np.all(np.diff(at) > 0), 'Need ordered landmarks inside window')
    y, end = c['band']
    (a, b), (d, e) = c['edges']
    n = c['patch']
    require(all(type(v) is int for v in (a,b,d,e,y,end,n)) and
            0 <= y < end <= h and 0 <= a < b <= d < e <= w and
            n >= 1 and min(b-a, e-d) >= 4*n and end-y >= 3,
            'Use valid, separated search boxes and patch size')
    require(c['channel'] in ('B','G','R') and c['edge'] in ('dark','light')
            and 0 < c['level'] < 255, 'Invalid edge test')
    require(0 < c['contrast'] <= 255 and 0 <= c['max_spread'] < w and
            0 < c['max_step'] < w, 'Invalid edge tolerances')


def measure(frame, c):
    y, end = c['band']
    rows = frame[y:end, :, 'BGR'.index(c['channel'])]
    n = c['patch']
    coords = []
    for side, (a, b) in enumerate(c['edges']):
        stripe = rows[:, a:b]
        if side:
            stripe = stripe[:, ::-1]
        hit = stripe < c['level'] if c['edge'] == 'dark' else stripe > c['level']
        # Search from wall towards screen. Never accept "missing" as position 0.
        pos = np.argmax(hit, axis=1)
        good = (pos >= 3*n) & (pos <= stripe.shape[1]-n)
        if good.mean() < .9:
            return None, 'missing_or_clipped'
        low, x, high = np.percentile(pos[good], [10, 50, 90])
        if high-low > c['max_spread']:
            return None, 'inconsistent_rows'
        j = int(x)
        outside = np.median(stripe[:, j-3*n:j-2*n])
        inside = np.median(stripe[:, j:j+n])
        contrast = (outside-inside) if c['edge'] == 'dark' else (inside-outside)
        if contrast < c['contrast']:
            return None, 'low_contrast'
        coords.append(float(b-1-x if side else a+x))
    return coords, ''


def compose(edges, box, width):
    left, right = edges
    x0, _, x1, _ = box
    mid = (left+right)/2
    return dict(source_span=right-left, zoom=width/(x1-x0),
                projected_span=(right-left)/(x1-x0),
                source_x=mid/width, projected_x=(mid-x0)/(x1-x0))


def trace(src, c, ts, pts, boxes, offset, size):
    cap = cv2.VideoCapture(str(src), cv2.CAP_FFMPEG)
    require(cap.isOpened(), 'Cannot open source')
    rows = []
    try:
        for _ in range(offset):
            require(cap.grab(), 'Cannot reach requested frame')
        prev = None
        for t, pt, box in zip(ts, pts, boxes):
            ok, frame = cap.read()
            require(ok and list(frame.shape[1::-1]) == size, 'Cannot read coded frame')
            pair, reason = measure(frame, c)
            if pair and prev and max(abs(x-y) for x,y in zip(pair, prev)) > c['max_step']:
                reason = 'jump'
            row = dict(t=t, source_pts=pt, issue=reason)
            if pair:
                row.update(left=pair[0], right=pair[1], **compose(pair, box, size[0]))
            rows.append(row)
            prev = pair
    finally:
        cap.release()
    return rows


def summarize(rows, at):
    bad = [r for r in rows if r['issue']]
    if bad:
        return dict(status='manual_review', failed=len(bad), first_issue=bad[0])
    picks = [min(rows, key=lambda r: abs(r['t']-t)) for t in at]
    require(all(a['t'] < b['t'] for a,b in zip(picks, picks[1:])),
            'Landmarks must resolve to distinct frames')
    intervals = []
    for a, b in zip(picks, picks[1:]):
        raw = b['source_span']/a['source_span']
        hold = a['zoom']/raw
        intervals.append(dict(start=a['t'], end=b['t'], source_ratio=raw,
            digital_ratio=b['zoom']/a['zoom'],
            combined_ratio=b['projected_span']/a['projected_span'],
            source_dx=b['source_x']-a['source_x'],
            combined_dx=b['projected_x']-a['projected_x'],
            hold_zoom=hold, needs_beyond_source=bool(hold < 1 - 1e-9)))
    return dict(status='measured', intervals=intervals, samples=picks)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'plan', 'reference', 'output'):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    p, c = [json.loads(path.read_text(encoding='utf-8-sig'))
            for path in (args.plan, args.reference)]
    rows = []
    if c.get('verified_single_shot') is not True or c.get('verified_fixed_edges') is not True:
        report = dict(status='manual_review', reason='Unverified shot or reference')
    else:
        validate(c, p['size'], p['duration'])
        ts, pts, offset = clock(args.source, p)
        boxes = evaluate(p, ts)
        i, j = np.searchsorted(ts, c['window'])
        require(j-i >= 2, 'Need two frames inside window')
        if np.any(roll.degrees(p, ts[i:j])):
            report = dict(status='manual_review', reason='Rotating view needs x and y anchors')
        else:
            rows = trace(args.source, c, ts[i:j], pts[i:j], boxes[i:j], offset+i, p['size'])
            report = summarize(rows, c['at'])
    report.update(frames=len(rows), reference=c)
    args.output.mkdir(parents=True, exist_ok=False)
    if rows:
        with (args.output/'edges.csv').open('x', newline='', encoding='utf8') as f:
            writer = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
            writer.writeheader()
            writer.writerows(rows)
    (args.output/'camera.json').write_text(json.dumps(report, ensure_ascii=False,
                                         indent=2, allow_nan=False), encoding='utf8')
    print(report['status'], len(rows), 'frames')
    if report['status'] != 'measured':
        raise SystemExit(2)


if __name__ == '__main__':
    main()
