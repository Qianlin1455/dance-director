"""Compare camera choices on one display clock. Observations never gate a render."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

import review
import roll
from review import require


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def spans(mask, times, ends):
    """Contiguous runs on a VFR clock, including the last displayed frame."""
    bounds = np.flatnonzero(np.diff(np.r_[False, mask, False])).reshape(-1, 2)
    return [{"start": float(times[i]), "until": float(ends[j-1]), "frames": int(j-i)}
            for i, j in bounds]


def describe(box, ref, times, ends, size, native, target, *, corners=None):
    """Show trade-offs without scoring movement or rejecting a soft close shot."""
    dims = (box[:, 2:] - box[:, :2]) * (np.asarray(native) / size)
    widths = dims[:, 0]
    delta = abs(box - ref).max(axis=1) if corners is None else abs(corners).max(axis=1)
    largest, tight = int(delta.argmax()), int(widths.argmin())
    rates = np.diff(np.log(widths)) / np.diff(times)

    def peak(direction):
        k = int(np.argmax(direction * rates))
        if direction * rates[k] > 1e-8:
            return dict(t=float(times[k+1]), log_width_per_s=float(rates[k]))
        return None

    changed = delta > 1e-5
    row = dict(changed=spans(changed, times, ends),
               max_edge_delta_px=round(float(delta[largest]), 5),
               largest_change_t=float(times[largest]) if changed.any() else None,
               peak_in=peak(-1), peak_out=peak(1),
               min_native_pixels=dims[tight].round(2).tolist(), tightest_t=float(times[tight]))
    if target is not None:
        up = (dims < np.asarray(target) - 1e-5).any(axis=1)
        row.update(upscale=spans(up, times, ends),
                   upscale_s=round(float((ends - times)[up].sum()), 6))
    return row


def media_info(path):
    import av
    with av.open(str(path)) as video:
        v = video.streams.video[0]
        require(v.duration is not None, "Need a known video endpoint")
        return ([v.codec_context.width, v.codec_context.height],
                v.time_base * v.duration, v.sample_aspect_ratio or 1)


def take(path, points):
    """Decode just the requested proof frames in display order. No frame-rate rounding."""
    import av
    with av.open(str(path)) as video:
        v = video.streams.video[0]
        ticks = [round(t / float(v.time_base)) for t in points]
        require(len(set(ticks)) == len(points), "Proof timestamp collision")
        frames = None
        prev = None
        for tick in ticks:
            # Sparse proof sheets should not require decoding a whole performance.
            if prev is None or (tick - prev) * v.time_base > 2:
                video.seek(tick, stream=v, backward=True)
                frames = video.decode(video=0)
            for frame in frames:
                require(frame.pts is not None, "Frame without PTS")
                if frame.pts < tick:
                    continue
                require(frame.pts == tick and not frame.is_corrupt, "Missing proof frame")
                yield frame.to_ndarray(format="bgr24")
                prev = tick
                break
            else:
                raise ValueError("Source ended before proof frame")


def proof(source, cut, paths, which, times, pts, folder, plans=None):
    """Keep the source and decoded delivery separate from the simulated crops."""
    size, _, sar = media_info(source)
    w = 448
    h = max(2, round(w * size[1] / (size[0] * float(sar))))

    def cell(image, label):
        strip = np.full((25, w, 3), 18, np.uint8)
        cv2.putText(strip, label, (6, 18), 0, .52, (240, 240, 240), 1, cv2.LINE_AA)
        return np.vstack([strip, cv2.resize(image, (w, h), interpolation=cv2.INTER_AREA)])

    videos = [take(source, pts[which])]
    if cut:
        videos.append(take(cut, pts[which]))
    for n, (i, *frames) in enumerate(zip(which, *videos, strict=True), 1):
        src = frames[0]
        cells = [cell(src, f"SRC   {pts[i]:.4f}s")]
        for j, path in enumerate(paths, 1):
            x, y, r, b = path[i]
            angle = roll.degrees(plans[j-1], times[i:i+1])[0] if plans else 0.
            matrix = roll.inverse(path[i], w, h, angle, float(sar))
            crop = cv2.warpAffine(src, matrix, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
            cells.append(cell(crop, f"PLAN {j}   {times[i]:.4f}s   {size[0]/(r-x):.2f}x"))
        if cut:
            cells.append(cell(frames[1], f"CUT   {pts[i]:.4f}s"))
        ok, jpg = cv2.imencode(".jpg", np.hstack(cells), [1, 94])
        require(ok, "Could not encode proof")
        (folder / f"frame-{n:03d}.jpg").write_bytes(jpg.tobytes())


def replay(source, folder, plans, *, watch=None, native=None, target=None, window=None,
           at=None, cut=None):
    if folder.exists():
        raise FileExistsError(folder)
    data = [read(path) for path in plans]
    first = data[0]
    size, duration = first["size"], first["duration"]
    require(first["fps"] == "source_pts" and all(
        all(p[k] == first[k] for k in ("size", "fps", "start", "duration")) for p in data),
        "Use the same source_pts clock, origin, duration and plan coordinates")
    ts, pts, _ = review.clock(source, first)
    for p in data[1:]:
        if 'roll' in p or 'pixel_aspect' in p:
            roll.aspect(p, {'sample_aspect_ratio': str(media_info(source)[2])})
    native = native or size
    require(min(native) > 0 and native[0]*size[1] == native[1]*size[0],
            "Native size must be proportional to the uncropped planning image")
    if cut:
        cut_size, cut_end, cut_sar = media_info(cut)
        _, source_end, source_sar = media_info(source)
        _, ct, _ = review.clock(cut, dict(first, size=cut_size, roll=[], pixel_aspect=str(cut_sar)))
        require(source_end == cut_end and len(ct) == len(pts)
                and np.allclose(ct, pts, atol=1e-9, rtol=0), "Different video clocks or endpoints")
        require(cut_size[0]*cut_sar*size[1] == size[0]*source_sar*cut_size[1],
                "Different display aspect ratios")
        require(target is None or list(target) == cut_size, "Target differs from supplied cut")
        target = cut_size
    require(target is None or min(target) > 0, "Expected positive delivery size")
    start, end = window or (0, duration)
    require(0 <= start < end <= duration, "Invalid plan window")
    ids = (ts >= start) & (ts < end)
    times = ts[ids]
    require(len(times) >= 2, "Select at least two displayed frames")
    ends = np.minimum(np.r_[ts[1:], duration][ids], end)
    marks = read(watch) if watch else []
    if isinstance(marks, dict):
        marks = marks["checks"]
    require(isinstance(marks, list), "Expected observation list or plan with checks")
    require(all(start <= t < end for t in at or ()), "Proof time outside window")
    which = sorted(set(review.sample(times, t, duration) for t in at or ()))
    paths = [review.evaluate(p, ts)[ids] for p in data]
    rows = []
    initial = roll.signature(first, times, paths[0])
    for path, plan, box in zip(plans, data, paths, strict=True):
        corners = roll.signature(plan, times, box)
        row = describe(box, paths[0], times, ends, size, native, target, corners=corners-initial)
        row.update(plan=str(path), observations=review.examine(
            dict(plan, checks=marks), times, box, pts[ids], [start, end]))
        row["framing"] = []
        for i in which:
            l, top, r, bottom = box[i]
            row["framing"].append(dict(t=float(times[i]), zoom=float(size[0]/(r-l)),
                center=[float((l+r)/2), float((top+bottom)/2)],
                relative_scale=float((paths[0][i,2]-paths[0][i,0])/(r-l))))
            if plan.get('roll'):
                row["framing"][-1]["roll_cw_deg"] = float(roll.degrees(plan, times[i:i+1])[0])
        rows.append(row)
    result = dict(source=str(source), cut=str(cut) if cut else None, window=[start, end],
                  size=size, native=native, target=target, frames=len(times), plans=rows,
                  proof_times=times[which].tolist(), proof_source_pts=pts[ids][which].tolist())
    folder.mkdir(parents=True, exist_ok=False)
    if which:
        proof(source, cut, paths, which, times, pts[ids], folder, data)
    (folder/"replay.json").write_text(json.dumps(result, indent=2, ensure_ascii=False,
                                                 allow_nan=False), encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("plans", type=Path, nargs="+")
    parser.add_argument("--watch", type=Path, help="Common source observations, independent of plan checks")
    parser.add_argument("--native", nargs=2, type=int, metavar=("W", "H"))
    parser.add_argument("--target", nargs=2, type=int, metavar=("W", "H"))
    parser.add_argument("--cut", type=Path, help="Full-length delivery on the original video clock")
    parser.add_argument("--window", nargs=2, type=float, metavar=("FROM", "TO"))
    parser.add_argument("--at", nargs="+", type=float, help="Proof frames in plan seconds")
    report = replay(**vars(parser.parse_args()))
    for row in report["plans"]:
        print(row["plan"], "smallest native crop", row["min_native_pixels"],
              "upscale seconds", row.get("upscale_s"), "push/retreat", row["peak_in"], row["peak_out"])
