#!/usr/bin/env python3
"""保留原版全身姿态的游戏动作。默认预览，不导入厂商执行库。"""
import argparse
import ast
import hashlib
import json
import math
import sys
import time
from pathlib import Path


EXPRESSIONS = {
    'think': ('head_toward_face', 4000, '思考结束，抬头看向玩家再提问'),
    'win': ('snicker', 5000, '胜局后做一次偷笑动作'),
    'win_fast': ('snicker', 4560, '胜局偷笑，复用 12 月 3 日现场通过的加快节拍'),
    'bow_taught': ('bow', 4100, '手摆示教髋部配合低头行礼'),
    'bow_brisk': ('bow', 4100, '浅屈膝配合明显低头，连贯行礼'),
    'bow_lean': ('bow', 5900, '浅屈膝、髋部前倾试验'),
    'bow_deeper': ('bow', 9100, '保留上一版手臂姿态，加深俯身'),
    'bow_trial': ('bow', 8300, '胸前收手后俯身行礼'),
    'lose': ('bow', 4100, '败局使用手摆示教鞠躬'),
}
DEMO_SHA256 = '2904b20f36859847d0b2a0a65a68fbf1aebab4ace4f87f0ed13514aaeda02d5b'
WIN_FAST_TIMES_MS = (1000, 1300, 420, 420, 420, 1000)
STRETCH_SHA256 = 'ca5cf2f0cb01d37f8d1486154a97ba215b6f2ca62c25dfc1f0b4b9c63475575a'
ARM_GESTURES = {'greet': ('anthropomorphic_speech', 2500), 'win_open': ('伸展手臂.py', 2500)}

# 双手举高欢呼：厂商没有现成的"双手同时举高"帧（举手.py 是单手，伸展手臂.py 是向两侧张开），
# 因此按教材 6.1.2 的肩侧上举范围（左臂 [0,128]、右臂 [-128,0]，绕 x，负值向上）给对称目标，
# 只作用于手臂 13～18，腿和头部沿用当前游戏基姿态。
# ID13/16 是左右肩侧举轴这一判断来自两条线索：举手.py 的关键关节是 ID13 且关键角为 -150°，
# 与教材"右肩负方向为向上"一致；左臂对称取 ID16。**上机第一步必须先做小角度核对（--raise-deg 20）。**
CHEER_ARM_IDS = (13, 14, 15, 16, 17, 18)
# 回正腿部（实机读取 12-10：膝盖屈 34.5°，自然站姿）与站直腿部（膝盖伸直）。
# 关节顺序 ID1-12：ID3 右髋/ID4 右膝/ID5 右踝、ID9 左髋/ID10 左膝/ID11 左踝。
# 屈膝 50°（比回正 34.5° 稍深，不深蹲）；厂商限速 0.2°/ms 下 50° 不超限，能与举手尽量同步。
RELAX_LEGS = [0.0, -2.6, 28.0, -50.0, -22.0, -2.6, 0.0, 2.6, -28.0, 50.0, 22.0, 2.6]
STAND_LEGS = [0.0] * 12
# 起止用回正的屈膝姿态（不是伸直）；举臂帧膝盖伸直，靠膝盖屈伸制造"一跳一跳"。
CHEER_STAND = list(RELAX_LEGS) + [0.0, -75.0, -10.0, 0.0, 75.0, 10.0] + [0.0, 0.0, 0.0, 0.0]
# 肩对称 ±135（而非 ±150）：实机 offset.yaml 右肩 servoOffset=-190、左肩 +85 不对称，
# 且 bodyhub 先 limit 再加 offset，±150 加 offset 后编码器为 -62/4053，超 [0,4095] 回绕导致反向。
# 安全前抬上限：右肩 -140.5、左肩 +148.6，对称取 ±135 留余量。肘 -70/+70、腕 -10/+10 均在安全范围。
CHEER_UP = list(STAND_LEGS) + [-135.0, -70.0, -10.0, 135.0, 70.0, 10.0] + [0.0, 0.0, 0.0, 0.0]


