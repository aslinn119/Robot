"""Browser-owned V2 lifecycle through real HTTP and D, synthetic speech/camera."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from uuid import uuid4

from test_v2_session_integration import SessionLab, REPO
import test_v2_session_integration as integration
from run_mock_acceptance import Refusal


class ConsoleSessionTests(unittest.TestCase):
    def setUp(self):
        self.lab = SessionLab()
        self.addCleanup(self.lab.close)
        out = (Path(self.lab.temp.name) / 'console-d.log').open('w', encoding='utf-8')
        self.addCleanup(out.close)
        self.d = subprocess.Popen([sys.executable, '-B', '-u',
            str(REPO / 'robot_strategy/scripts/d_team_agent.py'), '--server', self.lab.base,
            '--strategy-only', '--v2-session'], env=dict(os.environ, ROBAN_TOKEN_D=self.lab.tokens['D']),
            stdout=out, stderr=subprocess.STDOUT)
        self.addCleanup(integration.V2SessionIntegration().stop_process, self.d)
        integration.V2SessionIntegration().wait_ready(self.lab)

    def snapshot(self):
        return self.lab.call('/api/v1/operator/v2-session')['data']

    def send(self, action='start', **options):
        body = dict(request_id=uuid4().hex, server_instance_id=self.lab.c.instance, revision=self.snapshot()['revision'], action=action, options=options)
        return body, self.lab.call('/api/v1/operator/v2-session', body=body)

    def start(self, voice=False, voice_next=False, questions=0):
        return self.send(mode='robot_hides', runtime_mode='mock', rule_source='voice' if voice else 'manual',
                         max_questions=questions, max_lies=0, voice_next=voice_next)

    def wait_phase(self, phase):
        end = time.monotonic() + 8
        while time.monotonic() < end:
            value = self.snapshot()
            if value['phase'] == phase:
                return value
            if value['phase'] == 'error':
                self.fail(str(value))
            self.lab.beat('A'); self.lab.beat('B')
            time.sleep(.05)
        self.fail('Did not reach ' + phase + ': ' + str(value))

    def finish(self, questions=0):
        integration.V2SessionIntegration().finish_robot_hides(self.lab, questions=questions)
        self.lab.prompt()  # Official recap, not a browser-generated success.

    def count(self, value):
        self.lab.prompt()
        cmd = self.lab.take('A')
        p = cmd['payload']
        self.lab.done(cmd, dict(intent='unsupported', answer=None, number=None, comparison=None,
            pending_id=p['pending_id'], pending_version=p['pending_version'], question_id=p['question_id'],
            utterance=str(value), parser='manual_mock', reason=None))

    def test_manual_recap_keep_new_player_and_replay(self):
        body, response = self.start()
        self.assertTrue(response['data']['accepted'])
        self.assertTrue(self.lab.call('/api/v1/operator/v2-session', body=body)['replayed'])
        self.wait_phase('playing')
        self.assertEqual(self.lab.state()['rules']['max_questions'], 0)
        with self.assertRaises(Refusal) as error:
            self.start()
        self.assertEqual(error.exception.code, 'V2_SESSION_BUSY')
        self.finish()
        snapshot = self.wait_phase('awaiting_next')
        self.assertEqual(snapshot['recap_status'], 'succeeded')
        self.assertTrue(snapshot['review']['summary'])
        text = json.dumps(snapshot)
        self.assertNotIn('player_id', text)
        self.assertNotIn('anon-', text)
        self.assertNotIn(self.lab.tokens['C'], text)
        first = snapshot['game_id']
        self.send('next_keep')
        self.wait_phase('playing')
        self.assertNotEqual(first, self.lab.state()['game_id'])
        self.finish()
        self.wait_phase('awaiting_next')
        self.send('new_player')
        self.wait_phase('idle')
        self.assertIsNone(self.snapshot()['review'])

    def test_confirm_busy_heartbeat_then_ready(self):
        from network_v1.transport import ProtocolError
        original = self.lab.c.create_game
        calls = []
        def delayed(role, body, key):
            calls.append((key, body['rules']))
            if len(calls) <= 2:
                raise ProtocolError(503, 'MODULE_NOT_READY')
            return original(role, body, key)
        self.lab.c.create_game = delayed
        self.start(voice=True)
        self.count(6); self.count(1)
        self.lab.prompt(); self.lab.input('confirm')
        self.wait_phase('playing')
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(set(k for k, _ in calls)), 1)
        self.assertTrue(all(r['max_questions']==6 and r['max_lies']==1 for _,r in calls))
        self.assertEqual(len(self.lab.call('/api/v1/games')['data']['games']), 1)

    def test_voice_rules_confirm_then_cancel_next(self):
        self.start(voice=True, voice_next=True)
        self.count(0); self.count(0)
        self.assertIsNone(self.lab.state())
        self.lab.prompt(); self.lab.input('confirm')
        self.wait_phase('playing')
        self.finish()
        self.lab.input('cancel')
        self.assertEqual(self.wait_phase('awaiting_next')['next_status'], 'cancelled')
        self.assertEqual(len(self.lab.call('/api/v1/games')['data']['games']), 1)

    def test_spoken_continue_starts_exactly_one_more_game(self):
        self.start(voice_next=True)
        first = self.wait_phase('playing')['game_id']
        self.finish()
        self.wait_phase('confirming_next')
        cmd = self.lab.take('A')
        p = cmd['payload']
        self.lab.done(cmd, dict(intent='unsupported', answer=None, number=None, comparison=None,
            pending_id=p['pending_id'], pending_version=p['pending_version'], question_id=p['question_id'],
            utterance='继续。', parser='rule', reason='unsupported'))
        self.assertNotEqual(first, self.wait_phase('playing')['game_id'])
        self.assertEqual(len(self.lab.call('/api/v1/games')['data']['games']), 2)
        self.finish()
        self.lab.input('cancel')
        self.wait_phase('awaiting_next')

    def test_conflicting_confirmation_does_not_restart(self):
        self.start(voice_next=True)
        self.wait_phase('playing')
        self.finish()
        cmd = self.lab.take('A')
        p = cmd['payload']
        self.lab.done(cmd, dict(intent='confirm', answer=None, number=None, comparison=None,
            pending_id=p['pending_id'], pending_version=p['pending_version'], question_id=p['question_id'],
            utterance='我不想继续。', parser='rule', reason=None))
        self.assertEqual(self.wait_phase('awaiting_next')['next_status'], 'unclear')
        self.assertEqual(len(self.lab.call('/api/v1/games')['data']['games']), 1)

    def test_voice_rules_cancel_does_not_create(self):
        self.start(voice=True)
        self.count('最多问七次吧。'); self.count('说谎一次')
        self.lab.prompt(); self.lab.input('cancel')
        self.wait_phase('idle')
        self.assertIsNone(self.lab.state())

    def test_voice_failure_does_not_create_or_fake_success(self):
        self.start(voice=True)
        self.lab.prompt()
        command = self.lab.take('A')
        self.lab.fail(command, 'ASR_FAILED')
        end = time.monotonic() + 5
        while time.monotonic() < end and self.snapshot()['phase'] != 'error':
            time.sleep(.05)
        self.assertEqual(self.snapshot()['error'], 'ASR_FAILED')
        self.assertIsNone(self.lab.state())

    def test_auth_validation_and_stale_revision(self):
        for role in 'ABD':
            with self.assertRaises(Refusal) as error:
                self.lab.call('/api/v1/operator/v2-session', role)
            self.assertEqual(error.exception.status, 403)
        with self.assertRaises(Refusal) as error:
            self.send(mode='robot_hides', runtime_mode='mock', rule_source='manual',
                      max_questions=2, max_lies=3, voice_next=False)
        self.assertEqual(error.exception.code, 'INVALID_RULES')
        body, _ = self.start()
        changed = dict(body, options=dict(body['options'], max_questions=1))
        with self.assertRaises(Refusal) as error:
            self.lab.call('/api/v1/operator/v2-session', body=changed)
        self.assertEqual(error.exception.code, 'REQUEST_CONFLICT')
        changed = dict(body, request_id=uuid4().hex)
        with self.assertRaises(Refusal) as error:
            self.lab.call('/api/v1/operator/v2-session', body=changed)
        self.assertEqual(error.exception.code, 'STALE_INPUT')
        changed = dict(body, request_id=uuid4().hex, server_instance_id=uuid4().hex)
        with self.assertRaises(Refusal) as error:
            self.lab.call('/api/v1/operator/v2-session', body=changed)
        self.assertEqual(error.exception.code, 'SERVER_RESTARTED')
        with self.assertRaises(Refusal) as error:
            self.lab.call('/api/v1/operator/v2-session', 'D', body)
        self.assertEqual(error.exception.code, 'FORBIDDEN')

    def test_three_games_memory_and_accept_difficulty(self):
        self.start(questions=7)
        for index in range(3):
            self.wait_phase('playing')
            self.finish(questions=6)
            review = self.wait_phase('awaiting_next')['review']
            if index < 2:
                self.send('next_keep')
        self.assertTrue(review['recommendation']['changed'])
        self.assertEqual(review['recommendation']['rules']['max_questions'], 6)
        self.send('next_accept')
        snapshot = self.wait_phase('playing')
        self.assertEqual(snapshot['rules']['max_questions'], 6)
        self.assertEqual(self.lab.state()['rules']['max_questions'], 6)


class ReadinessTests(unittest.TestCase):
    def test_wait_and_refusals(self):
        import threading
        from types import SimpleNamespace
        from network_v1.console_session import LocalClient
        from network_v1.transport import ProtocolError
        for code, unknown, stop, expected in [
                ('MODULE_NOT_READY',False,False,'MODULE_NOT_READY'),
                ('MODULE_OFFLINE',False,False,'MODULE_OFFLINE'),
                ('MODULE_NOT_READY',True,False,'MODULE_NOT_READY'),
                ('MODULE_NOT_READY',False,True,'SESSION_STOPPED'),
                ('GAME_ACTIVE',False,False,'GAME_ACTIVE')]:
            calls=[]; updates=[]; closed=threading.Event()
            def refuse(*args):
                calls.append(args)
                raise ProtocolError(503,code)
            def update(**fields):
                updates.append(fields)
                if stop:closed.set()
            c=SimpleNamespace(instance='demo', lock=threading.RLock(), create_game=refuse,
                modules={r:dict(status='ready',active_command_ids=['old'] if r=='A' else []) for r in 'ABD'},
                tasks={'x':dict(executor_state='unknown')} if unknown else {})
            client=LocalClient(c,closed,update);client.READY_WAIT=.05
            with self.assertRaises(ProtocolError) as e:
                client._create_when_ready(dict(runtime_mode='robot',rules={}), 'same')
            self.assertEqual(e.exception.code,expected)
            self.assertEqual(len(calls),1)
            if updates:self.assertEqual(updates[0]['waiting_modules'],['A'])
            self.assertEqual(bool(updates),code=='MODULE_NOT_READY' and not unknown)
