"""Local mock coordinator; role tokens must be supplied through environment."""
import argparse
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from network_v1.managed import ManagedCoordinator
from threading import Event, Thread
from network_v1.transport import ProtocolError
from network_v1.transport import create_server


def main():
    parser = argparse.ArgumentParser(description='Roban protocol 1.0 mock coordinator')
    parser.add_argument('--port', type=int, default=8780)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--enable-robot', action='store_true', help='查验模块状态后允许实机对局')
    parser.add_argument('--enable-configurable-rules', action='store_true', help='允许 C 确认后创建带生成规则的对局')
    parser.add_argument('--enable-v2-session', action='store_true', help='接受增强会话的策略建议与局后复盘')
    parser.add_argument('--enable-motion', action='store_true', help='自动协调答语、思考回正和胜败动作')
    parser.add_argument('--thinking-action',choices=['think','look_at_person'],default='think',help='Opt-in person gaze; falls back to think when capability missing')
    parser.add_argument('--enable-card-search',action='store_true',help='Opt-in search only in authorized capture phases')
    parser.add_argument('--journal-dir', type=Path, default=Path(__file__).resolve().parents[1] / 'runtime' / 'network_private')
    parser.add_argument('--listen-seconds', type=int, default=30, help='Listening window, 5..120 seconds; completion has an extra 5 seconds')
    args = parser.parse_args()
    if not 5 <= args.listen_seconds <= 120:
        parser.error('--listen-seconds must be from 5 to 120')
    if (args.thinking_action!='think' or args.enable_card_search) and not args.enable_motion:
        parser.error('Visual attention requires --enable-motion')
    if args.enable_motion and not args.enable_robot:
        parser.error('--enable-motion 需要 --enable-robot')
    if args.enable_v2_session and not args.enable_configurable_rules:
        parser.error('--enable-v2-session 需要 --enable-configurable-rules')
    tokens = {r: os.environ.get('ROBAN_TOKEN_' + r, '') for r in 'ABCD'}
    if not all(tokens.values()) or len(set(tokens.values())) != 4:
        parser.error('Set four distinct ROBAN_TOKEN_A/B/C/D environment variables first.')
    try:
        coordinator = ManagedCoordinator(tokens, args.journal_dir, enable_robot=args.enable_robot,
                                         listen_seconds=args.listen_seconds, enable_motion=args.enable_motion,
                                         thinking_action=args.thinking_action,enable_card_search=args.enable_card_search,
                                         enable_configurable_rules=args.enable_configurable_rules,
                                         enable_v2_session=args.enable_v2_session)
    except (ValueError, OSError, KeyError, TypeError):
        parser.error('Cannot load network journal. Check runtime/network_private/network_private.json; original data is preserved.')
    server = create_server(coordinator, args.port, args.host)
    stop = Event()
    def deadlines():
        while not stop.wait(0.25):
            try:
                coordinator.tick()
            except ProtocolError as error:
                print('Deadline journal unavailable:', error.code)
    worker = Thread(target=deadlines, daemon=True)
    worker.start()
    print('Referee: http://%s:%s (robot_enabled=%s; motion_enabled=%s)' % (
        args.host, server.server_port, args.enable_robot, args.enable_motion))
    print('New C session: A/B/D must reconnect with fresh instance IDs; previous IDs are retired.')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        worker.join(timeout=2)
        server.server_close()


if __name__ == '__main__':
    main()