def cheer_frames(up_ms=1050, hold_ms=300, down_ms=800):
    """欢呼节奏：先屈膝(腿先动) → 举手站直(跳起) → 屈膝回落 → 再跳 → 屈膝放下。腿先动、手跟上。
    up_ms=1050 让举手 135° 峰值速度 0.193°/ms 低于厂商限速 0.2°/ms，与膝盖同步到位、不被减速。"""
    arms_stand = CHEER_STAND[12:18]
    arms_up = CHEER_UP[12:18]
    head = [0.0, 0.0, 0.0, 0.0]
    squat = list(RELAX_LEGS) + list(arms_stand) + head        # 屈膝 50°（先动腿）
    jump = list(STAND_LEGS) + list(arms_up) + head            # 站直 + 举臂（跳起）
    relax_up = list(RELAX_LEGS) + list(arms_up) + head        # 屈膝 + 手仍举
    relax = list(RELAX_LEGS) + list(arms_stand) + head        # 屈膝 + 手放下
    return [(squat, 400, 0),          # 先动腿：屈膝 50°
            (jump, up_ms, hold_ms),    # 第 1 跳：举手的同时站直
            (relax_up, 500, 100),      # 屈膝，手仍举
            (jump, 600, 200),          # 第 2 跳：举手的同时站直
            (relax, down_ms, 0)]       # 屈膝回正 + 手放下
CHEER_ELBOW_IDS = (15, 18)
CHEER_MAX_DEG = 120.


def cheer_plan(raise_deg=100., elbow_deg=0., hold_ms=900, pump=0,
               shoulder_ids=(13, 16), flipped=False):
    """双手举高的手臂计划。返回结构同 arm_plan 的 arm_offsets（相对当前手臂角）。"""
    if not 0 < raise_deg <= CHEER_MAX_DEG:
        raise ValueError('举臂幅度必须在 0～120 度之间')
    if not 0 <= elbow_deg <= 40:
        raise ValueError('肘部弯曲幅度必须在 0～40 度之间')
    if not 0 <= hold_ms <= 3000:
        raise ValueError('保持时间必须在 0～3000 毫秒之间')
    if pump not in (0, 1):
        raise ValueError('pump 只能是 0 或 1')
    right, left = (int(x) for x in shoulder_ids)
    if (right, left) not in ((13, 16), (14, 17)):
        raise ValueError('肩部关节对只支持 13/16 或 14/17（13～18 为双臂）')
    sign = 1. if flipped else -1.
    up = [0.] * 6
    up[right - 13] = sign * float(raise_deg)
    up[left - 13] = -sign * float(raise_deg)
    up[CHEER_ELBOW_IDS[0] - 13] = -float(elbow_deg)
    up[CHEER_ELBOW_IDS[1] - 13] = float(elbow_deg)
    stages = [(list(up), 700, 0)]
    if pump:
        # 举高后小幅回落再举回，模拟欢呼时的手部抖动；回落点仍在同一抬臂方向上。
        stages.append(([a * 0.8 for a in up], 250, 0))
    stages.append((list(up), 250, hold_ms))
    stages.append(([0.] * 6, 700, 0))
    return dict(action='win_cheer', preset='explicit_shoulder_lift', source='built-in',
                source_checked=True, arm_joint_ids=list(CHEER_ARM_IDS), raise_deg=raise_deg,
                elbow_deg=elbow_deg, hold_ms=hold_ms, pump=pump,
                shoulder_ids=[right, left], flipped=bool(flipped),
                timeline_end_ms=sum(move + hold for _, move, hold in stages),
                arm_offsets=stages)


def demo_class(source):
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != DEMO_SHA256:
        raise ValueError('DemoFrame 与已盘点版本不同，请先核对原动作')
    return next(n for n in ast.parse(raw.decode('utf-8-sig')).body
                if isinstance(n, ast.ClassDef) and n.name == 'DemoFrame')


def demo_frames(cls, preset):
    frames = next(ast.literal_eval(n.value) for n in cls.body if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == preset for t in n.targets))
    if not frames or any(len(f) != 3 or len(f[0]) != 22 for f in frames):
        raise ValueError('DemoFrame 格式与全身动作入口不匹配')
    return frames


