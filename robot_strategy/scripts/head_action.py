#!/usr/bin/env python3
"""默认仅预览。--run 只控制头部，不抢占控制权、不复位全身。"""
import argparse
import json
import sys
import time
import threading
import queue
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from robot_strategy.head_motion import HEAD_ACTIONS, segments


def plan(args, start):
    return list(segments(args.action, start, args.amplitude, args.seconds,
                         lively=getattr(args, 'lively', False),
                         card_target=getattr(args, 'card_target', None)))


def bounded(call, *args):
    # 超时后主流程停止发送；只读 RPC 的迟到响应不会恢复动作。
    results = queue.Queue()
    def worker():
        try:
            results.put((True, call(*args)))
        except Exception as exc:
            results.put((False, exc))
    threading.Thread(target=worker, daemon=True).start()
    try:
        ok, value = results.get(timeout=2)
    except queue.Empty:
        raise TimeoutError('只读服务调用超过 2 秒')
    if not ok:
        raise value
    return value


def execute(args):
    import rospy
    from bodyhub.msg import JointControlPoint
    from bodyhub.srv import SrvString, SrvTLSstring, SrvServoAllRead
    rospy.init_node('d_head_action', anonymous=True, disable_signals=True)
    prefix = '/MediumSize/BodyHub/'
    for name in ('GetStatus', 'GetMasterID', 'GetJointAngle'):
        rospy.wait_for_service(prefix + name, timeout=3)
    status = rospy.ServiceProxy(prefix + 'GetStatus', SrvString)
    owner = rospy.ServiceProxy(prefix + 'GetMasterID', SrvTLSstring)
    angles = rospy.ServiceProxy(prefix + 'GetJointAngle', SrvServoAllRead)
    def check(allow_running=False):
        current = bounded(status, 'get')
        if bounded(owner, 'get').data != 2:
            raise RuntimeError('控制 ID 不是 2，拒绝抢占')
        allowed = ('ready', 'pause', 'running') if allow_running else ('ready', 'pause')
        if current.data not in allowed or current.poseQueueSize or current.jointQueueSize:
            raise RuntimeError('状态不允许或存在全身队列：' + str(current))
        return current
    def read_head():
        values = list(bounded(angles, list(range(1, 23)), 22).getData)
        if len(values) != 22:
            raise RuntimeError('指令角缓存不是 22 维')
        return values[20:22]
    check()
    start = read_head()
    paths = plan(args, start)
    target = paths[-1][-1]
    publisher = rospy.Publisher(prefix + 'HeadPosition', JointControlPoint, queue_size=2)
    deadline = time.monotonic() + 3
    while publisher.get_num_connections() == 0:
        if time.monotonic() > deadline:
            raise TimeoutError('头部话题没有订阅者')
        time.sleep(.05)
    # 检查当前缓存稳定性；不能替代现场确认及排他调度。
    time.sleep(.3)
    if any(abs(a - b) > .2 for a, b in zip(start, read_head())):
        raise RuntimeError('头部缓存正在变化，请先停用其他头部控制')
    check()
    print(json.dumps({'status': 'started', 'action': args.action, 'start_cache': start,
                      'target_cache': target, 'executor_start_ms': time.time_ns() // 1_000_000},
                     ensure_ascii=False), flush=True)
    started = time.monotonic()
    deadline = started + sum(map(len, paths)) / 50 + 12
    feedback = []
    try:
        for number, points in enumerate(paths, 1):
            for i, point in enumerate(points):
                if rospy.is_shutdown() or time.monotonic() > deadline:
                    raise TimeoutError('动作被中断或超时')
                if i % 25 == 0:
                    check(allow_running=True)
                publisher.publish(JointControlPoint(positions=list(point), mainControlID=2))
                time.sleep(.02)
            # 逐段记录转折点，保留动作辨识度的核查依据。
            waypoint_deadline = min(deadline, time.monotonic() + 2)
            while time.monotonic() < waypoint_deadline:
                check(allow_running=True)
                cache = read_head()
                if all(abs(a - b) < .2 for a, b in zip(cache, points[-1])):
                    entry = {'segment': number, 'target': list(points[-1]), 'cache': cache}
                    feedback.append(entry)
                    print(json.dumps(dict(entry, status='waypoint_cache_reached'),
                                     ensure_ascii=False), flush=True)
                    break
                time.sleep(.05)
            else:
                raise TimeoutError('中间目标角未得到指令缓存确认')
        stable = 0
        while time.monotonic() < deadline:
            current = check(allow_running=True)
            final = read_head()
            matched = all(abs(a - b) < .2 for a, b in zip(final, target))
            stable = stable + 1 if current.data == 'pause' and matched else 0
            if stable >= 3:
                return {'status': 'controller_completed', 'action': args.action,
                        'final_cache': final, 'bodyhub_state': current.data,
                        'seconds': round(time.monotonic() - started, 3),
                        'waypoints': feedback,
                        'physical_verified': False}
            time.sleep(.1)
        raise TimeoutError('未得到稳定 pause 和目标指令角缓存反馈')
    finally:
        publisher.unregister()
        rospy.signal_shutdown('D 动作示例结束')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=HEAD_ACTIONS)
    parser.add_argument('--amplitude', type=float, default=None,
                        help='点头默认 15 度；摇头默认左右各 20 度')
    # 暂定测试值：正式交互须与 A 按台词和播报开始/结束反馈协调。
    parser.add_argument('--seconds', type=float, default=0.7,
                        help='普通动作每段 0.7 秒（更快更明显），后续须与语言协调；回正另行限速')
    parser.add_argument('--lively', action='store_true', help='点头、摇头使用待实机对照的短节拍')
    parser.add_argument('--card-target', nargs=2, type=float, metavar=('YAW', 'PITCH'),
                        help='看牌动作的绝对目标角，需现场标定')
    parser.add_argument('--run', action='store_true')
    args = parser.parse_args()
    if args.amplitude is None:
        args.amplitude = 20. if args.action == 'shake' else 15.
    try:
        if args.run:
            result = execute(args)
        else:
            paths = plan(args, (0., 0.))
            total = sum(map(len, paths))
            result = {'status': 'preview_only', 'trajectory_checked': True,
                      'action': args.action, 'frames': total,
                      'duration_nominal': total / 50, 'seconds_by_segment': [len(path) / 50 for path in paths],
                      'waypoints': [path[-1] for path in paths],
                      'note': '预览从零角开始，--run 按实际缓存重新规划'}
            if args.action in ('nod', 'shake') and not args.lively:
                result.update(amplitude=args.amplitude, seconds_per_segment=args.seconds)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc),
                          'physical_verified': False}, ensure_ascii=False), flush=True)
        return 1


if __name__ == '__main__':
    sys.exit(main())
