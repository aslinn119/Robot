"""只在 C 授权的揭牌窗口对准已入画的单张卡牌。B 负责正式识牌。"""
import json
import math
import time

from .gaze_controller import DEADBAND_PX, GazeController, pixel_error
from .gaze_runner import (ColorFrames, HeadPublisher, MAX_FRAME_AGE, TRACK_PERIOD,
                          bounded, confirm_settled)
from .team_agent import MotionUncertain, RefereeError, failure, log, result

PAN, TILT = 8., 6.
WINDOW = 4.5
ACQUIRE_WINDOW = 2.0
MIN_SIDE = 25


class MarkerCenter:
    """只保留合法标记的位置；不向调用方传出编号或牌面。"""
    def __init__(self):
        import cv2
        a = cv2.aruco
        if hasattr(a, 'ArucoDetector'):
            self.detect = a.ArucoDetector(a.getPredefinedDictionary(a.DICT_4X4_50)).detectMarkers
        else:
            factory = getattr(a, 'getPredefinedDictionary', None) or a.Dictionary_get
            dictionary = factory(a.DICT_4X4_50)
            self.detect = lambda frame: a.detectMarkers(frame, dictionary)

    def __call__(self, frame):
        import numpy as np
        if frame.shape != (480, 640, 3) or frame.dtype.name != 'uint8':
            raise ValueError('预期 640×480 bgr8 图像')
        corners, ids, _ = self.detect(frame)
        if ids is None or len(corners) != 1 or ids.size != 1 or not 0 <= int(ids.item()) < 10:
            return None
        pts = np.asarray(corners[0], dtype=float).reshape(4, 2)
        if not np.isfinite(pts).all() or (pts < 0).any() or (pts >= [640,480]).any():
            return None
        if np.linalg.norm(pts - np.roll(pts, 1, axis=0), axis=1).min() < MIN_SIDE:
            return None
        return tuple(map(float, pts.mean(axis=0)))


class CardReader(ColorFrames):
    def __init__(self):
        self.detect = MarkerCenter()
        super().__init__()

    def read(self, deadline):
        start = time.monotonic()
        frame, _, arrival = self.next_frame(start, min(deadline, start+1.))
        center = bounded(deadline, self.detect, frame, limit=MAX_FRAME_AGE)
        if time.monotonic()-arrival > MAX_FRAME_AGE or not self.fresh():
            raise ValueError('图像过期或时钟异常')
        return center


def permitted(public, cmd):
    p = cmd['payload']
    n = public.get('final_submission')
    return (p.get('phase') == public.get('phase') == 'reveal_capture'
            and p.get('purpose') == 'reveal' and public.get('mode') == 'player_hides'
            and type(n) is int and 1 <= n <= 10 and public.get('paused') is False
            and public.get('runtime_mode') == 'robot' and public.get('game_id') == cmd['game_id']
            and public.get('input_epoch') == cmd['input_epoch'])


def open_head():
    import rospy
    if not rospy.core.is_initialized():
        rospy.init_node('d_reveal_alignment', anonymous=True, disable_signals=True)
    head = HeadPublisher()
    return head


def run_reveal(handler, cmd, path, public, deadline):
    def emit(stage, **fields):
        log('F05 ' + json.dumps(dict(stage=stage, command=cmd['command_id'],
                                      ms=time.time_ns()//1000000, **fields), ensure_ascii=False))

    def active():
        if handler.stop is not None and handler.stop.is_set():
            return False
        try:
            task = handler.client.request(path, attempts=1, timeout=.3)
        except RefereeError as exc:
            raise MotionUncertain('揭牌任务状态无法确认') from exc
        return task.get('status') == 'running' and task.get('cancel_requested') is False

    def track():
        nonlocal target, moved
        control = GazeController(pan_limit=PAN, tilt_limit=TILT)
        control.pan, control.tilt = target
        previous = None
        aligned = misses = 0
        started = time.monotonic()
        full_end = min(deadline-1.5, started+WINDOW)
        # 未取得稳定目标时尽早交给 B，判稳后才保留完整微调窗口。
        end = min(full_end, started+ACQUIRE_WINDOW)
        try:
            reader = CardReader()
        except Exception as exc:
            emit('camera_error', reason=str(exc))
            return 'CAPABILITY_UNAVAILABLE'
        try:
            while time.monotonic() < end-.1:
                if not active():
                    return 'CANCELLED'
                try:
                    center = reader.read(end)
                except Exception as exc:
                    if time.monotonic() >= end:
                        break
                    emit('camera_error', reason=str(exc))
                    return 'CAPABILITY_UNAVAILABLE'
                # 连续两帧位置相近才执行；单帧误检、多目标和丢失均不发运动指令。
                stable = center is not None and previous is not None and math.dist(center,previous) <= 40
                previous = center
                if not stable:
                    aligned = 0
                    control.smooth_pan = control.smooth_tilt = 0.
                    misses += 1
                    if moved and misses >= 3:
                        break
                else:
                    end = full_end
                    misses = 0
                    head.check(deadline)
                    if not active():
                        return 'CANCELLED'
                    if time.monotonic() >= end or not reader.fresh():
                        break
                    inside = all(abs(x) <= DEADBAND_PX for x in pixel_error(center))
                    if inside:
                        aligned += 1
                        control.smooth_pan = control.smooth_tilt = 0.
                    else:
                        aligned = 0
                        desired = control.step(center)
                        point = tuple(a+max(-.75,min(.75,b-a)) for a,b in zip(target,desired))
                        control.pan, control.tilt = point
                        if point != target:
                            head.publish(point)
                            target, moved = point, True
                emit('sample', center=center, target=target, aligned=aligned)
                if aligned >= 3:
                    return None
                time.sleep(TRACK_PERIOD)
            return 'NO_TARGET'
        finally:
            reader.close()

    head = None
    moved = False
    try:
        head = open_head()
        head.check(deadline, before_start=True)
        target = head.read(deadline)
        confirm_settled(head, target, deadline, moved=False)
        if not active():
            code = 'CANCELLED'
        elif not permitted(public, cmd):
            # C 的同一能力还覆盖登记，登记阶段只走原来的 B 静态捕获。
            code = 'NO_TARGET'
        elif abs(target[0]) > PAN or abs(target[1]) > TILT:
            code = 'NO_TARGET'
        else:
            code = track()
        final = confirm_settled(head, target, deadline, moved=moved)
        if not active():
            code = 'CANCELLED'
        emit('settled', moved=moved, code=code, **final)
        if code == 'CANCELLED':
            return failure(code, '停止揭牌微调并确认停稳', 'cancelled', settled=True)
        if code:
            return failure(code, '未确认对准，已停稳，交由 B 静态捕获', settled=True)
        return result(dict(action='search_card', executed=True, settled=True))
    except Exception as exc:
        raise MotionUncertain('揭牌对准控制状态未确认：{}'.format(exc)) from exc
    finally:
        if head is not None:
            head.close()
