"""视觉注视动作脚本：look_at_person / search_card 的 ROS 入口。

与 head_action.py 同构：init_node → 接管控制权 → 调 gaze_runner 执行 → 输出 JSON 回执 → 释放。
由 team_motion.py 通过 subprocess 调用（run_action），回执由 read_feedback 解析。

回执约定（C 的 VISUAL_ATTENTION §4）：
- 成功：{"status":"controller_completed","action":...,"settled":true}
- 失败但已停稳：{"status":"failed","action":...,"code":...,"message":...,"settled":true}
- 无法确认停稳：{"status":"failed","action":...,"code":"EXECUTOR_STATE_UNKNOWN","settled":false}
"""
import argparse
import json
import sys
import time

_LEJU = '/home/lemon/robot_ros_application/catkin_ws/src/ros_actions_node/scripts'
if _LEJU not in sys.path:
    sys.path.insert(0, _LEJU)

import rospy  # noqa: E402
from lejulib import SetBodyhubTo_setStatus, finishsend  # noqa: E402

from robot_strategy.gaze_runner import run_look_at_person, run_search_card  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('look_at_person', 'search_card'))
    parser.add_argument('--max-seconds', type=float, default=6.0)
    args = parser.parse_args()

    rospy.init_node('d_gaze_action', anonymous=True)
    try:
        if SetBodyhubTo_setStatus(2) is not True:
            print(json.dumps({'status': 'failed', 'action': args.action,
                              'code': 'CAPABILITY_UNAVAILABLE', 'message': '未取得机器人控制权',
                              'settled': False}), flush=True)
            return 1
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'action': args.action,
                          'code': 'EXECUTOR_STATE_UNKNOWN', 'message': '接管异常: {}'.format(exc),
                          'settled': False}), flush=True)
        return 1

    print(json.dumps({'status': 'started', 'action': args.action}), flush=True)

    deadline = time.monotonic() + args.max_seconds
    try:
        if args.action == 'look_at_person':
            ok, code, message = run_look_at_person(deadline, max_seconds=args.max_seconds)
        else:
            ok, code, message = run_search_card(deadline, max_seconds=args.max_seconds)
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'action': args.action,
                          'code': 'EXECUTOR_STATE_UNKNOWN', 'message': '执行异常: {}'.format(exc),
                          'settled': False}), flush=True)
        finishsend()
        return 1

    if ok:
        print(json.dumps({'status': 'controller_completed', 'action': args.action,
                          'settled': True}), flush=True)
    else:
        print(json.dumps({'status': 'failed', 'action': args.action, 'code': code,
                          'message': message, 'settled': True}), flush=True)
    finishsend()
    return 0


if __name__ == '__main__':
    sys.exit(main())
