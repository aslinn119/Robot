#!/usr/bin/env python3
"""连接 C 的策略与动作队列。默认模拟，实机需显式选择 robot。"""
import argparse
import os
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS.parent / 'src'))

from robot_strategy.team_agent import DAgent, RefereeClient, RefereeError, log
from robot_strategy.team_motion import MotionHandler
from robot_strategy.head_motion import segments


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', default='http://127.0.0.1:8780', help='C 服务地址')
    parser.add_argument('--mode', choices=('mock', 'robot'), default='mock')
    parser.add_argument('--answer-style', choices=('standard', 'lively'), default='standard')
    parser.add_argument('--card-target', nargs=2, type=float, metavar=('YAW', 'PITCH'))
    args = parser.parse_args()
    token = os.environ.get('ROBAN_TOKEN_D')
    if not token:
        parser.error('请设置 C 分配的 ROBAN_TOKEN_D')
    if args.card_target is not None:
        try:
            list(segments('look_at_cards', (0., 0.), 10., 1., card_target=args.card_target))
        except ValueError as exc:
            parser.error(str(exc))
    client = RefereeClient(args.server, token)
    motion = MotionHandler(client, args.mode, SCRIPTS / 'head_action.py',
                           lively=args.answer_style == 'lively', card_target=args.card_target)
    try:
        return DAgent(client, args.mode, motion).run()
    except RefereeError as exc:
        log('D connection failed: ' + str(exc))
        return 1


if __name__ == '__main__':
    sys.exit(main())
