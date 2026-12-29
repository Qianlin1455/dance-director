"""Audit a director's phrase map and motion cues on actual plan frames."""
import argparse
import json
import subprocess as sp
from pathlib import Path

import numpy as np

import review
import roll
from review import require


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def runs(delta, positive, negative):
    signs = np.sign(delta[np.abs(delta) > 1e-8])
    changes = signs[np.r_[True, signs[1:] != signs[:-1]]] if signs.size else []
    return "".join(positive if s > 0 else negative for s in changes) or "停"


def sound_map(source, plan, score):
    """Locate listening windows. Meter the same source only once across plans."""
    import full
    import compare
    audio = full.inspect(source)[-1]
    sr = compare.sample_rate(audio)
    channels = int(audio[0][3])
    raw = sp.check_output(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(source),
                           "-map", "0:a:0", "-f", "f32le", "-"])
    samples = np.frombuffer(raw, dtype="<f4").reshape(-1, channels)
    length = audio[0][1]
    require(len(samples) >= length, "Decoded audio shorter than sample clock")
    out = []
    step = round(sr * .1)
    start = 0
    for item in score["phrases"]:
        end = item["until"]
        a, b = (round((plan["start"]+t)*sr) for t in (start, end))
        hi = min(length, b)
        row = dict(start=start, until=end, covered_s=round(max(0, hi-a)/sr, 6),
                   complete=hi == b)
        n = (hi-a)//step
        if n >= 1:
            block = samples[a:a+n*step].reshape(n,-1)
            power = np.mean(np.square(block), axis=1, dtype=np.float64)
            db = 10*np.log10(np.maximum(power, 1e-12))
            row.update(median_dbfs=round(float(np.median(db)), 2),
                       peak_block_dbfs=round(float(db.max()), 2),
                       peak_block_t=round((a+int(db.argmax())*step)/sr-plan["start"], 6)
                       if db.max() > -120 else None)
        out.append(row)
        start = end
    return out


def cue_report(cue, ts, changes):
    """A move has a preparation, a directed leg and a held landing."""
    mode = cue["mode"]
    require(mode in ("right", "left", "push", "yield", "hold"), "Unknown cue mode")
    a, b, c, d = cue["times"]
    require(0 <= a <= b < c < d, "Expected prepare <= launch < brake < release")
    i, end = np.searchsorted(ts, [a, d])
    # Use the frame on or just before launch and the first one on/after braking.
    # PCHIP keys need not coincide with source PTS.
    j = max(i, np.searchsorted(ts, b, side="right") - 1)
    k = np.searchsorted(ts, c)
    require(j < k and end - k >= 2, "Need movement and at least two landing frames")
    issues = []
    if mode in ("push", "yield"):
        for key in ("frontal_strike", "abrupt_stop", "source_allows"):
            if cue.get(key) is not True:
                issues.append("unconfirmed_" + key)
        if mode == "yield" and i == j:
            issues.append("no_pre_contact_frames")
    # delta[n] ends at frame n+1. Do not count the first step leaving the hold.
    def moving(block):
        return bool((np.abs(block) > 1e-8).any())
    active = None
    if mode == "hold":
        if moving(changes[i:end-1]):
            issues.append("not_still")
    else:
        col = 1 if mode in ("right", "left") else 0
        sign = 1 if mode in ("right", "push") else -1
        leg = changes[j:k, col] * sign
        steps = np.flatnonzero(abs(leg) > 1e-8)
        if len(steps):
            active = [float(ts[j+steps[0]]), float(ts[j+steps[-1]+1])]
            if steps[0] > 0:
                issues.append("late_launch")
            if steps[-1] < len(leg)-1:
                issues.append("early_brake")
        if leg.sum() <= 1e-8 or (leg < -1e-8).any():
            issues.append("missing_or_reversed")
        if moving(changes[k:end-1, col]):
            issues.append("drift_after_brake")
        if mode in ("push", "yield") and moving(changes[i:j, 0]):
            issues.append("early_zoom")
    peaks = []
    for col in range(3):
        ds = changes[i:end-1, col]
        rates = ds / np.diff(ts[i:end])
        n = int(np.argmax(abs(rates)))
        peaks.append(dict(t=float(ts[i+n+1]), rate=round(float(rates[n]), 6))
                     if moving(ds) else None)
    result = dict(cue=cue, issues=issues, directed_leg=active, peaks_zoom_pan_tilt=peaks,
                  landing_travel=np.abs(changes[k:end-1, :3]).sum(axis=0).round(6).tolist())
    if changes.shape[1] > 3:
        rates = changes[i:end-1, 3]/np.diff(ts[i:end])
        n = int(np.argmax(abs(rates)))
        result["peak_roll_cw_deg_per_s"] = (dict(t=float(ts[i+n+1]), rate=float(rates[n]))
                                            if moving(rates) else None)
        result["landing_roll_travel_deg"] = float(abs(changes[k:end-1, 3]).sum())
    return result


