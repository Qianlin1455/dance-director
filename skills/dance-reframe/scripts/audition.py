"""Build alternative camera paths, blind review packs and a verified winning plan."""
import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import shutil

import av
import cv2
import numpy as np

import compare
import full
import review
import roll


def read(p):
    return json.loads(p.read_text('utf-8-sig'))


def save(p, value):
    with p.open('x', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def require(test, msg):
    if not test:
        raise ValueError(msg)


def validate(plan, video, pts):
    _, boxes = full.trajectory(plan, video, pts)
    ts = pts / Fraction(video['time_base']).denominator
    review.protect(plan, ts, boxes, pts)
    return boxes


def checked_path(plan, video, pts):
    boxes = validate(plan, video, pts)
    ts = pts / Fraction(video['time_base']).denominator
    return roll.signature(plan, ts, boxes)


def framing(key, size):
    """Fit the requested shot to an action envelope, moving the centre before widening."""
    if not isinstance(key, dict):
        return key
    w,h = size
    regions = np.asarray(key['rect'], dtype=float)
    if regions.shape == (4,):
        regions = regions[None, :]
    require(regions.ndim == 2 and regions.shape[1] == 4 and len(regions)
            and np.isfinite(regions).all() and (regions[:, :2] < regions[:, 2:]).all(),
            'Invalid action bounds or zoom')
    l, t = regions[:, :2].min(axis=0).tolist()
    r, b = regions[:, 2:].max(axis=0).tolist()
    zoom = key['zoom']
    require(0 <= l < r <= w and 0 <= t < b <= h and
            np.isfinite(zoom) and zoom >= 1, 'Invalid action bounds or zoom')
    ratio = max(1/zoom, (r-l)/w, (b-t)/h)
    width, height = w*ratio, h*ratio
    def fit(pos, low, high):
        require(np.isfinite(pos) and low <= high+1e-7, 'Invalid framing target')
        return min(max(pos, low), high)
    cx = fit(key.get('cx', (l+r)/2), max(width/2, r-width/2), min(w-width/2, l+width/2))
    bottom = fit(key.get('bottom', (t+b+height)/2), max(height,b), min(h,t+height))
    return [key['t'], 1/ratio, cx, bottom]


def shot_keys(items, size):
    """Expand a sustained composition into ordinary keys, without adding checks."""
    keys = []
    for item in items:
        key = framing(item, size)
        keys.append(key)
        if isinstance(item, dict) and 'until' in item:
            until = item['until']
            require(type(until) in (int, float) and np.isfinite(until) and key[0] < until,
                    'Expected a later finite hold endpoint')
            keys.append([until, *key[1:]])
    return keys


def handoff_report(mark, plans, ts, at, window):
    """Describe the cost of keeping a second action. Only shared checks are binding."""
    h = mark['handoff']
    require(isinstance(h, dict) and all(isinstance(h.get(k), str) and h[k].strip()
            for k in ('sound', 'action')), 'Describe the sound and next action')
    when = h.get('t')
    stop = h.get('until', when)
    require(all(type(v) in (float, int) and np.isfinite(v) for v in (when, stop))
            and mark['t'] < when < window[1] and stop <= window[1], 'Invalid handoff interval')
    w, height = plans[0]['size']
    for key in ('focus', 'rect'):
        rect = h.get(key)
        require(isinstance(rect, list) and len(rect)==4
                and all(type(v) in (float, int) and np.isfinite(v) for v in rect)
                and 0 <= rect[0] < rect[2] <= w and 0 <= rect[1] < rect[3] <= height,
                'Invalid handoff '+key)
    if 'until' in h:
        require(when < stop, 'Empty handoff interval')
        first, end = np.searchsorted(ts, [when, stop])
        first, last = int(first), int(end)-1
    else:
        first = last = review.sample(ts, when, plans[0]['duration'])
    require(at < first <= last and window[0] <= ts[at] and ts[last] < window[1],
            'Handoff needs distinct frames inside footage')
    times = ts[at:last+1]
    def margins(boxes, rect):
        return (boxes-rect)*[-1,-1,1,1]
    rows, paths = [], []
    for plan in plans:
        boxes = review.evaluate(plan, times)
        paths.append(roll.signature(plan, times, boxes))
        left, top, right, bottom = boxes[0]
        degrees, sar = roll.degrees(plan, times), roll.aspect(plan)
        x,y,r,b = roll.projected(h['focus'], boxes[:1], degrees[:1], sar)[0]
        next_boxes = boxes[first-at:]
        shown = roll.projected(h['rect'], next_boxes, degrees[first-at:], sar)
        gap = margins(next_boxes, shown)
        bad = np.flatnonzero(gap.min(axis=1) < -1e-5)
        rates = np.diff(np.log(boxes[:,2]-boxes[:,0]))/np.diff(times)
        rows.append(dict(focus_height=float((b-y)/(bottom-top)),
                         focus_x=float(((x+r)/2-left)/(right-left)),
                         focus_margin=margins(boxes[0],[x,y,r,b]).tolist(),
                         next_margin=gap.min(axis=0).tolist(), missed=len(bad),
                         first_miss=float(ts[first+bad[0]]) if len(bad) else None,
                         peak_out=float(max(0,rates.max()))))
    differs = any(not np.allclose(v, paths[0], atol=1e-6, rtol=0) for v in paths[1:])
    return dict(frames=[first,last],checked=last-first+1,options=rows), differs


def via_report(mark, plans, ts, begin, at, window):
    """Compare optional action areas strictly between the two displayed endpoints."""
    areas = mark['via']
    require(isinstance(areas, list) and areas and begin < at
            and all(type(mark.get(k)) in (int, float) for k in ('from', 't'))
            and window[0] <= ts[begin] and ts[at] < window[1],
            'via needs a nonempty list and two distinct endpoints in the review window')
    reports, picks = [], set()
    for area in areas:
        require(isinstance(area, dict) and set(area) in (
            {'label', 't', 'rect'}, {'label', 't', 'until', 'rect'})
            and isinstance(area['label'], str) and area['label'].strip(),
            'Expected via label, t, rect and optional until')
        start = area['t']
        stop = area.get('until', start)
        rect = area['rect']
        require(isinstance(rect, list) and len(rect) == 4 and all(
            type(x) in (int, float) and np.isfinite(x) for x in [start, stop, *rect]),
            'Invalid via time or rectangle')
        require(mark['from'] < start < mark['t'] and stop <= mark['t'],
                'via must lie between from and t')
        if 'until' in area:
            require(start < stop, 'Empty via interval')
            first, end = map(int, np.searchsorted(ts, [start, stop]))
        else:
            first = review.sample(ts, start, plans[0]['duration'])
            end = first + 1
        require(begin < first < end <= at, 'via needs interior display frames')
        times = ts[first:end]
        paths = [review.evaluate(p, times) for p in plans]
        rows = []
        for p, boxes in zip(plans, paths):
            row, = review.examine(dict(p, checks=[area]), times, boxes, times)
            row['frame'] += first
            rows.append(row)
            picks.add(row['frame'])
        footprints = [roll.signature(p, times, b) for p, b in zip(plans, paths)]
        spread = np.ptp(footprints, axis=0).max(axis=1)
        peak = int(np.argmax(spread))
        picks.update((first, first+peak, end-1))
        reports.append(dict(label=area['label'], frames=[first, end-1], checked=end-first,
                            distinct_frames=int((spread > 1e-6).sum()),
                            peak_t=float(times[peak]), max_edge_delta_px=float(spread[peak]),
                            options=rows))
    return reports, sorted(picks)


def beat_report(base, groups, ts):
    """Check the declared beats, independent of where an editor chose to make variants."""
    records = []
    for mark in base.get('audition_beats', []):
        t = mark['t']
        a = mark.get('from', t)
        require(0 <= a <= t < base['duration'], 'Invalid beat interval')
        at = int(np.argmin(abs(ts-t)))
        begin = int(np.argmin(abs(ts-a)))
        match = [(k,g) for k,g in groups.items() if g['span'][0] <= t < g['span'][1]]
        require(len(match)==1, f'No alternative at declared beat {t}')
        name,g = match[0]
        require(a >= g['window'][0], 'Beat start precedes review footage')
        rows = []
        signatures = []
        for p in g['plans']:
            times = ts[[begin,at]]
            boxes = review.evaluate(p, times)
            signatures.append(roll.signature(p, times, boxes))
            widths = boxes[:,2]-boxes[:,0]
            center = (boxes[:,0]+boxes[:,2])/2
            rows.append(dict(zoom=(base['size'][0]/widths).tolist(), center=center.tolist(),
                             relative_scale=float(widths[0]/widths[1]),
                             rects=boxes.tolist()))
            if p.get('roll'):
                rows[-1]['roll_cw_deg'] = roll.degrees(p, times).tolist()
        record = dict(group=name, mark=mark, frames=[begin,at], options=rows)
        differs = any(not np.allclose(x, signatures[0], atol=1e-6, rtol=0)
                      for x in signatures[1:])
        if 'via' in mark:
            info, picks = via_report(mark, g['plans'], ts, begin, at, g['window'])
            record['via'] = info
            record['frames'].extend(picks)
            differs = differs or any(x['distinct_frames'] for x in info)
        if 'handoff' in mark:
            info, changed = handoff_report(mark, g['plans'], ts, at, g['window'])
            record['handoff'] = info
            record['frames'].extend(info['frames'])
            differs = differs or changed
        require(differs, f'No framing difference at declared beat {t}')
        records.append(record)
    return records


def alternatives(base, groups, video, pts):
    """Use base anchors, including a neighbouring key either side for PCHIP slopes."""
    b = checked_path(base, video, pts)
    times = [r[0] for r in base['keys']]
    ts = pts / Fraction(video['time_base']).denominator
    require(groups, 'No comparison windows')
    prev = -2
    result = {}
    for index, g in enumerate(groups, 1):
        name = f'{index:02d}'
        start, stop = g['span']
        i, j = times.index(start), times.index(stop)
        require(i < j and i >= prev + 2, f'{name}: order spans and leave a base key between them')
        prev = j
        left, right = times[max(i-1, 0)], times[min(j+1, len(times)-1)]
        mask = (ts >= left) & (ts < right)
        require(1 <= len(g['alternatives']) <= 25, f'{name}: supply 1–25 alternatives')
        paths, options = [b], [base]
        for n, opt in enumerate(g['alternatives'], 1):
            keys = (base['keys'][i+1:j] if 'roll' in opt and 'keys' not in opt
                    else shot_keys(opt['keys'], base['size']))
            opening = bool(i == 0 and keys and keys[0][0] == 0)
            require(all(start < k[0] < stop for k in keys[int(opening):]),
                    f'{name}/{n}: replace only interior keys or the opening at zero')
            marks = opt.get('checks', [])[:]
            require(all(start <= c['t'] < stop and c.get('until', c['t']) <= stop for c in marks),
                    f'{name}/{n}: local checks outside span')
            p = dict(base, keys=base['keys'][:i+1-int(opening)]+keys+base['keys'][j:],
                     checks=base.get('checks', []) + marks)
            try:
                if 'roll' in opt:
                    p['roll'] = roll.replace(base, g['span'], opt['roll'])
                box = checked_path(p, video, pts)
            except ValueError as exc:
                raise ValueError(f'{name}/{n}: {exc}') from exc
            require(np.allclose(b[~mask], box[~mask], atol=1e-6, rtol=0), 'Unshown change')
            require(not any(np.allclose(x[mask], box[mask], atol=1e-6, rtol=0) for x in paths),
                    f'{name}/{n}: duplicate trajectory')
            paths.append(box)
            options.append(p)
        result[name] = dict(span=g['span'], window=[left, right], plans=options)
    for item in beat_report(base, result, ts):
        group = result[item['group']]
        if 'handoff' in item:
            # Compare peers at the same PTS, never the motion within one take.
            first,last = item['handoff']['frames']
            samples = ts[first:last+1]
            crops = np.stack([roll.signature(p, samples, review.evaluate(p, samples))
                              for p in group['plans']])
            spread = np.ptp(crops, axis=0).max(axis=1)
            item['next_comparison'] = dict(max_edge_delta_px=float(spread.max()),
                                           distinct_frames=int((spread > 1e-6).sum()))
        group.setdefault('beats', []).append(item)
    return result


def transition_samples(times, beats):
    """Review the interval between the focus and handoff on the displayed clock."""
    picks = set()
    clock = np.asarray(times)
    for beat in beats:
        mark = beat['mark']
        if 'handoff' not in mark:
            continue
        start, stop = mark['t'], mark['handoff']['t']
        # Use real timestamps, even where the original frame rate changes.
        first, last = np.searchsorted(clock, [start, stop])
        if last <= first:
            continue
        targets = np.arange(start + .25, stop, .25)
        right = np.clip(np.searchsorted(clock, targets), first, last - 1)
        left = np.maximum(first, right - 1)
        indices = np.where(abs(clock[left]-targets) <= abs(clock[right]-targets), left, right)
        picks.update(indices.tolist())
    return sorted(picks)


def contact(src, dest, report, span, sar, beats=()):
    # Sample the rendered clips and the actual source at matching presentation times.
    labels = sorted(report['mapping'])
    begin, end = report['first_frame'], report['end_frame_exclusive']
    rows = {}
    with av.open(str(dest / 'A.mp4')) as r:
        times = [(f.pts+report['first_pts'])/report['clock_hz'] for f in r.decode(video=0)]
    require(len(times) == end-begin, 'Missing review frame')
    bounds = np.searchsorted(times, span)
    require(bounds[1] > bounds[0], 'No frame in span')
    count = min(14, max(7, int(np.ceil((span[1]-span[0])*1.4))))
    indices = np.linspace(bounds[0], bounds[1]-1, count).round().astype(int)
    extra = [j-begin for beat in beats for j in beat['frames'] if begin <= j < end]
    extra.extend(transition_samples(times, beats))
    indices = sorted(set([0, *indices, *extra, end-begin-1]))
    def cell(f, tag):
        w = min(384, 1536//(len(labels)+1))
        h = round(w * f.height / (f.width * float(sar)))
        a = cv2.resize(f.to_ndarray(format='bgr24'), (w, h), interpolation=cv2.INTER_AREA)
        a = cv2.copyMakeBorder(a, 22, 0, 0, 0, cv2.BORDER_CONSTANT)
        cv2.putText(a, tag, (6,16), cv2.FONT_HERSHEY_SIMPLEX, .48, (245,245,245), 1, cv2.LINE_AA)
        return a
    stamps = {round(times[i]*report['clock_hz']): i for i in indices}
    with av.open(str(src)) as r:
        r.seek(int(report['first_pts']), stream=r.streams.video[0], backward=True)
        for f in r.decode(video=0):
            if f.pts in stamps:
                i = stamps[f.pts]
                rows[i] = [cell(f, f'SRC  {times[i]:.2f}')]
            if len(rows) == len(indices):
                break
    for label in labels:
        with av.open(str(dest / (label+'.mp4'))) as r:
            for i, f in enumerate(r.decode(video=0)):
                if i in rows:
                    require(f.pts+report['first_pts'] in stamps and
                            stamps[f.pts+report['first_pts']] == i, 'Frame mismatch')
                    rows[i].append(cell(f, label))
    require(all(len(rows[i]) == len(labels)+1 for i in indices), 'Incomplete sheet')
    for k in range(0, len(indices), 6):
        sheet = np.vstack([np.hstack(rows[i]) for i in indices[k:k+6]])
        (dest/f'frames{k//6+1}.jpg').write_bytes(cv2.imencode('.jpg', sheet, [1,94])[1].tobytes())


def review_gaps(groups, ts):
    """Source frames between successive comparison windows, excluding head and tail."""
    previous = None
    for name, group in groups.items():
        left, right = group['window']
        if previous is not None:
            prev_name, end = previous
            i, j = np.searchsorted(ts, [end - 1e-10, left])
            if i < j:
                yield prev_name, name, end, left, int(j - i)
        previous = name, right


def build(src, basefile, groupfile, dest, dry=False):
    v, sar, pts, _, _ = full.inspect(src)
    base = read(basefile)
    groups = alternatives(base, read(groupfile), v, pts)
    print('Validated groups:', len(groups), flush=True)
    ts = pts / Fraction(v['time_base']).denominator
    for prev, nxt, start, stop, count in review_gaps(groups, ts):
        print(f"{prev} to {nxt}: {count} frames outside comparison clips "
              f"[{start:g}, {stop:g}) s. Review transitions in the merged cut.")
    for name,g in groups.items():
        for beat in g.get('beats', []):
            for area in beat.get('via', []):
                print(f"{name} @{beat['mark']['t']}: via {area['label']} differs on "
                      f"{area['distinct_frames']}/{area['checked']} frames, "
                      f"max crop edge delta {area['max_edge_delta_px']:.3f} source px "
                      f"at {area['peak_t']:.4f}s")
            if 'next_comparison' in beat:
                comp = beat['next_comparison']
                print(f"{name} @{beat['mark']['t']}: next action differs on "
                      f"{comp['distinct_frames']}/{beat['handoff']['checked']} frames, "
                      f"max crop edge delta {comp['max_edge_delta_px']:.3f} source px")
    if dry:
        return
    dest.mkdir(parents=True, exist_ok=False)
    public, private = dest/'blind', dest/'private'
    public.mkdir()
    private.mkdir()
    table = {}
    for name, g in groups.items():
        folder = private/name
        folder.mkdir()
        plans = []
        for j,p in enumerate(g['plans']):
            plans.append(folder/f'{j}.json')
            save(plans[-1], p)
        compare.compare(src, folder/'clips', plans, g['window'])
        report = read(folder/'clips/揭晓/核对.json')
        dst = public/name
        shutil.move(folder/'clips/看片', dst)
        contact(src, dst, report, g['span'], sar, g.get('beats', []))
        if g.get('beats'):
            save(folder/'beats.json', g['beats'])
        table[name] = dict(span=g['span'], window=g['window'],
                           labels={k:Path(row['plan']).stem for k,row in report['mapping'].items()})
        print('Ready', name, flush=True)
    save(private/'base.json', base)
    manifest = dict(version=2, source=sha(src), groups=table, files={
        p.relative_to(dest).as_posix():sha(p) for p in dest.rglob('*')
        if p.is_file() and p.suffix in ('.json','.mp4','.jpg')})
    template = {name:blank_vote(manifest, name) for name in table}
    save(public/'ballot.json', template)
    manifest['files']['blind/ballot.json'] = sha(public/'ballot.json')
    save(private/'manifest.json', manifest)


def identities(manifest, name):
    """Bind each label to what was viewed and what will be merged, without paths."""
    group = manifest['groups'][name]
    files = manifest['files']
    labels = group['labels']
    require(set(labels.values()) == {str(i) for i in range(len(labels))},
            f'{name}: inconsistent plan numbers')
    return {label:(files[f'private/{name}/{index}.json'], files[f'blind/{name}/{label}.mp4'])
            for label, index in labels.items()}


def blank_vote(manifest, name):
    group = manifest['groups'][name]
    identity = [manifest['version'], manifest['source'], name, group['span'], group['window'],
                identities(manifest, name)]
    data = json.dumps(identity, sort_keys=True, separators=(',', ':')).encode()
    return dict(review_id=hashlib.sha256(data).hexdigest(), choice='', reason='', cost='', viewing='')


def load_pack(dest):
    index = dest/'private/manifest.json'
    require(index.is_file(), 'Expected the full directory from audition build, including blind and '
            'private. A single-window compare folder has no merge ballot.')
    manifest = read(index)
    require(manifest.get('version') == 2,
            'Legacy vote pack without review IDs. Keep the original and rebuild for new votes.')
    for path, digest in manifest['files'].items():
        require(sha(dest/path) == digest, 'Changed pack: '+path)
    template = {name:blank_vote(manifest, name) for name in manifest['groups']}
    require(read(dest/'blind/ballot.json') == template, 'Changed pack: ballot or label map')
    return manifest, template


def check_vote(name, vote, group, template, *, partial=False):
    require(isinstance(vote, dict) and vote.get('review_id') == template['review_id'],
            f'{name}: vote does not match this group. Use its ballot or carry from the original pack.')
    choice = vote.get('choice')
    if partial and choice in ('', 'NONE'):
        return None
    origin = vote.get('carried_from')
    if origin is not None:
        require(isinstance(origin, dict) and origin.get('translated_to') == choice,
                f'{name}: carried vote was edited. Replace the row with a fresh decision.')
    require(isinstance(choice, str) and choice in group['labels'] and
            all(isinstance(vote.get(k), str) and vote[k].strip() for k in ('reason','cost')),
            f'{name}: unresolved vote, missing reason or cost')
    return choice


def carry(previous, ballot, current, output):
    """Keep a decision only when the entire comparison is equivalent up to relabeling."""
    old, original = load_pack(previous)
    new, pending = load_pack(current)
    votes = read(ballot)
    require(old['source'] == new['source'], 'Different sources. Review the new pack separately.')
    require(isinstance(votes, dict) and set(votes) == set(original), 'Missing or unexpected vote')
    kept = []
    for name, vote in votes.items():
        before = old['groups'][name]
        choice = check_vote(name, vote, before, original[name], partial=True)
        after = new['groups'].get(name)
        if not choice or not after or any(before[k] != after[k] for k in ('span', 'window')):
            continue
        first, last = identities(old, name), identities(new, name)
        by_content = {value:key for key, value in last.items()}
        if len(by_content) != len(last) or sorted(first.values()) != sorted(last.values()):
            continue
        translated = by_content[first[choice]]
        origin = dict(review_id=vote['review_id'], choice=choice)
        pending[name] = dict(vote, choice=translated,
                             review_id=pending[name]['review_id'],
                             carried_from=dict(origin, translated_to=translated),
                             notes_from=vote.get('notes_from', origin))
        if choice != translated:
            print(f'{name}: {choice} -> {translated}. Original comments retain their original labels.')
        kept.append(name)
    save(output, pending)
    print('Carried:', ', '.join(kept) or 'none')
    print('Review:', ', '.join(k for k in pending if k not in kept) or 'none')


def merge(src, dest, ballot, output):
    private = dest/'private'
    manifest, template = load_pack(dest)
    require(sha(src) == manifest['source'], 'Source changed')
    groups = manifest['groups']
    votes = read(ballot)
    require(isinstance(votes, dict) and set(votes) == set(groups), 'Missing or unexpected vote')
    choices = {name:check_vote(name, votes[name], g, template[name]) for name,g in groups.items()}
    v, _, pts, _, _ = full.inspect(src)
    ts = pts / Fraction(v['time_base']).denominator
    base = read(private/'base.json')
    expected = checked_path(base, v, pts).copy()
    moves = base.get('roll', [])
    keys = base['keys'][:]
    checks = base.get('checks', [])[:]
    for name, g in groups.items():
        choice = choices[name]
        p = read(private/name/(g['labels'][choice]+'.json'))
        start, stop = g['span']
        keys = ([k for k in keys if 0 < start and k[0] <= start]
                + [k for k in p['keys'] if (start == 0 or start < k[0]) and k[0] < stop]
                + [k for k in keys if k[0] >= stop])
        checks.extend(p.get('checks', [])[len(base.get('checks', [])):])
        a,b = g['window']
        mask = (ts >= a) & (ts < b)
        expected[mask] = checked_path(p, v, pts)[mask]
        if p.get('roll', []) != base.get('roll', []):
            selected = [m for m in p.get('roll', []) if start <= m[0][0] and m[-1][0] <= stop]
            moves = roll.replace(dict(base, roll=moves), g['span'], selected)
    chosen = dict(base, keys=keys, checks=checks)
    if moves or 'roll' in base:
        chosen['roll'] = moves
    actual = checked_path(chosen, v, pts)
    require(np.allclose(expected, actual, rtol=0, atol=1e-6), 'Merged trajectory differs from review')
    save(output, chosen)
    print(f'{len(groups)} winners, {len(pts)} frames matched; manual playback still required.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        'check/build SOURCE BASE GROUPS PACK | merge SOURCE PACK VOTES OUTPUT | '
        'carry OLD_PACK OLD_VOTES NEW_PACK DRAFT_VOTES'))
    parser.add_argument('mode', choices=['check','build','merge','carry'])
    parser.add_argument('files', type=Path, nargs=4)
    args = parser.parse_args()
    try:
        if args.mode == 'carry':
            carry(*args.files)
        elif args.mode == 'merge':
            merge(*args.files)
        else:
            build(*args.files, dry=args.mode=='check')
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(2, f'{args.mode}: {exc}\n')