def expression_plan(action, source_dir, run=False):
    preset, duration, meaning = EXPRESSIONS[action]
    source = source_dir / 'action' / 'demo_frame.py'
    result = dict(action=action, preset=preset, meaning=meaning,
                  timeline_end_ms=duration, source=str(source), source_checked=False)
    if not run and not source.exists():
        return result
    cls = demo_class(source)
    frames = demo_frames(cls, preset)
    if action == 'win_fast':
        if len(frames) != len(WIN_FAST_TIMES_MS):
            raise ValueError('胜局偷笑帧数与现场节拍不匹配')
        frames = [(pose, duration_ms, hold_ms)
                  for (pose, _, hold_ms), duration_ms in zip(frames, WIN_FAST_TIMES_MS)]
    if action == 'lose':
        action = 'bow_taught'
    if action in ('bow_trial', 'bow_deeper', 'bow_lean', 'bow_brisk', 'bow_taught'):
        def last_pose(name):
            assignment = next(n for n in cls.body if isinstance(n, ast.Assign)
                              and any(isinstance(t, ast.Name) and t.id == name for t in n.targets))
            return ast.literal_eval(assignment.value)[-1][0]

        base = list(frames[0][0])
        gathered = base.copy()
        gathered[12:18] = last_pose('hug')[12:18]
        bowed = gathered.copy()
        bend = last_pose('bend_over')
        bowed[:12] = bend[:12]
        bowed[21] = bend[21]
        frames = [(base, 1500, 0), (gathered, 1500, 0), (bowed, 1800, 0),
                  (bowed, 700, 0), (gathered, 1500, 0), (base, 1300, 0)]
        result['preset'] = 'bow + hug + bend_over'
        if action == 'bow_deeper':
            # 增加对称髋屈目标，保留膝踝支撑姿态；躯干实际倾角待现场观察。
            deeper = bowed.copy()
            deeper[2] += 5
            deeper[8] -= 5
            frames = [(base, 1500, 0), (gathered, 1500, 0), (deeper, 2200, 0),
                      (deeper, 700, 0), (gathered, 1900, 0), (base, 1300, 0)]
        if action in ('bow_lean', 'bow_brisk', 'bow_taught'):
            # 保留双臂端点，减小屈膝和低头；实际躯干倾角由现场侧视核对。
            lean = gathered.copy()
            lean[:12] = [0, 0, 15, -10, -5, 0, 0, 0, -15, 10, 5, 0]
            lean[21] = 3
            # 手臂和髋部同步，沿用厂商贝塞尔插值，最低点不另加停顿。
            frames = [(base, 1300, 0), (lean, 2300, 0), (base, 2300, 0)]
            if action in ('bow_brisk', 'bow_taught'):
                if action == 'bow_taught':
                    # teach-kBTQmo：取两次编码器读数之差，施加到游戏基姿态。
                    lean[:12] = base[:12]
                    lean[2] += 18.90625
                    lean[8] -= 17.5
                lean[21] = 15
                frames = [(base, 1000, 0), (lean, 1500, 0), (base, 1600, 0)]
    return dict(result, source_checked=True, frames=list(frames))


def read_frames(source, variable):
    raw = source.read_bytes()
    tree = ast.parse(raw.decode('utf-8-sig'))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == variable for t in node.targets):
            return ast.literal_eval(node.value), hashlib.sha256(raw).hexdigest()
    raise ValueError('原版动作变量不存在，不能猜测生成')


def arm_plan(action, source_dir, run=False):
    preset, duration = ARM_GESTURES[action]
    source = source_dir / ('action/demo_frame.py' if action == 'greet' else preset)
    result = dict(action=action, preset=preset, source=str(source), source_checked=False,
                  timeline_end_ms=duration, arm_joint_ids=list(range(13, 19)))
    if not run and not source.exists():
        return result
    if action == 'greet':
        strokes = demo_frames(demo_class(source), preset)
        base = strokes[0][0][12:18]
        offsets = [[a - b for a, b in zip(frame[0][12:18], base)] for frame in strokes[1:-1]]
        timings = [(750, 0), (450, 0), (450, 0)]
        rest = (850, 0)
        if len(offsets) != len(timings):
            raise ValueError('讲话手势的帧数与盘点记录不同')
    else:
        bezier, digest = read_frames(source, 'u4f38u5c55u624bu81c2_frames')
        if digest != STRETCH_SHA256:
            raise ValueError('伸展手臂源码与盘点版本不同')
        keys = [bezier[str(j)] for j in range(13, 19)]
        offsets = [[track[0][0][1] - track[-1][0][1] for track in keys]]
        timings = [(1000, 400)]
        rest = (1100, 0)
    peak = max(abs(angle) for offset in offsets for angle in offset)
    if peak == 0 or not math.isfinite(peak):
        raise ValueError('未提取到有效的手臂差分')
    scale = min(1., 30. / peak)
    stages = [(list(round(angle * scale, 2) for angle in offset), move, hold)
              for offset, (move, hold) in zip(offsets, timings)]
    stages.append(([0.] * 6, *rest))
    return dict(result, source_checked=True, arm_offsets=stages)


