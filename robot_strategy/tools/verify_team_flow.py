"""用真实 v1.0 HTTP 处理器验证 A/B/C/D 两种玩法，设备全部为替身。"""
import argparse
from http.client import HTTPResponse
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request
from uuid import uuid4


class MemorySocket:
    def __init__(self, data):
        self.data = data
        self.output = bytearray()

    def makefile(self, *args):
        return BytesIO(self.data)

    def sendall(self, data):
        self.output.extend(data)


class InProcessOpener:
    """复用 12 月 3 日动作验收的 HTTP 替身，省去回环连接。"""

    def __init__(self, server):
        self.server = server

    def open(self, request, timeout):
        response = self.exchange(request)
        if response.status >= 400:
            raise HTTPError(request.full_url, response.status, response.reason, response.headers, response)
        return response

    def exchange(self, request):
        body = request.data or b''
        lines = [f'{request.get_method()} {request.selector} HTTP/1.1', 'Connection: close',
                 f'Content-Length: {len(body)}']
        lines.extend(f'{key}: {value}' for key, value in request.header_items())
        sock = MemorySocket(('\r\n'.join(lines) + '\r\n\r\n').encode('ascii') + body)
        self.server.RequestHandlerClass(sock, ('127.0.0.1', 43210), self.server)
        response = HTTPResponse(MemorySocket(bytes(sock.output)))
        response.begin()
        return response


class InProcessConnection:
    """为 B 的直连 HTTP 实现复用同一内存处理器。"""

    def __init__(self, opener, base):
        self.opener = opener
        self.base = base
        self.sock = self

    def connect(self):
        pass

    def settimeout(self, _):
        pass

    def request(self, method, target, body, headers):
        self.pending = Request(self.base + target, body, headers, method=method)

    def getresponse(self):
        return self.opener.exchange(self.pending)

    def close(self):
        pass


def answer_text(state, allowed, corrected):
    if 'confirm' in allowed:
        return '确认'
    if 'answer' in allowed:
        question = state['locked_question']
        number = question['number']
        truth = {'gt': 7 > number, 'lt': 7 < number, 'eq': 7 == number}[question['comparison']]
        if not state['history'] and not corrected:
            truth = not truth
        return '是' if truth else '不是'
    assert state['phase'] == 'waiting_question', state['phase']
    return '大于五吗' if not state['history'] else '我确定是七'


