"""正式 HTTP、正式 D 和程序化 A/B 上的增强会话回归。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

SERVICE = Path(__file__).resolve().parents[1]
REPO = SERVICE.parents[1]
sys.path.insert(0, str(SERVICE / 'tools'))
sys.path.insert(0, str(REPO / 'robot_strategy/src'))
from run_mock_acceptance import Lab, Refusal
from network_v1.managed import ManagedCoordinator
from network_v1.transport import create_server
from robot_strategy.configured_rules import COMPARISONS, Rules
from robot_strategy.team_agent import RefereeClient, RefereeError
from robot_strategy.v2_session.director import recommend_rule
from robot_strategy.v2_session.operator import SessionOperator
from threading import Thread


class SessionLab(Lab):
    def start(self):
        self.c = ManagedCoordinator(self.tokens, self.temp.name, enable_configurable_rules=True,
                                    enable_v2_session=True)
        self.server = create_server(self.c, 0, '127.0.0.1')
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = 'http://127.0.0.1:' + str(self.server.server_port)
        self.last_pulse = float('-inf')

    def beat(self, role):
        if role != 'D':
            return super().beat(role)

    def call(self, path, role='C', body=None, headers=None):
        try:
            return super().call(path, role, body, headers)
        except Refusal as error:
            if error.code != 'JOURNAL_UNAVAILABLE':
                raise
            return super().call(path, role, body, headers)

    def take(self, role='A', lane='main'):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            if time.monotonic() - self.last_pulse >= 1:
                self.beat('A')
                self.beat('B')
                self.last_pulse = time.monotonic()
            command = self.call('/api/v1/modules/%s/commands/next?lane=%s' % (role, lane),
                                role)['data']['command']
            if command:
                self.event(role, 'task.accepted', {}, command)
                self.event(role, 'task.started', {}, command)
                return command
            time.sleep(.05)
        state = self.state()
        raise AssertionError('等待正式命令超时：%s，裁判阶段 %s' % (role, state.get('phase')))


class V2SessionIntegration(unittest.TestCase):
    def test_live_d_personalization_and_continuous_session(self):
        lab = SessionLab()
        self.addCleanup(lab.close)
        trace = Path(lab.temp.name) / 'd.out'
        out = trace.open('w', encoding='utf-8')
        self.addCleanup(out.close)
        env = dict(os.environ, ROBAN_TOKEN_D=lab.tokens['D'], PYTHONUTF8='1')
        env.pop('ROBAN_STRATEGY_FILE', None)
        process = subprocess.Popen([sys.executable, '-B', '-u',
                                    str(REPO / 'robot_strategy/scripts/d_team_agent.py'),
                                    '--server', lab.base, '--strategy-only', '--v2-session'],
                                   env=env, stdout=out, stderr=subprocess.STDOUT)
        self.addCleanup(self.stop_process, process)
        console = RefereeClient(lab.base, lab.tokens['C'])
        session = SessionOperator(console, Path(lab.temp.name) / 'session', log=lambda _: None)
        prior = session.player_id

        rules = Rules('robot_hides', 7, 1, COMPARISONS)
        ids = []
        for index in range(3):
            game_id = self.open_game(lab, session, rules)
            ids.append(game_id)
            basis = session.round['basis']
            self.assertEqual((basis['strategy'], basis['n']), ('S1', index))
            self.assertNotIn('v2_lie_policy', lab.state())
            self.assertNotIn(prior, json.dumps(lab.state()))
            self.finish_robot_hides(lab, questions=6)
            review = session.collect()
            self.assertEqual(review.result['outcome'], 'guesser_win')
            self.assertEqual(len(session.memory.normal_records(prior)), index + 1)
            if index < 2:
                self.assertFalse(review.recommendation['changed'])
        self.assertEqual(review.recommendation['rules'].max_questions, 6)
        self.assertEqual(session.next_rules(review, accept=False), rules)
        proposed = session.next_rules(review, accept=True)
        self.assertEqual(proposed.max_questions, 6)

        recap = self.speak(lab, session, review)
        self.assertIn('减少到 6', recap)
        self.assertEqual(session.speak(review, wait_seconds=2), 'succeeded')
        with ThreadPoolExecutor(max_workers=1) as worker:
            decision = worker.submit(session.voice_decision, review, wait_seconds=7)
            command, result, _ = lab.input('confirm')
            self.assertEqual(command['game_id'], review.game_id)
            self.assertEqual(result['pending_version'], 1)
            self.assertTrue(decision.result(timeout=8))
        self.assertEqual(lab.state()['result']['outcome'], 'guesser_win')
        game_id = self.open_game(lab, session, proposed)
        self.assertNotIn(game_id, ids)
        self.assertEqual(lab.state()['rules']['max_questions'], 6)
        self.assertEqual((session.round['basis']['strategy'], session.round['basis']['n']), ('S0', 3))
        self.finish_robot_hides(lab, questions=6)
        review = session.collect()
        self.assertTrue(review.recommendation['cooldown'])
        self.assertIn('game_id=%s strategy=S1' % ids[0], trace.read_text(encoding='utf-8'))
        self.assertIn('game_id=%s strategy=S0' % game_id, trace.read_text(encoding='utf-8'))
        stale = dict(protocol_version='1.0', source='C', event_type='control.v2_recap',
                     command_id=None, input_epoch=review.input_epoch, game_id=ids[0],
                     request_id=uuid4().hex, payload={'text':'上一局旧播报。'})
        with self.assertRaises(RefereeError) as error:
            console.request('/events', stale)
        self.assertEqual(error.exception.code, 'STALE_INPUT')

        self.open_game(lab, session, Rules('player_hides', 6, 1, COMPARISONS))
        self.finish_player_hides(lab, lies=(1, 2))
        late = session.collect()
        self.assertEqual(late.result['reason_code'], 'EXCESS_LIES')
        self.assertIn('超过了我们约定的1次', late.observations[0])
        self.assertIsNone(late.recommendation)
        self.assertEqual(len(session.memory.records(prior)), 5)
        self.assertEqual(session.memory.normal_profile(prior)['hider']['n'], 0)
        self.speak(lab, session, late, fail=True)
        self.assertEqual(lab.state()['result']['reason_code'], 'EXCESS_LIES')

        self.open_game(lab, session, Rules('player_hides', 4, 0, COMPARISONS))
        self.finish_player_hides(lab, lies=())
        valid_hider = session.collect()
        self.assertEqual(valid_hider.result['outcome'], 'guesser_win')
        profile = session.memory.normal_profile(prior)
        self.assertEqual((profile['guesser']['n'], profile['hider']['n']), (4, 1))

        reopened = SessionOperator(RefereeClient(lab.base, lab.tokens['C']), session.directory.parent,
                                   log=lambda _: None)
        self.assertEqual(reopened.player_id, prior)
        self.assertEqual(len(reopened.memory.normal_records(prior)), 5)
        robot = SessionOperator(RefereeClient(lab.base, lab.tokens['C']), session.directory.parent,
                                runtime_mode='robot', log=lambda _: None)
        self.assertNotEqual(robot.player_id, prior)
        self.assertEqual(robot.memory.normal_records(robot.player_id), [])
        reopened.change_player()
        self.assertNotEqual(reopened.player_id, prior)
        self.assertEqual(reopened.memory.records(reopened.player_id), [])
        self.assertEqual(len(reopened.memory.records(prior)), 6)
        self.open_game(lab, reopened, Rules('robot_hides', 0, 0, COMPARISONS))
        self.finish_robot_hides(lab, questions=0)
        with patch.object(reopened.memory.store, '_save', side_effect=OSError('test failure')):
            recovered = reopened.collect()
        self.assertEqual(recovered.result['outcome'], 'guesser_win')
        self.assertEqual(reopened.memory.records(reopened.player_id), [])
        reopened.change_player(clear=True)
        self.assertEqual(len(reopened.memory.records(prior)), 6)

        self.open_game(lab, reopened, Rules('player_hides', 4, 0, COMPARISONS))
        lab.prompt()
        lab.prompt()
        lab.input('answer', answer=True)
        lab.control('exit')
        lab.prompt()
        exited = reopened.collect(details=True)
        self.assertEqual(exited.result['outcome'], 'exited')
        self.assertEqual(len(reopened.memory.records(reopened.player_id)[0]['history']), 1)
        self.assertIn('最终提交：未锁定', exited.details)
        recap = self.speak(lab, reopened, exited)
        self.assertIn('已退出，牌面未核验', recap)
        self.assertNotIn('实话', recap)
        self.assertNotIn('提交', recap)
        self.assertEqual(reopened.memory.normal_records(reopened.player_id), [])

        for basic in (None, Rules('robot_hides', 4, 0, COMPARISONS)):
            data = dict(protocol_version='1.0', mode='robot_hides', runtime_mode='mock')
            if basic:
                data['rules'] = basic.document()
            self.wait_ready(lab)
            console.request('/games', data, headers={'Idempotency-Key': uuid4().hex})
            self.finish_robot_hides(lab, questions=1)
            self.assertEqual(lab.state()['result']['outcome'], 'guesser_win')

    def test_difficulty_stays_in_rule_range(self):
        rules = Rules('robot_hides', 4, 4, COMPARISONS)
        same = dict(mode=rules.mode, max_questions=4, max_lies=4, question_types=list(COMPARISONS),
                    outcome='guesser_win')
        proposal = recommend_rule([same] * 3, rules.mode, rules)
        self.assertEqual(proposal['action'], 'keep')
        self.assertEqual(proposal['rules'], rules)

    def stop_process(self, process):
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=5)

    def wait_ready(self, lab):
        deadline = time.monotonic() + 7
        while time.monotonic() < deadline:
            lab.beat('A')
            lab.beat('B')
            if lab.call('/api/v1/health')['data']['modules']['D'] == 'ready':
                return
            time.sleep(.1)
        self.fail('真实 D 未就绪')

    def open_game(self, lab, session, rules):
        self.wait_ready(lab)
        return session.start(rules)

    def finish_robot_hides(self, lab, *, questions):
        lab.capture(7)
        cmd = lab.take('B')
        payload = cmd['payload']
        lab.done(cmd, dict(candidate_id=payload['candidate_id'],
                           candidate_version=payload['candidate_version'], confirmed=True))
        lab.prompt()
        for comparison, number in [('gt',1),('gt',2),('gt',3),('lt',9),('eq',7),('eq',8)][:questions]:
            lab.input('question', comparison=comparison, number=number)
            lab.prompt()
        lab.input('final_submit', number=7)
        lab.prompt()
        lab.input('confirm')
        lab.prompt()

    def finish_player_hides(self, lab, *, lies):
        lab.prompt()
        n = 0
        while True:
            lab.prompt()
            state = lab.state()
            self.assertIsNone(state['result'])
            if state['phase'] == 'waiting_final_confirm':
                lab.input('confirm')
                lab.capture(3)
                lab.prompt()
                lab.input('confirm')
                lab.prompt()
                return
            q = state['locked_question']
            answer = dict(gt=3 > q['number'], lt=3 < q['number'], eq=3 == q['number'])[q['comparison']]
            n += 1
            lab.input('answer', answer=not answer if n in lies else answer)

    def speak(self, lab, session, review, *, fail=False):
        with ThreadPoolExecutor(max_workers=1) as worker:
            future = worker.submit(session.speak, review, wait_seconds=6)
            cmd = lab.take('A')
            self.assertEqual(cmd['game_id'], review.game_id)
            self.assertEqual(cmd['command_type'], 'speech.say')
            if fail:
                lab.event('A', 'task.result', dict(status='failed', result=None,
                          error=dict(code='TTS_FAILED', message='test failure')), cmd)
            else:
                lab.done(cmd, {'spoken': True})
            self.assertEqual(future.result(timeout=8), 'failed' if fail else 'succeeded')
            return cmd['payload']['text']
