"""使用 dlib HOG 或厂商人脸服务，并通过 BodyHub 头部通道执行限速的视觉反馈控制。"""
import math
import queue
import threading
import time

from robot_strategy.gaze_controller import DEADBAND_PX, GazeController, pixel_error
from robot_strategy.head_motion import segments

PREFIX = '/MediumSize/BodyHub/'
FACE_DETECT = '/ros_face_node/face_detect'
FACE_SCALE = 2.0
FACE_RPC_LIMIT = 1.25  # 厂商等图上限 1 秒，另留传输和检测余量。
IMAGE_TOPIC = '/camera/color/image_raw'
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


def parse_face_response(data):
    """FaceDetect.srv 的 result 为半尺寸图上的中心与面积。"""
    if not isinstance(data, (list, tuple)) or len(data) != 3:
        raise FaceUnavailable('BAD_RESPONSE: 预期 float64[3] result')
    try:
        cx, cy, area = map(float, data)
    except (TypeError, ValueError, OverflowError) as exc:
        raise FaceUnavailable('BAD_RESPONSE: 非数值 result') from exc
    if (cx, cy, area) == (160., 120., 0.):
        return None
    if not (0 <= cx < 320 and 0 <= cy < 240 and 0 < area <= 320 * 240):
        raise FaceUnavailable('INVALID_DETECTION: {}'.format((cx, cy, area)))
    return cx * FACE_SCALE, cy * FACE_SCALE


def bounded(deadline, call, *args, limit=RPC_LIMIT):
    """只读 RPC 到期即退出，迟到的线程没有发布器或运动控制权。"""
    timeout = min(limit, deadline - time.monotonic())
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
        try:
            from ros_face_node.srv import FaceDetect
        except ImportError as exc:
            raise FaceUnavailable('INTERFACE_MISSING: {}'.format(exc)) from exc
        self.proxy = rospy.ServiceProxy(FACE_DETECT, FaceDetect)
        self.last_detection = None
        self.elapsed_ms = None

    def read(self, deadline):
        start = time.monotonic()
        self.last_detection = None
        try:
            response = bounded(deadline, self.proxy, limit=FACE_RPC_LIMIT)
        except TimeoutError as exc:
            reason = 'WINDOW_EXPIRED' if time.monotonic() >= deadline else 'RPC_TIMEOUT'
            raise FaceUnavailable('{}: {}'.format(reason, exc)) from exc
        except Exception as exc:
            raise FaceUnavailable('RPC_ERROR: {}'.format(exc)) from exc
        finally:
            self.elapsed_ms = round((time.monotonic() - start) * 1000, 1)
        data = getattr(response, 'result', None)
        center = parse_face_response(data)
        self.last_detection = tuple(map(float, data))
        return center


BACKENDS = ('hog320', 'hog640', 'haar')
DEFAULT_BACKEND = 'hog320'
MAX_FRAME_AGE = 0.45  # 工程上限，现场用帧龄日志复核。


def hog_center(detector, frame, backend):
    """输入 640×480 BGR，返回最大框在原图上的中心；不计算身份编码。"""
    import cv2
    if frame.shape != (480, 640, 3) or frame.dtype.name != 'uint8':
        raise FaceUnavailable('CAMERA_FORMAT: 预期 640x480 bgr8')
    if backend not in ('hog320', 'hog640'):
        raise ValueError(backend)
    scale = 2 if backend == 'hog320' else 1
    if scale == 2:
        frame = cv2.resize(frame, (320, 240))
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    boxes = []
    for rect in detector(rgb, 0):
        x, y = max(0, rect.left()), max(0, rect.top())
        r, b = min(w, rect.right()), min(h, rect.bottom())
        if r <= x or b <= y:
            raise FaceUnavailable('INVALID_DETECTION: 空框或越界')
        boxes.append(((r-x)*(b-y), ((x+r)*scale/2, (y+b)*scale/2)))
    return max(boxes, key=lambda item: item[0])[1] if boxes else None


class ColorFrames:
    """共享彩色相机最新帧，不依赖特定检测器。"""
    def __init__(self):
        import rospy
        from cv_bridge import CvBridge
        from sensor_msgs.msg import Image
        self.bridge = CvBridge()
        self.now = rospy.Time.now
        self.condition = threading.Condition()
        self.latest = None
        self.last_stamp = 0
        self.metrics = {}
        self.sub = rospy.Subscriber(IMAGE_TOPIC, Image, self.receive,
                                    queue_size=1, buff_size=2**21)

    def receive(self, msg):
        with self.condition:
            self.latest = (time.monotonic(), msg)
            self.condition.notify()

    def close(self):
        self.sub.unregister()

    def next_frame(self, start, end):
        with self.condition:
            while self.latest is None or self.latest[0] < start:
                remaining = end - time.monotonic()
                if remaining <= 0:
                    raise FaceUnavailable('CAMERA_TIMEOUT: 未收到新帧')
                self.condition.wait(remaining)
            arrival, msg = self.latest
        stamp = msg.header.stamp.to_nsec()
        if stamp <= self.last_stamp:
            raise FaceUnavailable('FRAME_TIMESTAMP: 零、重复或倒退')
        self.last_stamp = stamp
        if (msg.width, msg.height) != (640, 480):
            raise FaceUnavailable('CAMERA_FORMAT: {}x{}'.format(msg.width, msg.height))
        try:
            frame = self.bridge.imgmsg_to_cv2(msg, 'bgr8')
        except Exception as exc:
            raise FaceUnavailable('CAMERA_DECODE: {}'.format(exc)) from exc
        return frame, stamp, arrival

    def fresh(self):
        age = (self.now().to_nsec() - self.last_stamp) / 1e9
        return 0 <= age <= MAX_FRAME_AGE