def verify(team, motion_candidate=False, referee_dir=None):
    d_src = Path(__file__).resolve().parents[1] / 'src'
    sys.path[:0] = [str(path) for path in (
        d_src, (referee_dir or team / 'robot_referee/network_service') / 'src',
        team / 'robot_speech/src', team / 'robot_cards/stage2',
    )]
    from network_v1.managed import ManagedCoordinator
    from network_v1.transport import ProtocolError, create_server
    from robot_strategy.team_agent import DAgent, RefereeClient, RefereeError, failure, result
    from robot_strategy.team_motion import MotionHandler
    from robot_speech.command_agent import CommandAgent
    from robot_speech.http_client import HttpRefereeClient
    from robot_speech.simulated_devices import ScriptedInput, SimulatedSpeaker
    from robot_speech.speech_commands import default_handlers
    from worker import Worker, HttpClient, VisionService
    from mock_camera import MockCamera

    tokens = {role: uuid4().hex for role in 'ABCD'}
    def confirmed(payload, *_):
        return dict(candidate_id=payload['candidate_id'],
                    candidate_version=payload['candidate_version'], confirmed=True)

    with TemporaryDirectory(dir=team) as directory:
        options = (dict(enable_motion=True, enable_result_motion=True, enable_card_motion=True)
                   if motion_candidate else {})
        referee = ManagedCoordinator(tokens, directory, enable_robot=True, **options)
        with create_server(referee, 0) as server:
            opener = InProcessOpener(server)
            base = 'http://127.0.0.1:' + str(server.server_port)
            client = RefereeClient(base, tokens['D'])
            client.opener = opener
            runtime = 'robot' if motion_candidate else 'mock'
            script = Path(__file__).resolve().parents[1] / 'scripts/head_action.py'
            motion = (MotionHandler(client, runtime, script, card_target=(0, 12), result_style='full-body')
                      if motion_candidate else None)
            d = DAgent(client, runtime, motion)
            assert client.check(d.lanes)['modules']['D'] == 'offline'
            assert 'D' not in referee.modules
            for token, code in ((tokens['A'], 'FORBIDDEN'), (uuid4().hex, 'UNAUTHORIZED')):
                wrong_client = RefereeClient(base, token)
                wrong_client.opener = opener
                try:
                    wrong_client.check(d.lanes)
                    raise AssertionError('Incorrect token accepted')
                except RefereeError as exc:
                    assert exc.code == code, exc.code
            d.heartbeat()

            a_client = HttpRefereeClient(base, tokens['A'], source='A')
            transcript = ''
            handlers = default_handlers(SimulatedSpeaker(), ScriptedInput([lambda: transcript] * 120))
            a = CommandAgent(a_client, handlers, runtime_mode=runtime)
            b_client = HttpClient(base, tokens['B'])
            with patch.dict('os.environ', {'ROBAN_MOCK_CARD': '7'}):
                camera = MockCamera()
            camera.evidence_dir = directory
            b = Worker(b_client, VisionService(camera, b_client.upload_evidence), runtime)

            with patch('urllib.request.urlopen', opener.open), patch('http_client.urlopen', opener.open), \
                    patch('http.client.HTTPConnection', lambda *args, **kwargs: InProcessConnection(opener, base)), \
                    patch('vision_service.private_confirm', confirmed):
                b.server_id = b_client.health()['server_instance_id']
                # 单独验证 C 准入规则。两份设备声明是测试输入。
                CommandAgent(a_client, handlers, runtime_mode='robot').post_heartbeat()
                b_client.heartbeat(runtime_mode='robot')
                referee.robot_requirements()
                print('Robot admission accepted:', ','.join(d.lanes))
                if motion_candidate:
                    # 用同一个 D 实例声明纯策略，证明候选实机局要求动作能力。
                    DAgent(client, 'mock', None).heartbeat()
                    try:
                        referee.robot_requirements()
                    except ProtocolError as exc:
                        assert exc.code == 'CAPABILITY_UNAVAILABLE', exc.code
                    else:
                        raise AssertionError('Motion-enabled referee admitted strategy-only D')

                for mode in ('robot_hides', 'player_hides'):
                    d.heartbeat()
                    a.post_heartbeat()
                    b_client.heartbeat(runtime_mode=runtime)
                    next_heartbeat = monotonic() + 2
                    referee.create_game('C', dict(
                        protocol_version='1.0', mode=mode, runtime_mode=runtime), uuid4().hex)
                    captures, corrected = [], False
                    tasks, replayed = [], False
                    for _ in range(120):
                        state = client.request('/state/public')['state']
                        if state['phase'] == 'finished' and not motion_candidate:
                            break
                        assert not state['paused'], state['phase']
                        if monotonic() >= next_heartbeat:
                            d.heartbeat()
                            a.post_heartbeat()
                            b_client.heartbeat(runtime_mode=runtime)
                            next_heartbeat = monotonic() + 2
                        if motion_candidate and (cmd := client.next_command('motion', wait_ms=0)):
                            action = cmd['payload']['action']
                            if action in ('celebrate', 'bow'):
                                assert state['phase'] == 'finished'
                                try:
                                    referee.create_game('C', dict(protocol_version='1.0',
                                                        mode=mode, runtime_mode=runtime), uuid4().hex)
                                except ProtocolError as exc:
                                    assert exc.code == 'EXECUTOR_NOT_IDLE', exc.code
                                else:
                                    raise AssertionError('New game displaced queued result motion')
                            if action in ('nod', 'shake', 'celebrate', 'bow', 'think'):
                                group = cmd['payload']['sync_group_id']
                                sync = [t for t in referee.tasks.values() if t['command']['command_type'] == 'speech.say'
                                        and t['command']['payload']['sync_group_id'] == group]
                                if action == 'think':
                                    assert len(sync) == 1 and '_started_at' not in sync[0], sync
                                    assert a_client.pull_command(module='A', lane='main', wait_ms=0) is None
                                else:
                                    assert len(sync) == 1 and '_started_at' in sync[0], sync
                                if action in ('nod', 'shake'):
                                    assert action == ('nod' if sync[0]['command']['payload']['text'] == '是。' else 'shake')
                            if action == 'reset_pose':
                                assert captures and b_client.next_command() is None
                                assert a_client.pull_command(module='A', lane='main', wait_ms=0) is None
                            # 设备层替身只替代 ROS 命令，D 的协议校验仍实际执行。
                            known_failure = action in ('nod', 'shake') and not any(
                                kind in tasks for kind in ('nod', 'shake'))
                            outcome = failure('ACTION_FAILED', '测试：动作启动前失败') if known_failure else result({})
                            with patch.object(motion, 'run_action', return_value=outcome) as device:
                                assert d.run_task('motion', cmd)
                                if action == 'think':
                                    assert [call.args[1] for call in device.call_args_list] == ['think', 'center']
                                else:
                                    device.assert_called_once()
                                if action in ('bow', 'celebrate'):
                                    assert device.call_args.args[1] == ('lose' if action == 'bow' else 'win_fast')
                            terminal = client.request('/commands/' + cmd['command_id'])
                            assert terminal['status'] == ('failed' if known_failure else 'succeeded'), terminal
                            tasks.append(action)
                            continue
                        cmd = client.next_command('strategy', wait_ms=0)
                        if cmd:
                            if mode == 'player_hides':
                                assert set(cmd['payload']) == {
                                    'purpose', 'mode', 'history', 'remaining_questions', 'max_lies'}
                            assert d.run_task('strategy', cmd)
                            continue
                        cmd = b_client.next_command()
                        if cmd:
                            if cmd['command_type'] == 'vision.capture':
                                if mode == 'player_hides':
                                    assert state['final_submission'] == 7
                                if motion_candidate:
                                    assert tasks == ['look_at_cards'], tasks
                                captures.append(cmd['payload']['purpose'])
                            b.execute(cmd)
                            assert b.completed[cmd['command_id']]['status'] == 'success'
                            continue
                        cmd = a_client.pull_command(module='A', lane='main', wait_ms=0)
                        if motion_candidate and state['phase'] == 'finished' and not cmd:
                            break
                        assert cmd, state['phase']
                        if cmd['command_type'] == 'speech.listen':
                            allowed = cmd['payload']['allowed_intents']
                            if 'correct_answer' in allowed and not corrected:
                                original = state['history'][-1]['answer']
                                transcript = '上一题我答错了，应该不是' if original else '上一题我答错了，应该是'
                                assert a.handle(cmd)
                                changed = client.request('/state/public')['state']
                                assert changed['remaining_questions'] == state['remaining_questions']
                                assert changed['history'][-1]['answer'] is not original
                                assert changed['input_epoch'] > state['input_epoch']
                                corrected = True
                                continue
                            transcript = answer_text(state, allowed, corrected)
                            if motion_candidate and mode == 'robot_hides' and 'question' in allowed:
                                rounds = len(state['history'])
                                if rounds == 1 and not replayed:
                                    before = len(tasks)
                                    transcript = '再说一遍'
                                    assert a.handle(cmd)
                                    replay = a_client.pull_command(module='A', lane='main', wait_ms=0)
                                    assert replay['payload']['text'] == ('是。' if state['history'][-1]['answer'] else '不是。')
                                    assert a.handle(replay)
                                    assert client.next_command('motion', wait_ms=0) is None
                                    assert len(tasks) == before and client.request('/state/public')['state']['history'] == state['history']
                                    replayed = True
                                    continue
                                if rounds < 4:
                                    transcript = '大于五吗' if rounds < 2 else '小于五吗'
                        assert a.handle(cmd)
                    else:
                        raise AssertionError('Game did not finish: ' + mode)
                    assert state['result']['outcome'] == 'guesser_win', state['result']
                    assert state['final_submission'] == 7
                    assert 7 - state['remaining_questions'] == len(state['history'])
                    assert 1 <= len(state['history']) <= 7
                    assert captures == (['registration'] if mode == 'robot_hides' else ['reveal'])
                    assert corrected == (mode == 'player_hides')
                    assert client.next_command('motion', wait_ms=0) is None
                    if motion_candidate and mode == 'robot_hides':
                        assert replayed and tasks[:2] == ['look_at_cards', 'reset_pose'] and tasks[-1] == 'bow', tasks
                        assert len(tasks[2:-1]) == 4 and set(tasks[2:-1]) == {'nod', 'shake'}, tasks
                    elif motion_candidate:
                        assert tasks == ['look_at_cards', 'reset_pose', 'celebrate'], tasks
                    print(mode, 'passed; questions:', len(state['history']), 'captures:', captures, 'correction:', corrected)
                    if motion_candidate:
                        print('Motion tasks:', ', '.join(tasks))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('team_tree', type=Path, help='包含 B stage2、A 恢复分支与 C 主线的本地副本')
    parser.add_argument('--motion-candidate', action='store_true', help='验证已应用 C 动作候选补丁的副本，全部设备为替身')
    parser.add_argument('--referee-dir', type=Path, help='单独指定 C 裁判目录，复用原有 A/B 替身')
    args = parser.parse_args()
    verify(args.team_tree.resolve(), args.motion_candidate, args.referee_dir)
