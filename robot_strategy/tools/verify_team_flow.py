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
        body = request.data or b''
        lines = [f'{request.get_method()} {request.selector} HTTP/1.1', 'Connection: close',
                 f'Content-Length: {len(body)}']
        lines.extend(f'{key}: {value}' for key, value in request.header_items())
        sock = MemorySocket(('\r\n'.join(lines) + '\r\n\r\n').encode('ascii') + body)
        self.server.RequestHandlerClass(sock, ('127.0.0.1', 43210), self.server)
        response = HTTPResponse(MemorySocket(bytes(sock.output)))
        response.begin()
        if response.status >= 400:
            raise HTTPError(request.full_url, response.status, response.reason, response.headers, response)
        return response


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


def verify(team):
    d_src = Path(__file__).resolve().parents[1] / 'src'
    sys.path[:0] = [str(path) for path in (
        d_src, team / 'robot_referee/network_service/src',
        team / 'robot_speech/src', team / 'robot_cards/stage2',
    )]
    from network_v1.managed import ManagedCoordinator
    from network_v1.transport import create_server
    from robot_strategy.team_agent import DAgent, RefereeClient, RefereeError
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
        referee = ManagedCoordinator(tokens, directory, enable_robot=True)
        with create_server(referee, 0) as server:
            opener = InProcessOpener(server)
            base = 'http://127.0.0.1:' + str(server.server_port)
            client = RefereeClient(base, tokens['D'])
            client.opener = opener
            d = DAgent(client, 'mock', None)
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
            a = CommandAgent(a_client, handlers)
            b_client = HttpClient(base, tokens['B'])
            with patch.dict('os.environ', {'ROBAN_MOCK_CARD': '7'}):
                camera = MockCamera()
            camera.evidence_dir = directory
            b = Worker(b_client, VisionService(camera, b_client.upload_evidence), 'mock')

            with patch('urllib.request.urlopen', opener.open), patch('http_client.urlopen', opener.open), \
                    patch('vision_service.private_confirm', confirmed):
                # 单独验证 C 准入规则。两份设备声明是测试输入。
                CommandAgent(a_client, handlers, runtime_mode='robot').post_heartbeat()
                b_client.heartbeat(runtime_mode='robot')
                referee.robot_requirements()
                print('Robot admission: strategy-only D accepted with simulated A/B readiness')

                for mode in ('robot_hides', 'player_hides'):
                    d.heartbeat()
                    a.post_heartbeat()
                    b_client.heartbeat(runtime_mode='mock')
                    next_heartbeat = monotonic() + 2
                    referee.create_game('C', dict(
                        protocol_version='1.0', mode=mode, runtime_mode='mock'), uuid4().hex)
                    captures, corrected = [], False
                    for _ in range(120):
                        state = client.request('/state/public')['state']
                        if state['phase'] == 'finished':
                            break
                        assert not state['paused'], state['phase']
                        if monotonic() >= next_heartbeat:
                            d.heartbeat()
                            a.post_heartbeat()
                            b_client.heartbeat(runtime_mode='mock')
                            next_heartbeat = monotonic() + 2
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
                                captures.append(cmd['payload']['purpose'])
                            b.execute(cmd)
                            assert b.completed[cmd['command_id']]['status'] == 'success'
                            continue
                        cmd = a_client.pull_command(module='A', lane='main', wait_ms=0)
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
                    print(mode, 'passed; questions:', len(state['history']), 'captures:', captures, 'correction:', corrected)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('team_tree', type=Path, help='包含 B stage2、A 恢复分支与 C 主线的本地副本')
    verify(parser.parse_args().team_tree.resolve())
