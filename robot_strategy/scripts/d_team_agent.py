#!/usr/bin/env python3
"""连接 C 的策略与动作队列。实机动作需显式选择 robot。"""
import argparse
import os
import signal
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS.parent / 'src'))

from robot_strategy.team_agent import DAgent, RefereeClient, RefereeError, log
from robot_strategy.team_motion import MotionHandler
from robot_strategy.bodyhub_session import BodyHubSession
from robot_strategy.gaze_runner import BACKENDS, DEFAULT_BACKEND


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', default='http://127.0.0.1:8780', help='C 服务地址')
    parser.add_argument('--mode', choices=('mock', 'robot'), default='mock')
    parser.add_argument('--strategy-only', action='store_true',
                        help='只在笔记本运行策略，支持 C 主线的无动作实机局')
    parser.add_argument('--configured-rules', action='store_true', help='向候选 C 声明可配置猜牌能力')
    parser.add_argument('--v2-session', action='store_true', help='执行增强会话按匿名玩家画像选定的策略')
    parser.add_argument('--enable-card-alignment', action='store_true',
                        help='仅揭牌时微调已入镜卡牌，需 C 的 --enable-card-search')
    parser.add_argument('--enable-person-gaze', action='store_true',
                        help='声明人脸注视能力，供启用该调度的 C 调用')
    parser.add_argument('--gaze-backend', choices=BACKENDS, default=DEFAULT_BACKEND,
                        help='注视检测器，默认 hog320，仅启用注视时使用')
    parser.add_argument('--nod-amplitude', type=float, help='标准点头幅度，原默认 10 度')
    parser.add_argument('--shake-amplitude', type=float, help='标准摇头单侧幅度，原默认 12 度')
    parser.add_argument('--answer-segment-seconds', type=float,
                        help='标准点头和摇头的每段时长，现场已测时长为 1 秒')
    parser.add_argument('--bodyhub-session', choices=('reuse', 'prepare'),
                        help='实机会话预检；prepare 仅在空闲且现场批准时申请控制权')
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
    if args.enable_person_gaze and args.result_style != 'full-body':
        parser.error('人脸注视需要 full-body，以支持无脸时回退思考动作')
    amplitudes = (args.nod_amplitude, args.shake_amplitude)
    tuning = any(v is not None for v in (*amplitudes, args.answer_segment_seconds))
    if (args.enable_person_gaze or args.enable_card_alignment or args.bodyhub_session or tuning) and (
            args.mode != 'robot' or args.strategy_only):
        parser.error('人脸注视、揭牌对准、动作幅度和 BodyHub 会话需要实机动作通道')
    if args.answer_style == 'lively' and tuning:
        parser.error('短节拍使用固定轨迹，自定义幅度请使用 standard')
    for value, maximum, flag in zip(amplitudes, (15., 20.), ('nod', 'shake')):
        if value is not None and not 0. < value <= maximum:
            parser.error('--{}-amplitude 必须大于 0 且不超过 {:g} 度'.format(flag, maximum))
    if args.answer_segment_seconds is not None and not 0.7 <= args.answer_segment_seconds <= 1.0:
        parser.error('--answer-segment-seconds 需在现有 0.7 至已实测 1.0 秒范围内')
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
                               result_style=args.result_style, person_gaze=args.enable_person_gaze,
                               gaze_backend=args.gaze_backend, card_alignment=args.enable_card_alignment,
                               nod_amplitude=args.nod_amplitude, shake_amplitude=args.shake_amplitude,
                               answer_segment_seconds=args.answer_segment_seconds)
    agent = DAgent(client, args.mode, motion, enable_configurable_rules=args.configured_rules or args.v2_session,
                   enable_v2_session=args.v2_session)
    try:
        if args.check_only:
            health = client.check(agent.lanes)
            log('C protocol={} instance={} D={} authorized lanes={}'.format(
                health['protocol_version'], client.server_instance, health['modules']['D'], ','.join(agent.lanes)))
            return 0
        if args.bodyhub_session is None:
            return agent.run()
        # SIGTERM 和 Ctrl+C 均先让动作线程完成收尾。
        signal.signal(signal.SIGTERM, lambda _signum, _frame: agent.stop.set())
        client.check(agent.lanes)
        with BodyHubSession(
                args.bodyhub_session, person_gaze=args.enable_person_gaze,
                gaze_backend=args.gaze_backend,
                safe_to_release=lambda: not agent.unknown_motion):
            return agent.run()
    except (OSError, RuntimeError) as exc:
        if not isinstance(exc, RefereeError):
            log('D startup or BodyHub session failed: ' + str(exc))
            return 1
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