def arm_frames(arm_offsets, base):
    if len(base) != 22 or not all(map(math.isfinite, base)):
        raise ValueError('起始关节缓存不完整')
    # SDK 仍接收 22 维目标，只有手臂目标从当前缓存发生变化。
    return [(list(base[:12]) + [a + b for a, b in zip(base[12:18], offset)] + list(base[18:]), move, hold)
            for offset, move, hold in arm_offsets]


def plan(action, source_dir, cycles=2, beat_ms=500):
    if type(cycles) is not int or not 1 <= cycles <= 3:
        raise ValueError('试验次数限定 1～3 次')
    if type(beat_ms) is not int or not 400 <= beat_ms <= 1000:
        raise ValueError('每段暂限 400～1000 毫秒；后续与语音协调')
    if action == 'nod':
        source = source_dir / '点头.py'
        original, digest = read_frames(source, 'u70b9u5934_frames')
        if set(original) != set(map(str, range(1, 23))):
            raise ValueError('原版点头不是预期的 22 关节结构')
        base = [original[str(i)][-1][0][1] for i in range(1, 23)]
        peak = [original[str(i)][0][0][1] for i in range(1, 23)]
        if peak[20:] != [0, 20] or base[20:] != [0, 0] or peak[:20] != base[:20]:
            raise ValueError('原版点头轨迹已变更，需重新检查')
        poses = [base] + [p for _ in range(cycles) for p in (peak, base)]
    elif action == 'shake':
        source = source_dir / '摇头.py'
        original, digest = read_frames(source, 'shake_head_frames')
        if len(original) != 5 or any(len(f[0]) != 22 for f in original):
            raise ValueError('原版摇头帧结构已变更')
        base, left, right = [list(original[i][0]) for i in (0, 1, 2)]
        if [base[20:], left[20:], right[20:]] != [[0, 0], [-24, 0], [24, 0]]:
            raise ValueError('原版摇头角度已变更，需重新检查')
        # 每轮是一侧→另一侧→回中，保留原版对应的手臂及身体姿态。
        poses = [base] + [p for _ in range(cycles) for p in (left, right, base)]
    else:
        raise ValueError('未知动作')
    # 第一秒调整到原版基姿态，之后按暂定节拍执行。所有关节写入 1～22。
    times = [1000 + i * beat_ms for i in range(len(poses))]
    frames = {str(j+1): [[[t, pose[j]], [0, 0], [0, 0]]
                         for t, pose in zip(times, poses)] for j in range(22)}
    return {'action': action, 'cycles': cycles, 'beat_ms': beat_ms,
            'source': str(source), 'source_sha256': digest,
            'timeline_end_ms': times[-1], 'head_targets': [p[20:] for p in poses],
            'joint_ids': list(range(1, 23)), 'frames': frames}


