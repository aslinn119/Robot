"""头部轨迹规划；角度单位为度，限制为本次小幅试验边界。"""
import math


HEAD_ACTIONS = ('nod', 'shake', 'center', 'look_at_cards', 'think', 'celebrate')


def trajectory(action, start, amplitude=5.0, seconds=1.5, hz=50):
    return [point for segment in segments(action, start, amplitude, seconds, hz) for point in segment]


def segments(action, start, amplitude, seconds, hz=50, *, lively=False, card_target=None):
    if action not in HEAD_ACTIONS:
        raise ValueError('未知动作')
    # 回正单独允许从 ±30 度以内起步；普通动作仍要求 ±15 度。
    # 这些是示例操作边界，不是厂商标定的机械极限。
    limit = 30 if action in ('center', 'look_at_cards') else 15
    if len(start) != 2 or not all(math.isfinite(x) and abs(x) <= limit for x in start):
        raise ValueError('起始头部角超出本示例范围，须现场核查')
    max_amplitude = 20 if action == 'shake' else 15
    if not math.isfinite(amplitude) or not 0 < amplitude <= max_amplitude:
        raise ValueError('幅度超出本动作的试验范围')
    if not math.isfinite(seconds) or not 0.5 <= seconds <= 5 or hz != 50:
        raise ValueError('每段 0.5～5 秒，固定 50 Hz')
    start = tuple(start)
    yaw, pitch = start
    if action == 'center':
        # 三次平滑插值的峰值速度不超过 7.5 度/秒，且至少三秒。
        waypoints = [((0., 0.), max(3., max(map(abs, start)) / 5.))]
    elif action == 'look_at_cards':
        if card_target is None or len(card_target) != 2:
            raise ValueError('请提供现场标定的牌区水平角与俯仰角')
        duration = max(seconds, max(abs(a - b) for a, b in zip(start, card_target)) / 15.)
        waypoints = [(tuple(card_target), duration)]
    elif action == 'think':
        # 2026-12-10 选定 B 版（加强 glance）：yaw ±12、pitch +8、停留 0.6s，
        # 比原 ±8/+5/0.45 更明显，与点头（10°）区分、更有"思考"观感。
        glance = (yaw + (-12. if yaw > 0 else 12.), pitch + 8.)
        waypoints = [(glance, 0.65), (glance, 0.6), (start, 0.7)]
    elif action == 'celebrate':
        waypoints = [((yaw, pitch - 12.), 0.65), ((yaw, pitch - 4.), 0.45),
                     ((yaw, pitch - 9.), 0.4), (start, 0.65)]
    elif lively and action == 'nod':
        waypoints = [((yaw, pitch + 14.), 0.65), (start, 0.6),
                     ((yaw, pitch + 9.), 0.5), (start, 0.55)]
    elif lively and action == 'shake':
        waypoints = [((yaw + 13., pitch), 0.6), ((yaw - 13., pitch), 0.95),
                     ((yaw + 8., pitch), 0.75), (start, 0.55)]
    elif action == 'nod':
        waypoints = [((yaw, pitch + amplitude), seconds), (start, seconds)]
    else:
        waypoints = [((yaw + amplitude, pitch), seconds), ((yaw - amplitude, pitch), seconds), (start, seconds)]
    if any(not math.isfinite(y) or not math.isfinite(p) or abs(y) > 30 or abs(p) > 20
           for (y, p), _ in waypoints):
        raise ValueError('目标角超出本示例水平 ±30 度、俯仰 ±20 度边界')
    previous = start
    for target, duration in waypoints:
        count = round(duration * hz) if lively or action in ('think', 'celebrate', 'look_at_cards') else int(duration * hz)
        path = []
        for step in range(1, count + 1):
            t = step / count
            smooth = t * t * (3 - 2 * t)
            path.append(tuple(a + (b - a) * smooth for a, b in zip(previous, target)))
        yield path
        previous = target
