"""Optional clockwise picture rotation in display space. Boxes use coded pixel edges."""
from fractions import Fraction
import numpy as np
from scipy.interpolate import PchipInterpolator


def aspect(plan, stream=None):
    def parse(value):
        try:
            ratio = Fraction(str(value).replace(':', '/'))
            if ratio <= 0:
                raise ValueError()
            return ratio
        except (ZeroDivisionError, ValueError) as exc:
            raise ValueError('Use a positive pixel_aspect, e.g. 1:1') from exc
    sar = parse(plan.get('pixel_aspect', '1:1'))
    if stream is not None and (plan.get('roll') or 'pixel_aspect' in plan):
        native = stream.get('sample_aspect_ratio')
        if native in (None, 'N/A', '0:1'):
            native = '1:1'
        if sar != parse(native):
            raise ValueError(f'Plan pixel_aspect must match the source ({native})')
    value = float(sar)
    if not np.isfinite(value) or value == 0:
        raise ValueError('Pixel aspect is out of range')
    return value


def blocks(plan):
    seq = plan.get('roll', [])
    if not isinstance(seq, list):
        raise ValueError('roll must be a list of moves')
    stop = 0
    for group in seq:
        if not isinstance(group, list) or len(group) < 3 or any(
                not isinstance(k, list) or len(k) != 2
                or any(type(v) not in (int, float) for v in k) for k in group):
            raise ValueError('Each roll needs at least three [time, clockwise degrees] keys')
        t, a = np.asarray(group, dtype=float).T
        if not (np.isfinite([t, a]).all() and stop <= t[0] < t[-1] <= plan['duration']
                and (np.diff(t) > 0).all() and a[0] == a[-1] == 0):
            raise ValueError('Use finite, ordered, non-overlapping roll moves starting and ending level')
        stop = t[-1]
        yield t, a


def degrees(plan, times):
    times = np.asarray(times, dtype=float)
    result = np.zeros_like(times)
    for t, a in blocks(plan):
        mask = (times > t[0]) & (times < t[-1])
        if mask.any():
            # Padding keeps entry and exit velocity at zero without moving adjacent shots.
            path = PchipInterpolator(np.r_[t[0]-1, t, t[-1]+1], np.r_[0, a, 0])
            result[mask] = path(times[mask])
    return result


def points(rects):
    return np.asarray(rects, float)[..., [[0, 1], [2, 1], [2, 3], [0, 3]]]


def rotate(xy, boxes, angle, sar=1.0):
    center = (boxes[:, None, :2] + boxes[:, None, 2:]) * .5
    dx, dy = np.moveaxis(xy-center, -1, 0)
    a = np.radians(angle)[:, None]
    c, s = np.cos(a), np.sin(a)
    return center + np.stack((c*dx-s*dy/sar, s*dx*sar+c*dy), axis=-1)


def footprint(plan, times, boxes):
    """Location of the four displayed corners in the source."""
    return rotate(points(boxes), boxes, -degrees(plan, times), aspect(plan))


def signature(plan, times, boxes):
    return footprint(plan, times, boxes).reshape(len(boxes), 8)


def check(plan, times, boxes):
    corners = footprint(plan, times, boxes)
    bad = np.flatnonzero(((corners < -1e-6) | (corners > np.asarray(plan['size'])+1e-6)
                          | ~np.isfinite(corners)).any(axis=(1, 2)))
    if bad.size:
        raise ValueError(f'Rolled corner outside source at {times[bad[0]]:.6f}s')


def projected(rect, boxes, angle, sar=1.0):
    """Bounds of an action after rotation, on axes parallel to the displayed frame."""
    if not np.any(angle):
        return np.broadcast_to(np.asarray(rect, float), boxes.shape)
    xy = rotate(points(rect), boxes, angle, sar)
    return np.column_stack((xy.min(axis=1), xy.max(axis=1)))


def inverse(box, width, height, clockwise, sar=1.0):
    """Pixel-centred output-to-source matrix for OpenCV WARP_INVERSE_MAP."""
    left, top, right, bottom = box
    theta = np.radians(clockwise)
    c, s = np.cos(theta), np.sin(theta)
    m = np.array([[c, s/sar], [-s*sar, c]]) @ np.diag([(right-left)/width, (bottom-top)/height])
    center = np.array([left+right, top+bottom])*.5
    return np.column_stack((m, center-.5-m @ np.array([width*.5-.5, height*.5-.5])))


def replace(plan, span, moves):
    """Substitute complete moves inside a voting span without splitting another move."""
    start, stop = span
    retained = []
    for group in plan.get('roll', []):
        if group[-1][0] <= start or group[0][0] >= stop:
            retained.append(group)
        elif group[0][0] < start or group[-1][0] > stop:
            raise ValueError('Vote over a complete roll move, including its return')
    for ts, _ in blocks(dict(plan, roll=moves)):
        if ts[0] < start or ts[-1] > stop:
            raise ValueError('Alternative roll outside span')
    return sorted(retained+moves, key=lambda group: group[0][0])
