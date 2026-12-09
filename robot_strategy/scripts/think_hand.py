#!/usr/bin/env python3
"""思考动作：右手抬到脸旁（厂商贝塞尔引擎）→ 头部 glance → 右手收回。

默认只预览（不 import 厂商库、不驱动关节）。加 --run 才在机器人上执行。

设计（2026-12-09 复盘结论）：
- 只动右手、其余关节保持当前姿态：读当前 22 维 base，只改右臂 13/14/15，
  其余 19 维在关键帧里起点=终点，厂商贝塞尔对它们插值出恒值 → 纹丝不动，
  也不会出现偷笑式的全身抖动。
- 右手走 client_action.action()（厂商三次贝塞尔轨迹引擎，10ms 一帧），
  而不是 DirectMethod SetServoTarPosition 逐点直写（那是当天卡顿的根因）。
- 头思考的 glance 轨迹与执行全部内联在本文件（等价于 work tree 的
  head_motion think 分支 + head_action 的 HeadPosition 发布），
  因此不依赖 head_action.py / head_motion.py 的版本，旧仓库也能跑。
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

# 右臂三关节在 22 维列表里的下标：ID13/14/15 -> 下标 12/13/14。
RIGHT_ARM_IDX = (12, 13, 14)
# 偷笑（snicker）保持帧的右臂绝对角，作为"手到脸旁"的默认目标。
DEFAULT_TARGET = (-112.0, -66.0, -85.0)
# BodyHub standPos，仅用于离线预览展示，实机以 GetJointAngle 读到的当前值为准。
STAND = [0.0] * 12 + [0.0, -75.0, -10.0, 0.0, 75.0, 10.0] + [0.0, 0.0, 0.0, 0.0]
# 头思考 glance 的节拍（秒）：转眼、停留、回中。
GLANCE_WAYPOINTS = (0.65, 0.45, 0.7)


def raise_target(base, target=DEFAULT_TARGET):
    """返回"只把右臂 13/14/15 改到 target、其余保持 base"的 22 维姿态。"""
    if len(base) != 22 or not all(math.isfinite(x) for x in base):
        raise ValueError('起始关节缓存必须是 22 维有限值')
    if len(target) != 3 or not all(math.isfinite(x) for x in target):
        raise ValueError('右手目标必须是 3 个有限角度')
    raised = list(base)
    for index, value in zip(RIGHT_ARM_IDX, target):
        raised[index] = value
    return raised


def plan(base, target=DEFAULT_TARGET, up_ms=800, hold_ms=300, down_ms=800):
    """生成抬、收两段关键帧。其余关节在帧内保持 base 不变（起点=终点）。"""
    if not (100 <= up_ms <= 5000 and 0 <= hold_ms <= 5000 and 100 <= down_ms <= 5000):
        raise ValueError('时长需在 100～5000 毫秒（保持可为 0）')
    raised = raise_target(base, target)
    # 单帧交给 client_action.action：内部以当前姿态为起点，
    # planningBegin(当前, raised) 用 up_ms，随后 planningEnd 保持 hold_ms。
    return {
        'raise_frames': [(raised, up_ms, hold_ms)],
        'lower_frames': [(list(base), down_ms, 0)],
        'right_target': list(target),
        'up_ms': up_ms, 'hold_ms': hold_ms, 'down_ms': down_ms,
        'timeline_ms': up_ms + hold_ms + down_ms,
    }


def glance_segments(start, hz=50):
    """头思考 glance 的三段轨迹：转眼 -> 停留 -> 回中（smoothstep 插值）。"""
    if len(start) != 2 or not all(math.isfinite(x) for x in start):
        raise ValueError('起始头部角必须是 2 维有限值')
    yaw, pitch = start
    glance = (yaw + (-8.0 if yaw > 0 else 8.0), pitch + 5.0)
    waypoints = [(glance, GLANCE_WAYPOINTS[0]), (glance, GLANCE_WAYPOINTS[1]),
                 (tuple(start), GLANCE_WAYPOINTS[2])]
    previous = tuple(start)
    for target, duration in waypoints:
        count = round(duration * hz)
        path = []
        for step in range(1, count + 1):
            t = step / count
            smooth = t * t * (3 - 2 * t)
            path.append(tuple(a + (b - a) * smooth for a, b in zip(previous, target)))
        yield path
        previous = target


def preview(args):
    sample_glance = [seg[-1] for seg in glance_segments((0.0, 0.0))]
    return {
        'status': 'preview_only', 'action': 'think_hand',
        'right_target': list(args.target),
        'up_ms': args.up_ms, 'hold_ms': args.hold_ms, 'down_ms': args.down_ms,
        'timeline_ms': args.up_ms + args.hold_ms + args.down_ms,
        'sample_base_arms': STAND[12:18],
        'sample_raised_arms': raise_target(STAND, args.target)[12:18],
        'glance_waypoints': [list(p) for p in sample_glance],
        'glance_duration_s': sum(GLANCE_WAYPOINTS),
        'note': '实机以 GetJointAngle 读到的当前 22 维为准；只改右臂 13/14/15，'
                '其余关节保持当前值不动（关键帧内起点=终点）。',
    }


def execute(args):
    import threading
    import queue
    import rospy
    from bodyhub.msg import JointControlPoint
    from bodyhub.srv import SrvString, SrvTLSstring, SrvServoAllRead
    sys.path.insert(0, str(args.source_dir))
    from lejulib import node_initial, SetBodyhubTo_setStatus, client_action, finishsend

    node_initial(name='d_think_hand', stateJump=False)
    prefix = '/MediumSize/BodyHub/'
    for name in ('GetStatus', 'GetMasterID', 'GetJointAngle'):
        rospy.wait_for_service(prefix + name, timeout=3)
    status = rospy.ServiceProxy(prefix + 'GetStatus', SrvString)
    owner = rospy.ServiceProxy(prefix + 'GetMasterID', SrvTLSstring)
    angles = rospy.ServiceProxy(prefix + 'GetJointAngle', SrvServoAllRead)

    def bounded(call, *a):
        results = queue.Queue()

        def worker():
            try:
                results.put((True, call(*a)))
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

    def check(allow_running=False):
        current = bounded(status, 'get')
        if bounded(owner, 'get').data != 2:
            raise RuntimeError('控制 ID 不是 2，拒绝抢占')
        allowed = ('ready', 'pause', 'running') if allow_running else ('ready', 'pause')
        if current.data not in allowed or current.poseQueueSize or current.jointQueueSize:
            raise RuntimeError('状态不允许或存在队列：' + str(current))
        return current

    def read_head():
        values = list(bounded(angles, list(range(1, 23)), 22).getData)
        if len(values) != 22:
            raise RuntimeError('指令角缓存不是 22 维')
        return values[20:22]

    def run_glance():
        check()
        start = read_head()
        paths = list(glance_segments(start))
        target = paths[-1][-1]
        publisher = rospy.Publisher(prefix + 'HeadPosition', JointControlPoint, queue_size=2)
        deadline = time.monotonic() + 3
        while publisher.get_num_connections() == 0:
            if time.monotonic() > deadline:
                raise TimeoutError('头部话题没有订阅者')
            time.sleep(.05)
        time.sleep(.3)
        if any(abs(a - b) > .2 for a, b in zip(start, read_head())):
            raise RuntimeError('头部缓存正在变化，请先停用其他头部控制')
        check()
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
                waypoint_deadline = min(deadline, time.monotonic() + 2)
                while time.monotonic() < waypoint_deadline:
                    check(allow_running=True)
                    cache = read_head()
                    if all(abs(a - b) < .2 for a, b in zip(cache, points[-1])):
                        feedback.append({'segment': number, 'target': list(points[-1]), 'cache': cache})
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
                    break
                time.sleep(.1)
            else:
                raise TimeoutError('未得到稳定 pause 和目标指令角缓存反馈')
        finally:
            publisher.unregister()
        return feedback

    acquired = False
    raised = False
    lower_frames = None
    try:
        if SetBodyhubTo_setStatus(2) is not True:
            raise RuntimeError('未取得 ready 状态（控制 ID 不是 2 或状态不允许）')
        acquired = True
        base = list(bounded(angles, list(range(1, 23)), 22).getData)
        if len(base) != 22 or not all(math.isfinite(x) for x in base):
            raise RuntimeError('起始关节缓存无效')
        result = plan(base, args.target, args.up_ms, args.hold_ms, args.down_ms)
        lower_frames = result['lower_frames']
        print(json.dumps({'status': 'started', 'action': 'think_hand',
                          'right_target': result['right_target'],
                          'start_arms': [round(x, 1) for x in base[12:18]]},
                         ensure_ascii=False), flush=True)
        # 1) 右手抬到脸旁（厂商贝塞尔，其余关节保持当前值不动）
        client_action.action(result['raise_frames'])
        raised = True
        # 2) 头部思考 glance（smoothstep 50Hz）
        glance_feedback = run_glance()
        return {'status': 'controller_completed', 'action': 'think_hand',
                'right_target': result['right_target'],
                'glance_waypoints': glance_feedback,
                'physical_verified': False}
    finally:
        # 无论 glance 成功与否都尝试收手复位（记录 2026-12-09 第 4 节第 7 条）。
        if raised and lower_frames is not None:
            try:
                client_action.action(lower_frames)
            except Exception as exc:
                print(json.dumps({'status': 'warn',
                                  'message': '收手复位失败: %s' % exc},
                                 ensure_ascii=False), flush=True)
        if acquired:
            finishsend()
        rospy.signal_shutdown('思考动作结束')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--right-target', type=float, nargs=3, default=list(DEFAULT_TARGET),
                        metavar=('ID13', 'ID14', 'ID15'),
                        help='右臂绝对目标角（度），默认偷笑保持帧 -112 -66 -85')
    parser.add_argument('--up-ms', type=int, default=800, help='抬到位时长（毫秒）')
    parser.add_argument('--hold-ms', type=int, default=300, help='抬到位后保持（毫秒）')
    parser.add_argument('--down-ms', type=int, default=800, help='收回时长（毫秒）')
    parser.add_argument('--source-dir', type=Path, default=Path(
        '/home/lemon/robot_ros_application/catkin_ws/src/ros_actions_node/scripts'),
        help='厂商 SDK 目录')
    parser.add_argument('--run', action='store_true', help='现场确认后执行')
    args = parser.parse_args()
    args.target = tuple(args.right_target)
    try:
        result = execute(args) if args.run else preview(args)
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc),
                          'physical_verified': False}, ensure_ascii=False), flush=True)
        return 1


if __name__ == '__main__':
    sys.exit(main())
