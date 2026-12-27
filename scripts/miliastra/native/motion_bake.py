"""Reduce sampled rigid transforms to synchronous native path movers.

Inputs and playback use world translation followed by local YXZ Euler offsets.
Euler deltas stay unwrapped so a whole turn cannot disappear. The sum of the
three absolute axis errors also bounds the orientation error in degrees.
"""

import math
import struct
from bisect import bisect_left

from miliastra.native.motion import LOOPS, _fields
from miliastra.native.scene import FLOAT32_MAX, vector

OPTIONS = ('loop', 'position_error_m', 'rotation_error_deg')
ZERO = (0.0,) * 6
MAX_STEPS = 20
MAX_ANGLE = 170
MAX_SECONDS = 600
MAX_SAMPLES = 100_000


def options(spec, label):
    loop = spec.get('loop', 'once')
    if loop not in LOOPS:
        raise ValueError(label + '.loop 只能是 once、bounce 或 restart')
    limits = (spec.get('position_error_m', 0.03), spec.get('rotation_error_deg', 0.5))
    for key, value in zip(OPTIONS[1:], limits):
        if type(value) not in (int, float) or not 0 < value <= FLOAT32_MAX:
            raise ValueError(f'{label}.{key} 须为有限正数')
    return loop, limits


def _triple(value, label):
    # Check the native range now but keep doubles until measuring the encoder's error.
    vector(value, label)
    return tuple(map(float, value))


def frames(rows, label):
    if not isinstance(rows, list) or not 2 <= len(rows) <= MAX_SAMPLES:
        raise ValueError(f'{label} 需要 2 到 {MAX_SAMPLES} 帧')
    times, values = [], []
    for i, row in enumerate(rows):
        key = f'{label}[{i}]'
        _fields(row, ('time_s', 'position_m', 'rotation_deg'), ('time_s',), key)
        t = row['time_s']
        if (type(t) not in (int, float) or not 0 <= t <= MAX_STEPS * MAX_SECONDS
                or times and t <= times[-1]):
            raise ValueError(f'{key}.time_s 须严格递增，总时长不超过 12000 秒')
        pose = (_triple(row.get('position_m', ZERO[:3]), key + '.position_m')
                + _triple(row.get('rotation_deg', ZERO[:3]), key + '.rotation_deg'))
        if not i and (t != 0 or any(pose)):
            raise ValueError(f'{key} 首帧时间、相对位移和转角都须为零，初始姿态写在物件上')
        times.append(float(t))
        values.append(pose)
    return times, values


def _lerp(a, b, f):
    return tuple(x + (y - x) * f for x, y in zip(a, b))


def sample(track, time):
    times, poses = track
    i = bisect_left(times, time)
    if i == len(times):
        return poses[-1]
    if times[i] == time:
        return poses[i]
    return _lerp(poses[i - 1], poses[i], (time - times[i - 1]) / (times[i] - times[i - 1]))


def _angle(a, b):
    return sum(abs(x - y) for x, y in zip(a[3:], b[3:]))


def timeline(tracks, *, rig=False):
    """Include every key and sample curved pivot arcs between local poses."""
    keys = sorted({t for times, _ in tracks.values() for t in times})
    times = [0.0]
    for a, b in zip(keys, keys[1:]):
        arc = sum(_angle(sample(track, a), sample(track, b)) for track in tracks.values())
        # Keep long native legs and whole turns representable even for sparse inputs.
        n = max(1, math.ceil((b - a) / MAX_SECONDS), math.ceil(arc / MAX_ANGLE))
        if rig and arc:
            n = max(n, math.ceil((b - a) * 30), math.ceil(arc / 2))
        if (len(times) + n) * len(tracks) > MAX_SAMPLES:
            raise ValueError('动作采样超过预算，请减少部件、帧数或旋转圈数')
        for i in range(1, n):
            t = a + (b - a) * i / n
            if not times[-1] < t < b:
                raise ValueError('关键帧时间过近，无法为旋转插入采样点')
            times.append(t)
        times.append(b)
    return times


def _error(a, b):
    return math.dist(a[:3], b[:3]), _angle(a, b)


def _split(times, tracks, start, end, limits):
    a, b = times[start], times[end]
    if b - a > MAX_SECONDS or any(_angle(p[start], p[end]) > MAX_ANGLE for p in tracks.values()):
        if end == start + 1:
            raise ValueError('动作相邻采样跨度过大，请加密原始关键帧或调整旋转轴')
        return min(range(start + 1, end), key=lambda k: abs(times[k] - (a + b) / 2))
    worst, split = 1.0, None
    for k in range(start + 1, end):
        f = (times[k] - a) / (b - a)
        for poses in tracks.values():
            dp, dr = _error(poses[k], _lerp(poses[start], poses[end], f))
            score = max(dp / limits[0], dr / limits[1])
            if score > worst:
                worst, split = score, k
    return split


def native_step(pose, seconds, label):
    elapsed, = struct.unpack('<f', struct.pack('<f', seconds))
    if not 0 < elapsed <= MAX_SECONDS:
        raise ValueError(label + ' 路点时长无法以原生精度表示')
    return {'position_m': vector(pose[:3], label), 'rotation_deg': vector(pose[3:], label),
            'seconds': elapsed}


def _measure(times, poses, steps):
    # Compare at both sets of breakpoints, including the effect of float32 time drift.
    knots, values = [0.0], [ZERO]
    for step in steps:
        knots.append(knots[-1] + step['seconds'])
        values.append(tuple(step['position_m'] + step['rotation_deg']))
    dp = dr = 0.0
    for time in [*times, *knots]:
        p, r = _error(sample((times, poses), time), sample((knots, values), time))
        dp, dr = max(dp, p), max(dr, r)
    return {'samples': len(times), 'waypoints': len(steps), 'duration_s': knots[-1],
            'max_position_error_m': dp, 'max_rotation_error_deg': dr}


def reduce_tracks(times, tracks, loop, limits, label):
    """Split the worst residual across all parts, retaining one shared clock."""
    keys, todo = [0], [(0, len(times) - 1)]
    while todo:
        start, end = todo.pop()
        split = _split(times, tracks, start, end, limits)
        if split is None:
            keys.append(end)
        else:
            todo.extend(((split, end), (start, split)))
        if len(keys) - 1 + len(todo) > MAX_STEPS:
            raise ValueError(f'{label} 在指定误差下烘焙超过 20 个路点，请简化动作或调整误差')
    paths, reports = {}, {}
    for name, poses in tracks.items():
        steps = [native_step(poses[j], times[j] - times[i], label) for i, j in zip(keys, keys[1:])]
        report = _measure(times, poses, steps)
        if report['max_position_error_m'] > limits[0] or report['max_rotation_error_deg'] > limits[1]:
            raise ValueError(f'{label} 的 {name} 写为原生浮点数后超出误差，请调整帧时间或误差')
        paths[name] = {'waypoints': steps, 'loop': loop}
        reports[name] = report
    return paths, reports


def bake(spec, label='motion.bake'):
    """Return a native path spec and the errors at the input and encoded key times."""
    _fields(spec, ('frames', *OPTIONS), ('frames',), label)
    loop, limits = options(spec, label)
    track = frames(spec['frames'], label + '.frames')
    times = timeline({'body': track})
    paths, reports = reduce_tracks(times, {'body': [sample(track, t) for t in times]}, loop, limits, label)
    return paths['body'], reports['body']
