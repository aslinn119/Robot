"""复用厂商人脸服务，并通过 BodyHub 头部通道执行限速的视觉反馈控制。"""
import math
import queue
import threading
import time

from robot_strategy.gaze_controller import DEADBAND_PX, GazeController, pixel_error
from robot_strategy.head_motion import segments

PREFIX = '/MediumSize/BodyHub/'
FACE_DETECT = 'ros_face_node/face_detect'
FACE_SCALE = 2.0
PAN_LIMIT, TILT_LIMIT = 15., 10.
HEAD_HZ = 50
TRACK_PERIOD = 0.10
TRACK_LIMIT = 5.0
RETURN_RESERVE = 5.0
ACTION_BUDGET = 12.0
RPC_LIMIT = 0.45
ANGLE_TOLERANCE = 0.2


class FaceUnavailable(RuntimeError):
    """检测服务或响应不可用，和有效的无脸响应区分。"""


def parse_face_response(resp_data):
    """按厂商示例的 320×240 检测域将中心换算到 640×480。"""
    if not resp_data or len(resp_data) < 3:
        return None
    try:
        cx, cy, area = map(float, resp_data[:3])
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(area) and area > 0 and 0 <= cx < 320 and 0 <= cy < 240):
        return None
    return cx * FACE_SCALE, cy * FACE_SCALE


def bounded(deadline, call, *args):
    """只读 RPC 到期即退出，迟到的线程没有发布器或运动控制权。"""
    timeout = min(RPC_LIMIT, deadline - time.monotonic())
    if timeout <= 0:
        raise TimeoutError('只读 RPC 已过期')
    replies = queue.Queue(maxsize=1)

    def worker():
        try:
            replies.put((True, call(*args)))
        except Exception as exc:
            replies.put((False, exc))

    threading.Thread(target=worker, daemon=True).start()
    try:
        ok, value = replies.get(timeout=timeout)
    except queue.Empty:
        raise TimeoutError('只读 RPC 超时') from None
    if not ok:
        raise value
    return value


class FaceReader:
    def __init__(self):
        import rospy
        from ros_face_node.srv import FaceDetect
        self.proxy = rospy.ServiceProxy(FACE_DETECT, FaceDetect)
        self.last_detection = None

    def read(self, deadline):
        try:
            response = bounded(deadline, self.proxy)
            # 兼容生成的单数组响应。字段名需现场由 rossrv show 核对。
            fields = getattr(response, '__slots__', ())
            data = response.data if hasattr(response, 'data') else (
                getattr(response, fields[0]) if len(fields) == 1 else None)
            if not isinstance(data, (tuple, list)) or len(data) != 3:
                raise ValueError('预期唯一数组 [cx, cy, area]')
            cx, cy, area = map(float, data)
            center = parse_face_response(data)
            if not all(map(math.isfinite, (cx, cy, area))) or (area != 0 and center is None):
                raise ValueError('坐标、面积或分辨率与当前标定假设不符')
            self.last_detection = (cx, cy, area)
        except Exception as exc:
            raise FaceUnavailable(str(exc)) from exc
        return center


class HeadPublisher:
    """沿用 head_action 的头部专用接口，只借用已有控制 ID 2。"""

    def __init__(self):
        import rospy
        from bodyhub.msg import JointControlPoint
        from bodyhub.srv import SrvString, SrvTLSstring, SrvServoAllRead
        self.message = JointControlPoint
        self.status = rospy.ServiceProxy(PREFIX + 'GetStatus', SrvString)
        self.owner = rospy.ServiceProxy(PREFIX + 'GetMasterID', SrvTLSstring)
        self.angles = rospy.ServiceProxy(PREFIX + 'GetJointAngle', SrvServoAllRead)
        self.pub = rospy.Publisher(PREFIX + 'HeadPosition', JointControlPoint, queue_size=2)

    def check(self, deadline, *, before_start=False):
        current = bounded(deadline, self.status, 'get')
        owner = bounded(deadline, self.owner, 'get')
        allowed = ('ready', 'pause') if before_start else ('ready', 'pause', 'running')
        if (owner.data != 2 or current.data not in allowed
                or current.poseQueueSize or current.jointQueueSize
                or self.pub.get_num_connections() == 0):
            raise RuntimeError('BodyHub 控制权、状态、队列或头部订阅者异常')
        return current.data

    def read(self, deadline):
        values = bounded(deadline, self.angles, list(range(1, 23)), 22).getData
        if len(values) != 22 or not all(math.isfinite(value) for value in values[20:22]):
            raise RuntimeError('头部角度缓存无效')
        return tuple(values[20:22])

    def publish(self, point):
        self.pub.publish(self.message(positions=list(point), mainControlID=2))

    def close(self):
        self.pub.unregister()


