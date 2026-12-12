"""从 C 公开报告验证终局事实、终端与播报。"""
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from uuid import UUID, uuid4

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE.parents[1] / 'robot_strategy/src'))
from network_v1.reports import build_report
from robot_strategy.configured_rules import original_rules
from robot_strategy.v2_session.operator import SessionOperator
from robot_strategy.v2_session.report_adapter import adapt_report


class ReportClient:
    server_instance = 'a' * 32

    def __init__(self, state):
        self.state = state

    def request(self, path, *, raw_json=False):
        if path == '/health':
            return {}
        expected = '/games/' + self.state['game_id']
        if path == expected + '/public':
            return {'state': self.state}
        if path == expected + '/export?format=json' and raw_json:
            return build_report(self.state)
        raise AssertionError(path)


def question(comparison='gt', number=5, answer=True):
    return dict(question_id=uuid4().hex, comparison=comparison, number=number, answer=answer)


class ReviewFactsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def collect(self, *, mode='player_hides', outcome='exited', reason='USER_EXIT',
                history=(), submission=None, revealed=None, lies=None):
        rules = original_rules(mode)
        state = dict(game_id=uuid4().hex, mode=mode, phase='finished', input_epoch=1,
                     runtime_mode='mock', rules=rules.document(), rule_hash=rules.digest,
                     history=list(history), remaining_questions=rules.max_questions - len(history),
                     final_submission=submission, result=dict(outcome=outcome, reason_code=reason,
                     revealed_number=revealed, lie_count=None if lies is None else len(lies),
                     lie_rounds=lies or []))
        operator = SessionOperator(ReportClient(state), self.directory, log=lambda _: None)
        operator.round = dict(player_id=operator.player_id, game_id=state['game_id'],
                              rules=rules.document(), basis={})
        review = operator.collect(details=True)
        return operator, review, adapt_report(build_report(state))

    def assert_no_unverified_claim(self, review):
        for text in (review.details, review.speech(), ' '.join(review.observations)):
            for claim in ('全程都说了实话', '用了说谎机会', '猜中', '真实数字是'):
                self.assertNotIn(claim, text)

    def test_exit_without_questions_or_submission(self):
        operator, review, data = self.collect()
        self.assertIsNone(data['lie_count'])
        self.assertFalse(data['verified'])
        self.assertEqual(review.observations, [])
        self.assertIn('已退出，牌面未核验', review.speech())
        self.assertIn('暂无已确认问答', review.details)
        self.assert_no_unverified_claim(review)
        self.assertEqual(operator.memory.normal_records(operator.player_id), [])

    def test_exit_with_questions_preserves_observed_behavior(self):
        for history in ([question()], [question(), question(answer=False)]):
            with self.subTest(questions=len(history)):
                operator, review, data = self.collect(history=history)
                self.assertIsNone(data['final_submission'])
                self.assertIn('最终提交：未锁定', review.details)
                self.assertNotIn('后就提交', review.details + review.speech())
                self.assertIn('已退出，牌面未核验', review.speech())
                if len(history) == 2:
                    self.assertIn('两次回答不一样', review.speech())
                self.assert_no_unverified_claim(review)
                self.assertEqual(operator.memory.normal_records(operator.player_id), [])

    def test_locked_submission_without_reveal_remains_unverified(self):
        for outcome, reason, status in (
            ('exited', 'UNVERIFIED', '已退出'),
            ('interrupted', 'SERVER_INTERRUPTED', '已中断'),
            ('invalid', 'REVEAL_MISMATCH', '已结束'),
        ):
            with self.subTest(outcome=outcome):
                operator, review, data = self.collect(outcome=outcome, reason=reason,
                                                      history=[question()], submission=7)
                self.assertEqual(data['final_submission'], 7)
                self.assertIsNone(data['lie_count'])
                self.assertIn('最终提交：7', review.details)
                self.assertIn(status + '，牌面未核验', review.speech())
                self.assert_no_unverified_claim(review)
                self.assertIsNone(review.recommendation)
                self.assertEqual(operator.memory.normal_records(operator.player_id), [])

    def test_normal_both_roles_and_excess_lies(self):
        operator, review, data = self.collect(mode='robot_hides', outcome='hider_win', reason='WRONG_GUESS',
                                               history=[question()], submission=6, revealed=7, lies=[])
        self.assertTrue(data['verified'])
        self.assertIn('你猜了 6，真实数字是 7', review.details)
        self.assertIn('你没有问完规定的次数', review.details)
        self.assertEqual(operator.memory.normal_profile(operator.player_id)['guesser']['n'], 1)

        operator, review, data = self.collect(outcome='guesser_win', reason='CORRECT_GUESS',
                                               history=[question()], submission=7, revealed=7, lies=[])
        self.assertEqual(data['lie_count'], 0)
        self.assertIn('我猜中了 7', review.details)
        self.assertIn('全程都说了实话', review.speech())
        self.assertEqual(operator.memory.normal_profile(operator.player_id)['hider']['n'], 1)

        operator, review, data = self.collect(outcome='invalid', reason='EXCESS_LIES',
                                               history=[question(answer=False), question('lt', 9, False)],
                                               submission=3, revealed=7, lies=[1, 2])
        self.assertEqual(data['lie_count'], 2)
        self.assertIn('第1问和第2问说了谎', review.speech())
        self.assertIn('我最终提交的是3', review.details)
        self.assertEqual(operator.memory.normal_profile(operator.player_id)['hider']['n'], 1)
        self.assertIn('已核验的 1 局', ' '.join(review.memory_observations))

    def test_inconsistent_normal_flag_does_not_enter_profile(self):
        operator, review, data = self.collect(outcome='guesser_win', reason='CORRECT_GUESS',
                                               history=[question()], submission=7)
        self.assertFalse(data['verified'])
        self.assert_no_unverified_claim(review)
        self.assertEqual(operator.memory.normal_records(operator.player_id), [])


class OpenConfiguredGameTests(unittest.TestCase):
    def test_cli_sends_own_instance_header(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                requests.append((self.path, self.headers.get('X-Roban-Instance'),
                                 self.headers.get('Idempotency-Key')))
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(201)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

        with HTTPServer(('127.0.0.1', 0), Handler) as server, tempfile.TemporaryDirectory() as folder:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            rule_file = Path(folder) / 'rule.json'
            rule_file.write_text(json.dumps(original_rules('robot_hides').document()), encoding='utf-8')
            env = dict(os.environ, ROBAN_TOKEN_C='synthetic-test-token', NO_PROXY='127.0.0.1,localhost')
            key = uuid4().hex
            command = [sys.executable, '-B', '-X', 'utf8', str(SERVICE / 'tools/open_configured_game.py'),
                       '--server', 'http://127.0.0.1:%d' % server.server_port,
                       '--rule', str(rule_file), '--idempotency-key', key, '--yes']
            try:
                for _ in range(2):
                    child = subprocess.run(command, env=env, capture_output=True, timeout=8)
                    self.assertEqual(child.returncode, 0, child.stderr.decode('utf-8'))
            finally:
                server.shutdown()
                thread.join(timeout=5)
        self.assertEqual(len(requests), 2)
        for path, instance, idempotency in requests:
            self.assertEqual(path, '/api/v1/games')
            self.assertEqual(UUID(instance).version, 4)
            self.assertEqual(UUID(instance).hex, instance)
            self.assertEqual(idempotency, key)
            self.assertNotEqual(instance, idempotency)
        self.assertNotEqual(requests[0][1], requests[1][1])
