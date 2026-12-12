#!/usr/bin/env python3
"""默认预览。--probe 只读人脸服务。--run 执行一次有限时长的实机注视。"""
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
    ACTION_BUDGET, FACE_DETECT, FaceReader, HeadPublisher, PAN_LIMIT, RETURN_RESERVE,
    TILT_LIMIT, run_look_at_person,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('look_at_person', 'search_card'))
    parser.add_argument('--max-seconds', type=float, default=ACTION_BUDGET,
                        help='总时限，含检测、回正和停稳确认（默认 12 秒）')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--run', action='store_true', help='仅在现场批准后执行实机动作')
    mode.add_argument('--probe', action='store_true', help='只读采样厂商人脸检测服务')
    args = parser.parse_args()
    if not math.isfinite(args.max_seconds) or not 0 < args.max_seconds <= ACTION_BUDGET:
        parser.error('--max-seconds 必须大于 0 且不超过 12 秒')
    if args.run and args.max_seconds <= RETURN_RESERVE:
        parser.error('--run 总时限必须超过 5 秒，留出回正与停稳时间')

    def report(status, **fields):
        print(json.dumps(dict(status=status, action=args.action,
                              received_at_ms=time.time_ns() // 1_000_000, **fields),
                         ensure_ascii=False, allow_nan=False), flush=True)

    if not (args.run or args.probe):
        report('preview_only', detector=FACE_DETECT if args.action == 'look_at_person' else None,
               pan_limit=PAN_LIMIT, tilt_limit=TILT_LIMIT, max_seconds=args.max_seconds)
        return 0
    if args.action != 'look_at_person':
        report('failed', code='CAPABILITY_UNAVAILABLE', message='实时卡牌位置源未接入', settled=False)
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
            if args.probe:
                reader = FaceReader()
                while not stop.is_set() and time.monotonic() < deadline - 0.45:
                    center = reader.read(deadline)
                    report('face_sample', center=center, raw=reader.last_detection)
                    stop.wait(0.10)
                return 0
            # 先给头部订阅连接留出短窗口，未连接则由预检拒绝。
            head = HeadPublisher()
            resources.callback(head.close)
            stop.wait(0.25)
            code, message = run_look_at_person(head, deadline, stop, report)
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
