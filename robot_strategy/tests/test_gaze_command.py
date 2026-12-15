"""人脸注视的 CLI、父子进程契约和运动 lane 离线测试。"""
import json
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from robot_strategy import team_motion
from robot_strategy.team_agent import DAgent
import test_team_motion

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'gaze_action.py'


class GazeCommandTest(unittest.TestCase):
    def setUp(self):
        fixture = test_team_motion.TeamMotionTest()
        fixture.setUp()
        self.command, self.path = fixture.command, fixture.path
        self.client, self.motion = fixture.client, fixture.motion
        self.running = fixture.running
        self.command['payload'] = dict(action='look_at_person', reason='thinking')
        fixture.public.update(mode='player_hides', phase='waiting_answer')
        self.motion.person_gaze = True
        self.motion.script = SCRIPT.with_name('head_action.py')

    def test_cli_defaults_to_preview_and_requires_valid_explicit_run(self):
        def cli(*args):
            return subprocess.run([sys.executable, '-I', '-X', 'utf8', str(SCRIPT), *args],
                                  capture_output=True, text=True, encoding='utf-8', timeout=5)
        preview = cli('look_at_person')
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertEqual(json.loads(preview.stdout)['status'], 'preview_only')
        for args in (('--run', '--probe'), ('--run', '--max-seconds', '4'),
                     ('--max-seconds', 'NaN')):
            self.assertEqual(cli('look_at_person', *args).returncode, 2)
        disabled = cli('search_card', '--run')
        self.assertEqual(disabled.returncode, 1)
        self.assertEqual(json.loads(disabled.stdout)['code'], 'CAPABILITY_UNAVAILABLE')

    def test_capability_requires_robot_opt_in(self):
        for mode, enable, expected in (('robot', True, True), ('robot', False, False),
                                       ('mock', True, False)):
            self.motion.person_gaze = enable
            agent = DAgent(self.client, mode, self.motion)
            self.assertEqual(agent.lanes, ('strategy', 'motion'))
            agent.heartbeat()
            caps = self.client.event.call_args.args[1]['capabilities']
            self.assertEqual('motion.look_at_person' in caps, expected)
            self.assertNotIn('motion.search_card', caps)

    @patch.object(team_motion.subprocess, 'Popen')
    def test_only_exact_terminal_settled_is_success(self, launch):
        proc = launch.return_value
        proc.returncode = 0
        correct = dict(action='look_at_person', status='controller_completed', settled=True)
        proc.communicate.return_value = (json.dumps(correct).encode(), None)
        outcome = self.motion(self.command, self.path, time.monotonic())
        self.assertEqual(outcome['result'], dict(action='look_at_person', executed=True, settled=True))
        argv = launch.call_args.args[0]
        self.assertEqual(argv[4:7], [str(SCRIPT), 'look_at_person', '--max-seconds'])
        self.assertGreater(float(argv[7]), 5)
        self.assertLess(float(argv[7]), self.running['remaining_ms'] / 1000)
        self.assertEqual(argv[8:], ['--gaze-backend', 'hog320', '--run'])
        for incorrect in (dict(correct, settled=False), dict(correct, settled=1),
                          dict(correct, action='nod'), dict(action='look_at_person',
                                                            status='controller_completed')):
            proc.communicate.return_value = (json.dumps(incorrect).encode(), None)
            outcome = self.motion(self.command, self.path, time.monotonic())
            self.assertEqual(outcome['error']['code'], 'EXECUTOR_STATE_UNKNOWN')
            self.assertIs(outcome['error']['settled'], False)

    @patch.object(team_motion.subprocess, 'Popen')
    def test_cancellation_signals_child_and_waits_for_confirmed_return(self, launch):
        proc = launch.return_value
        proc.returncode = 1
        calls = 0

        def communicate(**kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                self.running['cancel_requested'] = True
                raise subprocess.TimeoutExpired('gaze', 0.2)
            proc.send_signal.assert_called_once_with(signal.SIGTERM)
            return b'{"status":"failed","action":"look_at_person","code":"CANCELLED","settled":true}', None

        proc.communicate.side_effect = communicate
        outcome = self.motion(self.command, self.path, time.monotonic())
        self.assertEqual(outcome['status'], 'cancelled')
        self.assertIs(outcome['error']['settled'], True)
        proc.kill.assert_not_called()

    @patch.object(team_motion.subprocess, 'Popen')
    def test_hard_timeout_kills_stuck_process_and_never_releases_lane(self, launch):
        proc = launch.return_value
        proc.communicate.return_value = (b'{"status":"started","action":"look_at_person"}', None)
        with patch.object(team_motion.time, 'monotonic', side_effect=[0, 10]):
            outcome = self.motion.run_gaze(self.path, deadline=8)
        proc.kill.assert_called_once()
        self.assertIs(outcome['error']['settled'], False)
        self.running['status'] = 'accepted'
        agent = DAgent(self.client, 'robot', lambda *args: outcome)
        self.assertFalse(agent.run_task('motion', self.command))
        self.assertTrue(agent.unknown_motion)
        self.assertEqual(self.client.event.call_args.args[0], 'task.result')
        self.assertEqual(self.client.event.call_args.args[1]['error']['code'], 'EXECUTOR_STATE_UNKNOWN')

    @patch.object(team_motion.subprocess, 'Popen')
    def test_gaze_stale_or_disabled_never_starts(self, launch):
        self.running['cancel_requested'] = True
        self.assertIs(self.motion(self.command, self.path, time.monotonic())['error']['settled'], False)
        self.running['cancel_requested'] = False
        self.motion.person_gaze = False
        self.assertIs(self.motion(self.command, self.path, time.monotonic())['error']['settled'], False)
        launch.assert_not_called()

    @patch.object(team_motion.subprocess, 'Popen')
    def test_legacy_shake_keeps_head_cli_and_old_receipt(self, launch):
        proc = launch.return_value
        proc.returncode = 0
        proc.communicate.return_value = (b'{"status":"controller_completed","action":"shake"}', None)
        self.command['payload'] = dict(action='shake', reason='spoken_answer')
        self.motion.lively = True
        outcome = self.motion(self.command, self.path, time.monotonic())
        self.assertEqual(outcome['result'], dict(action='shake', executed=True))
        self.assertEqual(launch.call_args.args[0][-3:], ['shake', '--lively', '--run'])