class HogReader(ColorFrames):
    def __init__(self, backend):
        import dlib
        self.backend = backend
        self.detector = dlib.get_frontal_face_detector()
        self.metrics = {}
        super().__init__()

    def read(self, deadline):
        start = time.monotonic()
        self.metrics = {}
        try:
            frame, stamp, arrival = self.next_frame(start, min(deadline, start + 1.0))
            begin = time.monotonic()
            center = bounded(deadline, hog_center, self.detector, frame, self.backend,
                             limit=MAX_FRAME_AGE)
            finish = time.monotonic()
            age = (self.now().to_nsec() - stamp) / 1e9
            self.metrics = dict(stamp_ns=stamp, age_ms=round(age*1000, 2),
                                detect_ms=round((finish-begin)*1000, 2),
                                read_ms=round((finish-start)*1000, 2))
            if not 0 <= age <= MAX_FRAME_AGE or finish-arrival > MAX_FRAME_AGE:
                raise FaceUnavailable('FRAME_AGE: 帧过期或时钟不一致')
            return center
        except Exception as exc:
            if time.monotonic() >= deadline:
                raise FaceUnavailable('WINDOW_EXPIRED: 采样结束') from exc
            if isinstance(exc, FaceUnavailable):
                raise
            reason = 'HOG_TIMEOUT' if isinstance(exc, TimeoutError) else 'HOG_ERROR'
            raise FaceUnavailable('{}: {}'.format(reason, exc)) from exc


def sample_fields(reader):
    if hasattr(reader, 'metrics'):
        return reader.metrics
    return dict(raw=getattr(reader, 'last_detection', None),
                rpc_ms=getattr(reader, 'elapsed_ms', None))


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
        started = time.monotonic()
        until = min(deadline, started + 1.5)
        allowed = ('ready', 'pause') if before_start else ('ready', 'pause', 'running')
        while True:
            current = bounded(deadline, self.status, 'get')
            owner = bounded(deadline, self.owner, 'get')
            count = self.pub.get_num_connections()
            details = ('owner=%s state=%s pose=%s joint=%s subscribers=%s elapsed=%.3fs'
                       % (owner.data, current.data, current.poseQueueSize, current.jointQueueSize,
                          count, time.monotonic() - started))
            if (owner.data != 2 or current.data not in allowed
                    or current.poseQueueSize or current.jointQueueSize):
                raise RuntimeError('BodyHub 状态异常 ' + details)
            if count:
                if before_start:
                    print('HeadPosition ready ' + details, flush=True)
                return current.data
            # 只在首次发指令前等待 ROS 建连，连上后重新读取控制权和队列。
            if not before_start:
                raise RuntimeError('HeadPosition 连接中断 ' + details)
            while not self.pub.get_num_connections():
                remaining = until - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError('HeadPosition 建连超时 waited=%.3fs initial: ' % (time.monotonic()-started) + details)
                time.sleep(min(0.02, remaining))
            if time.monotonic() >= until:
                raise RuntimeError('HeadPosition 建连超时 waited=%.3fs initial: ' % (time.monotonic()-started) + details)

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
    code, message = 'CAPABILITY_UNAVAILABLE', 'WINDOW_EXPIRED: 未取得采样'
    try:
        reader = make_reader()
    except Exception as exc:
        code, message = 'CAPABILITY_UNAVAILABLE', '无法初始化人脸检测：{}'.format(exc)
        reader = None
    while reader is not None and not stop.is_set() and time.monotonic() < sample_end:
        try:
            center = reader.read(sample_end)
        except FaceUnavailable as exc:
            report('face_error', reason=str(exc), **sample_fields(reader))
            if str(exc).startswith('WINDOW_EXPIRED'):
                break
            code, message = 'CAPABILITY_UNAVAILABLE', '人脸检测不可用：{}'.format(exc)
            break
        if stop.is_set() or time.monotonic() >= sample_end:
            break
        sample = sample_fields(reader)
        if center is None:
            code = 'NO_FACE'
            message = 'TARGET_LOST: 跟踪目标丢失' if seen_face else 'NO_DETECTION: 检测器未报目标'
            # 首问允许等待或短暂保持。连续丢失后退出，避免盲扫。
            aligned = 0
            lost += 1
            report('tracking_sample', center=None, target=previous, **sample)
            if seen_face and lost >= 3:
                break
        else:
            code, message = 'NO_FACE', 'NOT_ALIGNED: 已检出但未稳定对准'
            seen_face, lost = True, 0
            head.check(sample_end)
            if stop.is_set() or time.monotonic() >= sample_end:
                break
            if isinstance(reader, HogReader) and not reader.fresh():
                code, message = 'CAPABILITY_UNAVAILABLE', 'FRAME_AGE: 控制检查后帧已过期'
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
            report('tracking_sample', center=center, target=target, **sample)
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