def close_to(a, b):
    return all(abs(x - y) < ANGLE_TOLERANCE for x, y in zip(a, b))


def confirm_settled(head, target, deadline, *, moved):
    stable = 0
    while time.monotonic() < deadline:
        state = head.check(deadline)
        cache = head.read(deadline)
        idle = state == 'pause' or (not moved and state == 'ready')
        stable = stable + 1 if idle and close_to(cache, target) else 0
        if stable == 3:
            return dict(bodyhub_state=state, final_cache=cache)
        time.sleep(TRACK_PERIOD)
    raise TimeoutError('未获得连续空队列、空闲状态和终点角缓存反馈')


def return_to_center(head, previous, deadline):
    confirm_settled(head, previous, min(deadline, time.monotonic() + 0.9), moved=True)
    start = head.read(deadline)
    if abs(start[0]) > PAN_LIMIT + ANGLE_TOLERANCE or abs(start[1]) > TILT_LIMIT + ANGLE_TOLERANCE:
        raise RuntimeError('回正起点超出注视动作范围')
    points, = segments('center', start, 5., 1.)
    if time.monotonic() + len(points) / HEAD_HZ + 0.35 >= deadline:
        raise TimeoutError('剩余时间不足以限速回正并验证停稳')
    for index, point in enumerate(points):
        if time.monotonic() >= deadline:
            raise TimeoutError('回正超时')
        if index % 10 == 0:
            head.check(deadline)
        head.publish(point)
        time.sleep(1 / HEAD_HZ)
    return confirm_settled(head, (0., 0.), deadline, moved=True)


def run_look_at_person(head, deadline, stop, report, make_reader=FaceReader):
    """取当前中心、更新目标角并反复观测，随后确认安全停姿。"""
    sample_end = min(deadline - RETURN_RESERVE, time.monotonic() + TRACK_LIMIT)
    head.check(deadline, before_start=True)
    start = head.read(deadline)
    if abs(start[0]) > PAN_LIMIT or abs(start[1]) > TILT_LIMIT:
        raise RuntimeError('起始头部角超出注视试验范围')
    stop.wait(0.2)
    head.check(deadline, before_start=True)
    if not close_to(start, head.read(deadline)):
        raise RuntimeError('头部缓存仍在变化，请核查是否存在其他控制者')

    controller = GazeController(pan_limit=PAN_LIMIT, tilt_limit=TILT_LIMIT)
    controller.pan, controller.tilt = start
    previous = start
    moved = False
    aligned = 0
    lost = 0
    seen_face = False
    code, message = 'NO_FACE', '未在窗口内稳定对准人脸'
    try:
        reader = make_reader()
    except Exception as exc:
        code, message = 'CAPABILITY_UNAVAILABLE', '无法初始化人脸检测：{}'.format(exc)
        reader = None
    while reader is not None and not stop.is_set() and time.monotonic() < sample_end:
        try:
            center = reader.read(sample_end)
        except FaceUnavailable as exc:
            code, message = 'CAPABILITY_UNAVAILABLE', '人脸检测不可用：{}'.format(exc)
            break
        if stop.is_set() or time.monotonic() >= sample_end:
            break
        if center is None:
            # 首问允许等待或短暂保持。连续丢失后退出，避免盲扫。
            aligned = 0
            lost += 1
            report('tracking_sample', center=None, target=previous)
            if seen_face and lost >= 3:
                break
        else:
            seen_face, lost = True, 0
            head.check(sample_end)
            if stop.is_set() or time.monotonic() >= sample_end:
                break
            target = controller.step(center)
            # 每 0.10 s 最多改 0.75 度，独立于原比例控制单步上限。
            target = tuple(old + max(-0.75, min(0.75, new - old)) for old, new in zip(previous, target))
            controller.pan, controller.tilt = target
            if target != previous:
                if not moved:
                    report('started')
                    moved = True
                head.publish(target)
                previous = target
            report('tracking_sample', center=center, target=target)
            inside = all(abs(error) <= DEADBAND_PX for error in pixel_error(center))
            aligned = aligned + 1 if controller.state == 'hold' and inside else 0
            if aligned == 3:
                code, message = None, None
                break
        stop.wait(TRACK_PERIOD)

    if moved:
        final = return_to_center(head, previous, deadline)
    else:
        # 已在安全姿态且始终没有发布运动指令，核验原姿态保持。
        final = confirm_settled(head, start, deadline, moved=False)
    report('safe_pose_observed', moved=moved, **final)
    if stop.is_set():
        return 'CANCELLED', '停止视觉修正并确认安全停姿'
    return code, message