def managed_expression(action, frames, source_dir):
    """用现有控制会话执行，读取订阅、队列和指令角反馈。"""
    import rospy
    from bodyhub.srv import SrvString, SrvTLSstring, SrvServoAllRead
    from head_action import bounded

    rospy.init_node('d_game_gesture', anonymous=True, disable_signals=True)
    sys.path.insert(0, str(source_dir))
    from lejulib import client_action

    prefix = '/MediumSize/BodyHub/'
    for endpoint in ('GetStatus', 'GetMasterID', 'GetJointAngle'):
        rospy.wait_for_service(prefix + endpoint, timeout=2)
    status = rospy.ServiceProxy(prefix + 'GetStatus', SrvString)
    owner = rospy.ServiceProxy(prefix + 'GetMasterID', SrvTLSstring)
    angles = rospy.ServiceProxy(prefix + 'GetJointAngle', SrvServoAllRead)
    publisher = client_action.SERVO.MotoJointPub
    deadline = time.monotonic() + 2
    while publisher.get_num_connections() == 0:
        if time.monotonic() >= deadline or rospy.is_shutdown():
            raise TimeoutError('全身动作话题未连接到订阅者')
        time.sleep(.05)

    def read_status():
        if bounded(owner, 'get').data != 2:
            raise RuntimeError('全身动作要求现场持有控制 ID 2')
        return bounded(status, 'get')

    def read_cache():
        values = list(bounded(angles, list(range(1, 23)), 22).getData)
        if len(values) != 22 or not all(map(math.isfinite, values)):
            raise RuntimeError('全身指令角缓存无效')
        return values

    start = read_cache()
    time.sleep(.3)
    current = read_status()
    if (current.data not in ('ready', 'pause') or current.poseQueueSize or current.jointQueueSize
            or any(abs(a - b) > .2 for a, b in zip(read_cache(), start))
            or publisher.get_num_connections() == 0):
        raise RuntimeError('全身动作启动前控制器未稳定空闲')
    print(json.dumps(dict(status='started', action=action, executor_start_ms=time.time_ns() // 1_000_000)),
          flush=True)
    started = time.monotonic()
    expected_seconds = sum(move + hold for _, move, hold in frames) / 1000
    client_action.action(list(frames))
    return confirm_managed_completion(action, frames[-1][0], started, expected_seconds,
                                      read_status, read_cache, rospy.is_shutdown)


def confirm_managed_completion(action, target, started, expected_seconds, read_status,
                               read_cache, is_shutdown):
    # 历次实测出现过 SDK 立即返回且没下发任何轨迹，终点也可能恰好等于起点。
    if time.monotonic() - started < expected_seconds - .5:
        raise RuntimeError('SDK 过早返回，未取得完整运动反馈')
    stable = 0
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and not is_shutdown():
        status = read_status()
        cache = read_cache()
        idle = status.data == 'pause' and not status.poseQueueSize and not status.jointQueueSize
        matched = all(abs(a - b) < .5 for a, b in zip(cache, target))
        stable = stable + 1 if idle and matched else 0
        if stable >= 3:
            return dict(status='controller_completed', action=action, bodyhub_state=status.data,
                        final_cache=cache, seconds=round(time.monotonic() - started, 3),
                        physical_verified=False)
        time.sleep(.1)
    raise TimeoutError('未确认全身队列空闲与目标指令角缓存')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('nod', 'shake', 'win_cheer', *EXPRESSIONS, *ARM_GESTURES))
    parser.add_argument('--source-dir', type=Path, default=Path(
        '/home/lemon/robot_ros_application/catkin_ws/src/ros_actions_node/scripts'))
    parser.add_argument('--cycles', type=int, default=2)
    parser.add_argument('--beat-ms', type=int, default=500)
    parser.add_argument('--raise-deg', type=float, default=100.,
                        help='双手举高幅度（度）；先用 20 核对肩部轴映射')
    parser.add_argument('--elbow-deg', type=float, default=0., help='抬臂时肘部弯曲（0～40 度）')
    parser.add_argument('--hold-ms', type=int, default=900, help='举到位后的停留时间')
    parser.add_argument('--pump', type=int, choices=(0, 1), default=0, help='举高后是否小幅回落再举回')
    parser.add_argument('--shoulder-ids', type=int, nargs=2, default=(13, 16),
                        metavar=('R', 'L'), help='肩侧举关节对，候选 13 16 或 14 17')
    parser.add_argument('--flip-signs', action='store_true', help='举臂方向与预期相反时反转正负')
    parser.add_argument('--run', action='store_true', help='现场确认后执行原版全身姿态变体')
    parser.add_argument('--take-control', action='store_true',
                        help='手臂动作时若处于 preReady/ID 0，由本进程接管 ID 2（需现场确认已站稳）')
    parser.add_argument('--managed', action='store_true', help='复用现场已准备的控制会话并返回完成证据')
    args = parser.parse_args()
    if args.managed:
        if args.action not in ('think', 'win_fast', 'lose'):
            parser.error('受管动作支持 think、win_fast 和 lose')
        try:
            prepared = expression_plan(args.action, args.source_dir, args.run)
            if args.run:
                prepared = managed_expression(args.action, prepared['frames'], args.source_dir)
            else:
                prepared['status'] = 'plan_only_not_executed'
            print(json.dumps(prepared, ensure_ascii=False), flush=True)
        except Exception as exc:
            print(json.dumps(dict(status='failed', action=args.action, message=str(exc)),
                             ensure_ascii=False), flush=True)
            raise SystemExit(1)
        return
    is_arm = args.action in ARM_GESTURES or args.action == 'win_cheer'
    if args.action == 'win_cheer':
        result = cheer_plan(args.raise_deg, args.elbow_deg, args.hold_ms, args.pump,
                            tuple(args.shoulder_ids), args.flip_signs)
    elif is_arm:
        result = arm_plan(args.action, args.source_dir, args.run)
    elif args.action in EXPRESSIONS:
        result = expression_plan(args.action, args.source_dir, args.run)
    else:
        result = plan(args.action, args.source_dir, args.cycles, args.beat_ms)
    if not args.run:
        print(json.dumps(dict(result, status='plan_only_not_executed'), ensure_ascii=False, indent=2))
        return
    # 只在显式执行时导入厂商模块；本入口应通过 timeout 限定整个进程。
    import rospy
    from bodyhub.srv import SrvString, SrvTLSstring, SrvServoAllRead
    from head_action import bounded
    sys.path.insert(0, str(args.source_dir))
    from lejulib import node_initial, client_action, SetBodyhubTo_setStatus, finishsend
    node_initial(name='d_game_gesture', stateJump=False)
    acquired = False
    try:
        prefix = '/MediumSize/BodyHub/'
        for endpoint in ('GetStatus', 'GetMasterID'):
            rospy.wait_for_service(prefix + endpoint, timeout=2)
        status = rospy.ServiceProxy(prefix + 'GetStatus', SrvString)
        owner = rospy.ServiceProxy(prefix + 'GetMasterID', SrvTLSstring)
        current = bounded(status, 'get')
        owner_id = bounded(owner, 'get').data
        if owner_id not in (0, 2) or current.data not in ('preReady', 'ready', 'pause'):
            raise RuntimeError('机器人状态或控制权不允许执行')
        if current.poseQueueSize or current.jointQueueSize:
            raise RuntimeError('存在其他排队动作')
        if is_arm:
            if args.take_control and owner_id == 0 and current.data == 'preReady':
                # 现场确认机器人已站稳/有支撑后才可加 --take-control：
                # BodyHub 的控制权只在进程存活期间有效，退出即回 preReady，
                # 因此“先另起进程切 ID 2、再跑动作”是不可行的。
                if SetBodyhubTo_setStatus(2) is not True:
                    raise RuntimeError('未取得 ready 状态')
                acquired = True
                current = bounded(status, 'get')
                owner_id = bounded(owner, 'get').data
            if owner_id != 2 or current.data not in ('ready', 'pause'):
                raise RuntimeError('请先站稳并在现场准备控制 ID 2 的会话')
            if args.action == 'win_cheer':
                # 标定后的绝对姿态，不依赖当前角度：standPos -> 举起 -> standPos
                result['frames'] = cheer_frames()
            else:
                rospy.wait_for_service(prefix + 'GetJointAngle', timeout=2)
                angles = rospy.ServiceProxy(prefix + 'GetJointAngle', SrvServoAllRead)
                base = bounded(angles, list(range(1, 23)), 22).getData
                result['frames'] = arm_frames(result['arm_offsets'], base)
        else:
            if SetBodyhubTo_setStatus(2) is not True:
                raise RuntimeError('未取得 ready 状态')
            acquired = True
        started = {'status': 'started', 'action': args.action}
        if args.action in ('nod', 'shake'):
            started.update(cycles=args.cycles, beat_ms=args.beat_ms)
        print(json.dumps(started, ensure_ascii=False), flush=True)
        if is_arm or args.action in EXPRESSIONS:
            client_action.action(result['frames'])
        else:
            client_action.custom_action([], result['frames'])
        print(json.dumps({'status': 'sdk_returned', 'physical_verified': False,
                          'bodyhub_state': bounded(status, 'get').data}, ensure_ascii=False), flush=True)
    finally:
        if acquired:
            finishsend()
        rospy.signal_shutdown('游戏动作结束')


if __name__ == '__main__':
    main()
