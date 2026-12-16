#!/usr/bin/env python3
"""默认预览。--probe 只读采样。--run 执行一次有限时长的实机注视。"""
import argparse
from contextlib import ExitStack
import json
import math
import signal
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from robot_strategy.gaze_runner import (
    ACTION_BUDGET, FACE_DETECT, FACE_RPC_LIMIT, IMAGE_TOPIC, bounded, FaceReader, HeadPublisher, PAN_LIMIT, RETURN_RESERVE,
    TILT_LIMIT, run_look_at_person, BACKENDS, DEFAULT_BACKEND, HogReader,
)


def probe(rospy, deadline, stop, report):
    """只检查当前环境和单帧，不启动厂商节点或保存人脸图像。"""
    from sensor_msgs.msg import Image
    healthy = True
    reader = None
    try:
        reader = FaceReader()
    except Exception as exc:
        report('interface_error', reason=str(exc))
        healthy = False
    try:
        bounded(deadline, rospy.wait_for_service, FACE_DETECT, 1., limit=1.2)
        import rosservice
        kind = bounded(deadline, rosservice.get_service_type, FACE_DETECT, limit=1.)
        if kind != 'ros_face_node/FaceDetect':
            report('service_type_mismatch', actual=kind)
            reader = None
            healthy = False
        else:
            report('service_ready', service=FACE_DETECT, service_type=kind)
    except Exception as exc:
        report('service_unreachable', reason=str(exc))
        reader = None
        healthy = False
    frame_ready = model_ready = False
    try:
        msg = bounded(deadline, rospy.wait_for_message, IMAGE_TOPIC, Image, 1., limit=1.2)
        valid = (msg.width, msg.height) == (640, 480) and bool(msg.data)
        report('camera_frame' if valid else 'camera_mismatch', topic=IMAGE_TOPIC,
               width=msg.width, height=msg.height, encoding=msg.encoding)
        frame_ready = valid
        healthy = healthy and valid
    except Exception as exc:
        report('camera_unavailable', reason=str(exc))
        healthy = False
    try:
        import cv2
        import rospkg
        from cv_bridge import CvBridge
        path = Path(rospkg.RosPack().get_path('ros_actions_node')) / 'scripts/tracking/haarcascade_frontalface_alt2.xml'
        model = cv2.CascadeClassifier(str(path))
        if model.empty():
            raise RuntimeError('无法加载 Haar 文件')
        model_ready = True
        report('local_model_ready', path=str(path))
    except Exception as exc:
        report('local_model_unavailable', reason=str(exc))
        healthy = False
    if frame_ready and model_ready:
        try:
            frame = CvBridge().imgmsg_to_cv2(msg, 'bgr8')
            gray = cv2.cvtColor(cv2.resize(frame, (320, 240)), cv2.COLOR_BGR2GRAY)
            boxes = model.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=3,
                                           minSize=(26, 20), maxSize=(213, 213))
            report('local_frame_check', count=len(boxes))
        except Exception as exc:
            report('local_frame_error', reason=str(exc))
            healthy = False
    samples = hits = 0
    while reader is not None and not stop.is_set() and time.monotonic() < deadline - FACE_RPC_LIMIT:
        try:
            center = reader.read(deadline)
        except Exception as exc:
            report('face_error', reason=str(exc), rpc_ms=reader.elapsed_ms)
            healthy = False
            break
        samples += 1
        hits += int(center is not None)
        report('face_sample', center=center, raw=reader.last_detection, rpc_ms=reader.elapsed_ms)
        stop.wait(0.10)
    report('probe_summary', samples=samples, hits=hits, checks_ok=healthy)
    return 0 if healthy and hits else 1


def probe_hog(reader, deadline, stop, report):
    samples = hits = 0
    while not stop.is_set() and time.monotonic() < deadline - 0.1:
        try:
            center = reader.read(deadline)
        except Exception as exc:
            if str(exc).startswith('WINDOW_EXPIRED'):
                break
            report('face_error', reason=str(exc), **reader.metrics)
            return 1
        samples += 1
        hits += int(center is not None)
        report('face_sample', center=center, **reader.metrics)
        stop.wait(0.10)
    report('probe_summary', samples=samples, hits=hits, checks_ok=bool(samples))
    return 0 if hits else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('look_at_person', 'search_card'))
    parser.add_argument('--max-seconds', type=float, default=ACTION_BUDGET,
                        help='总时限，含检测、回正和停稳确认（默认 12 秒）')
    parser.add_argument('--gaze-backend', choices=BACKENDS, default=DEFAULT_BACKEND)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--run', action='store_true', help='仅在现场批准后执行实机动作')
    mode.add_argument('--probe', action='store_true', help='只读采样所选检测器')
    args = parser.parse_args()
    if not math.isfinite(args.max_seconds) or not 0 < args.max_seconds <= ACTION_BUDGET:
        parser.error('--max-seconds 必须大于 0 且不超过 12 秒')
    if args.run and args.max_seconds <= RETURN_RESERVE:
        parser.error('--run 总时限必须超过 5 秒，留出回正与停稳时间')

    def report(status, **fields):
        print(json.dumps(dict(status=status, action=args.action, backend=args.gaze_backend,
                              received_at_ms=time.time_ns() // 1_000_000, **fields),
                         ensure_ascii=False, allow_nan=False), flush=True)

    if not (args.run or args.probe):
        report('preview_only', detector=(FACE_DETECT if args.gaze_backend == 'haar' else IMAGE_TOPIC) if args.action == 'look_at_person' else None,
               pan_limit=PAN_LIMIT, tilt_limit=TILT_LIMIT, max_seconds=args.max_seconds)
        return 0
    if args.action != 'look_at_person':
        report('failed', code='CAPABILITY_UNAVAILABLE', message='揭牌对准仅允许 D 正式通道在 C 授权窗口执行', settled=False)
        return 1

    deadline = time.monotonic() + args.max_seconds
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda _signum, _frame: stop.set())
    try:
        import rospy
        rospy.init_node('d_gaze_probe' if args.probe else 'd_gaze_action',
                        anonymous=True, disable_signals=True)
        with ExitStack() as resources:
            resources.callback(rospy.signal_shutdown, 'D 注视结束')
            def make_reader():
                if args.gaze_backend == 'haar':
                    return FaceReader()
                reader = HogReader(args.gaze_backend)
                resources.callback(reader.close)
                return reader

            if args.probe:
                if args.gaze_backend == 'haar':
                    return probe(rospy, deadline, stop, report)
                return probe_hog(make_reader(), deadline, stop, report)
            # 先给头部订阅连接留出短窗口，未连接则由预检拒绝。
            head = HeadPublisher()
            resources.callback(head.close)
            stop.wait(0.25)
            code, message = run_look_at_person(head, deadline, stop, report, make_reader)
    except Exception as exc:
        report('failed', code='CAPABILITY_UNAVAILABLE' if args.probe else 'EXECUTOR_STATE_UNKNOWN',
               message=str(exc), settled=False)
        return 1
    if stop.is_set():
        code, message = 'CANCELLED', '已确认安全停姿，取消已生效'
    if code:
        report('failed', code=code, message=message, settled=True, physical_verified=False)
        return 1
    report('controller_completed', settled=True, physical_verified=False)
    return 0


if __name__ == '__main__':
    sys.exit(main())