def audit(plan, score, ts, pts):
    boxes = review.evaluate(plan, ts)
    checks = review.examine(plan, ts, boxes, pts)
    span = boxes[:, 2:] - boxes[:, :2]
    center = (boxes[:, 2:] + boxes[:, :2]) / 2
    zoom = plan["size"][0] / span[:, 0]
    delta = np.column_stack((np.diff(np.log(zoom)),
                             2*np.diff(center, axis=0)/(span[1:] + span[:-1])))
    if plan.get("roll"):
        delta = np.column_stack([delta, np.diff(roll.degrees(plan, ts))])
    durations = np.diff(np.r_[ts, plan["duration"]])
    require(np.all(durations > 0), "Non-positive frame duration")
    phrases, repeats = [], {}
    start = 0
    for item in score["phrases"]:
        stop = item["until"]
        require(start < stop <= plan["duration"] and item["intent"].strip(),
                "Need ordered phrases with viewing intent")
        i, j = np.searchsorted(ts, [start, stop])
        require(j-i >= 2, "Phrase too short to measure")
        # Assign each step to its starting frame, including cross-boundary steps.
        steps = delta[i:j]
        still = np.max(abs(steps), axis=1) <= 1e-8
        intervals = durations[i:i+len(still)]
        pattern = runs(steps[:, 0], "推", "退")
        row = dict(phrase=item, start=start, digital_zoom=pattern,
                   pan=runs(steps[:, 1], "右", "左"),
                   zoom_range=[round(float(f(zoom[i:j])), 5) for f in (min, max)],
                   stationary_s=round(float(intervals[still].sum()), 4),
                   travel=np.abs(steps).sum(axis=0).round(6).tolist(),
                   previous_same_zoom=bool(phrases and phrases[-1]["digital_zoom"] == pattern))
        if plan.get("roll"):
            row["roll_cw_deg_travel"] = row["travel"].pop()
            row["roll"] = runs(steps[:, 3], "顺", "逆")
        if item.get("compare"):
            repeats.setdefault(item["compare"], []).append(
                dict(start=start, zoom=pattern, pan=row["pan"], intent=item["intent"]))
        phrases.append(row)
        start = stop
    require(start == plan["duration"], "Map must cover plan through exact end")
    cues = []
    for cue in score.get("cues", []):
        require(cue["times"][-1] <= start, "Cue outside plan")
        cues.append(cue_report(cue, ts, delta))
    return dict(frames=len(ts), checks=len(checks), failed=[c for c in checks if c["issues"]],
                phrases=phrases, comparisons=repeats, cues=cues)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("map", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("plans", type=Path, nargs="+")
    cli.add_argument("--sound", action="store_true",
                     help="Measure 100 ms RMS windows on a continuous local AAC track")
    args = cli.parse_args()
    score = read(args.map)
    first = read(args.plans[0])
    ts, pts, _ = review.clock(args.source, first)
    results = []
    for path in args.plans:
        p = read(path)
        require(all(p.get(k) == first.get(k) for k in ("start", "duration", "size", "fps", "checks")),
                "Compare the same source clock and the same protection checks")
        if p != first and ("roll" in p or "pixel_aspect" in p):
            review.clock(args.source, p)
        result = audit(p, score, ts, pts)
        result["plan"] = str(path)
        results.append(result)
    if args.sound:
        profile = sound_map(args.source, first, score)
        for result in results:
            result["sound"] = profile
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as fh:
        json.dump(results, fh, ensure_ascii=False, indent=2, allow_nan=False)
    for r in results:
        print(r["plan"], len(r["failed"]), "failed checks,",
              sum(bool(c["issues"]) for c in r["cues"]), "flagged cues")
    if any(r["failed"] or any(c["issues"] for c in r["cues"]) for r in results):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
