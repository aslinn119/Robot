#!/usr/bin/env python3
"""连接 C 的策略与动作队列。实机动作需显式选择 robot。"""
import argparse
import os
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS.parent / 'src'))

from robot_strategy.team_agent import DAgent, RefereeClient, RefereeError, log
from robot_strategy.team_motion import MotionHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', default='http://127.0.0.1:8780', help='C 服务地址')
    parser.add_argument('--mode', choices=('mock', 'robot'), default='mock')
    parser.add_argument('--strategy-only', action='store_true',
                        help='只在笔记本运行策略，支持 C 主线的无动作实机局')
    parser.add_argument('--configured-rules', action='store_true', help='向候选 C 声明可配置猜牌能力')
    parser.add_argument('--v2-session', action='store_true', help='执行增强会话按匿名玩家画像选定的策略')
    parser.add_argument('--check-only', action='store_true',
                        help='只读检查 C 版本和 D 通道权限，随后退出')
    parser.add_argument('--answer-style', choices=('standard', 'lively'), default='standard')
    parser.add_argument('--result-style', choices=('head', 'full-body'), default='full-body',
                        help='实机默认全身动作（加快偷笑/示教鞠躬/思考抬头）；head 仅保留头部动作用于无动作联调')
    parser.add_argument('--card-target', nargs=2, type=float, metavar=('YAW', 'PITCH'))
    args = parser.parse_args()
    if args.strategy_only and (args.mode != 'mock' or args.card_target is not None
                               or args.answer_style != 'standard'):
        parser.error('--strategy-only 使用默认 mock 设备模式，无需动作参数')
    token = os.environ.get('ROBAN_TOKEN_D')
    if not token:
        parser.error('请设置 C 分配的 ROBAN_TOKEN_D')
    if args.card_target is not None:
        try:
            from robot_strategy.head_motion import segments
        except ImportError:
            parser.error('当前动作资源缺少看牌轨迹接口，请使用已验证的动作版本')
        try:
            list(segments('look_at_cards', (0., 0.), 10., 1., card_target=args.card_target))
        except ValueError as exc:
            parser.error(str(exc))
    try:
        client = RefereeClient(args.server, token)
    except ValueError as exc:
        parser.error(str(exc))
    motion = None
    if not args.strategy_only:
        motion = MotionHandler(client, args.mode, SCRIPTS / 'head_action.py',
                               lively=args.answer_style == 'lively', card_target=args.card_target,
                               result_style=args.result_style)
    agent = DAgent(client, args.mode, motion, enable_configurable_rules=args.configured_rules or args.v2_session,
                   enable_v2_session=args.v2_session)
    try:
        if args.check_only:
            health = client.check(agent.lanes)
            log('C protocol={} instance={} D={} authorized lanes={}'.format(
                health['protocol_version'], client.server_instance, health['modules']['D'], ','.join(agent.lanes)))
            return 0
        return agent.run()
    except RefereeError as exc:
        log('D connection failed: ' + str(exc))
        hint = {
            'UNAUTHORIZED': '请核对 C 当前实例分配的 D 令牌',
            'FORBIDDEN': '令牌可识别，但角色没有 D 通道权限，请向 C 核对',
            'MODULE_CONFLICT': 'D 已绑定旧实例。停止旧进程，确认执行器空闲后由 C 复位',
            'INSTANCE_RETIRED': '当前实例已复位，请检查模块状态后重新启动 D',
            'REFEREE_UNREACHABLE': '请核对 C 的实际地址、8780 监听状态及局域网连通性',
        }.get(exc.code)
        if hint:
            log(hint)
        return 1


if __name__ == '__main__':
    sys.exit(main())
