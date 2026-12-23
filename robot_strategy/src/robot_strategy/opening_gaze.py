"""开场只做一次全身思考。相机与思考并行，头部写入串行。"""
import threading
import time

from .gaze_controller import GazeController, DEADBAND_PX, pixel_error
from .gaze_runner import (FaceReader, HogReader, HeadPublisher, TRACK_PERIOD,
                          close_to, confirm_settled)
from .team_agent import MotionUncertain, RefereeError, failure, result, log

# 从实机 think 结束姿态起步。只允许浅范围微调，不继续增大抬头幅度。
RAISED = (0., -20.)
CENTER_RESERVE = 7.
ADJUST_WINDOW = 2.5


def open_camera(backend):
    import rospy
    if not rospy.core.is_initialized():
        rospy.init_node('d_opening_camera', anonymous=True, disable_signals=True)
    return FaceReader() if backend == 'haar' else HogReader(backend)


class Camera:
    """采集线程只读。消费者只取启动时间晚于交接点的新观测。"""
    def __init__(self, backend, end, trace):
        self.stop = threading.Event()
        self.ready = threading.Condition()
        self.latest = None
        self.error = None
        self.worker = threading.Thread(target=self.collect, args=(backend, end, trace), daemon=True)
        self.worker.start()

    def collect(self, backend, end, trace):
        reader = None
        try:
            reader = open_camera(backend)
            while not self.stop.is_set() and time.monotonic() < end:
                start = time.monotonic()
                center = reader.read(end)
                finish = time.monotonic()
                with self.ready:
                    self.latest = (start, finish, center, getattr(reader, 'last_stamp', None),
                                   getattr(reader, 'now', None))
                    self.ready.notify()
                trace('sample', center=center, **getattr(reader, 'metrics', {}))
                self.stop.wait(TRACK_PERIOD)
        except Exception as exc:
            with self.ready:
                self.error = str(exc)
                self.ready.notify()
            trace('camera_error', reason=str(exc))
        finally:
            if hasattr(reader, 'close'):
                reader.close()

    def next(self, after, end):
        with self.ready:
            while self.error is None and time.monotonic() < end:
                if self.latest and self.latest[0] >= after:
                    return self.latest
                self.ready.wait(max(0., end - time.monotonic()))
        return None

    def close(self):
        self.stop.set()
        self.worker.join(timeout=1.4)


def adjust(camera, speech, end, trace):
    """只在全身控制器确认停稳后调用。丢失不扫视，不在这里回正。"""
    head = None
    target = None
    moved = False
    aligned = lost = 0
    controller = GazeController(pan_limit=4., tilt_limit=5.)
    after = time.monotonic()
    try:
        while time.monotonic() < end:
            if speech() in ('cancelled', 'failed', 'expired', 'unavailable'):
                break
            sample = camera.next(after, min(end, time.monotonic()+0.35))
            if not sample:
                if camera.error is not None:
                    break
                continue
            start, finish, center, stamp, ros_now = sample
            after = finish
            if center is None:
                aligned = 0
                lost += 1
                if lost >= 3 and head is not None:
                    break
                continue
            lost = 0
            if head is None:
                head = HeadPublisher()
                time.sleep(0.25)
                if time.monotonic() >= end:
                    break
                head.check(end+0.8, before_start=True)
                target = head.read(end+0.8)
                if not close_to(target, RAISED):
                    raise MotionUncertain('开场抬头终姿与预期不符')
                # 预检期间画面可能已变，取下一帧。
                after = time.monotonic()
                continue
            if end-time.monotonic() < 0.25:
                break
            head.check(end+0.8)
            if speech() not in ('queued','accepted','running','succeeded'):
                break
            now = time.monotonic()
            if now >= end or now-start > 0.45 or (stamp is not None and
                    not 0 <= (ros_now().to_nsec()-stamp)/1e9 <= 0.45):
                continue
            pan, tilt = controller.step(center)
            # 云台的反馈控制以抬头终点为相对零点，俯仰限制在 [-20,-15]。
            desired = pan, RAISED[1] + max(0., tilt)
            point = tuple(a + max(-0.75, min(0.75, b-a)) for a,b in zip(target,desired))
            controller.pan, controller.tilt = point[0], point[1]-RAISED[1]
            if point != target:
                head.publish(point)
                moved = True
                target = point
            trace('adjust', center=center, target=target)
            inside = all(abs(x)<=DEADBAND_PX for x in pixel_error(center))
            aligned = aligned+1 if inside and controller.state=='hold' else 0
            if aligned >= 3:
                break
            after = time.monotonic()
    finally:
        if head is not None:
            try:
                if target is not None:
                    confirm_settled(head, target, time.monotonic()+1., moved=moved)
            finally:
                head.close()


def run_opening(handler, path, deadline, group):
    def trace(stage, **fields):
        import json
        try:
            log('F01 ' + json.dumps(dict(stage=stage, ms=time.time_ns()//1000000,
                                          group=group, **fields), ensure_ascii=False))
        except OSError:
            pass

    def speech():
        if handler.stop is not None and handler.stop.is_set():
            return 'cancelled'
        try:
            state = handler.client.request(path, attempts=1, timeout=.3)
        except RefereeError:
            return 'unavailable'
        if state.get('cancel_requested', True) or state.get('status') != 'running':
            return 'cancelled'
        return state.get('opening_speech','unavailable')

    limit = deadline-CENTER_RESERVE
    if limit-time.monotonic() < 8.:
        return failure('ACTION_TIMEOUT','开场组合动作缺少回正预算')
    camera = Camera(handler.gaze_backend, limit, trace)
    try:
        trace('think_launch')
        outcome = handler.run_action(handler.script.with_name('game_gesture.py'),
                                     'think', ['--managed'], path, limit)
        if outcome['status'] != 'success':
            return outcome
        trace('think_settled')
        adjust(camera, speech, min(limit-1.5, time.monotonic()+ADJUST_WINDOW), trace)
    except MotionUncertain:
        raise
    except Exception as exc:
        raise MotionUncertain('开场控制状态未确认：{}'.format(exc)) from exc
    finally:
        camera.close()

    trace('vision_done', error=camera.error)
    status = speech()
    while status in ('queued','accepted','running','unavailable') and time.monotonic()<limit:
        time.sleep(0.08)
        status = speech()
    trace('center_launch', speech=status)
    outcome = handler.run_head('center',path,deadline)
    if outcome['status'] != 'success':
        raise MotionUncertain('开场回正未确认')
    trace('center_settled')
    if status == 'cancelled':
        return failure('CANCELLED','开场已取消且回正','cancelled')
    if status != 'succeeded':
        raise MotionUncertain('过渡语完成状态未确认，禁止推进首问')
    return result(dict(action='think',executed=True))
