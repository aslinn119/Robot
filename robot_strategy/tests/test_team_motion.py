"""覆盖动作指令到启动和回执的关键分支，不连接机器人。"""
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from robot_strategy.team_agent import DAgent, MotionUncertain, RefereeClient, RefereeError
from robot_strategy.team_motion import MotionHandler


class TeamMotionTest(unittest.TestCase):
    def setUp(self):
        self.command = dict(protocol_version='1.0', target='D', command_type='motion.execute',
                            command_id='a' * 32, game_id='b' * 32, input_epoch=2,
                            timeout_ms=10000, payload={'action': 'nod', 'reason': 'spoken_answer'})
        self.public = dict(game_id=self.command['game_id'], input_epoch=2, paused=False,
                           phase='waiting_question', runtime_mode='robot', mode='robot_hides',
                           final_submission=None, result=None)
        self.running = dict(status='running', cancel_requested=False, remaining_ms=9000,
                            executor_state='busy')
        self.client = Mock()
        self.client.request.side_effect = lambda path, **kwargs: (
            {'state': self.public} if path == '/state/public' else self.running
        )
        self.motion = MotionHandler(self.client, 'robot', Path('head_action.py'))
        self.path = '/commands/' + self.command['command_id']

    def invoke(self):
        return self.motion(self.command, self.path, time.monotonic())

    @patch('robot_strategy.team_motion.subprocess.Popen')
    def test_cancelled_or_old_action_sends_no_joint_command(self, launch):
        self.running['cancel_requested'] = True
        self.assertEqual(self.invoke()['status'], 'cancelled')
        self.running['cancel_requested'] = False
        self.public['input_epoch'] += 1
        self.assertEqual(self.invoke()['status'], 'cancelled')
        launch.assert_not_called()

    @patch('robot_strategy.team_motion.subprocess.Popen')
    def test_runtime_mode_mismatch_sends_no_joint_command(self, launch):
        self.public['runtime_mode'] = 'mock'
        self.assertEqual(self.invoke()['error']['code'], 'ACTION_FAILED')
        launch.assert_not_called()

    @patch('robot_strategy.team_motion.subprocess.Popen')
    def test_card_action_requires_calibration_in_robot_mode(self, launch):
        self.command['payload'] = {'action': 'look_at_cards', 'reason': 'observe'}
        self.assertEqual(self.invoke()['error']['code'], 'ACTION_UNSUPPORTED')
        launch.assert_not_called()

    def test_result_and_recovery_actions_use_protocol_names(self):
        with patch.object(self.motion, 'run_head') as execute:
            for action, reason, script, phase, paused in (
                    ('celebrate', 'result', 'celebrate', 'finished', False),
                    ('reset_pose', 'recovery', 'center', 'paused', True)):
                self.command['payload'] = dict(action=action, reason=reason)
                self.public.update(phase=phase, paused=paused)
                self.public['result'] = {'outcome': 'hider_win'}
                execute.return_value = dict(status='success', result=dict(action=script, executed=True), error=None)
                self.assertEqual(self.invoke()['result'], {'action': action, 'executed': True})
                self.assertEqual(execute.call_args.args[0], script)

    @patch('robot_strategy.team_motion.subprocess.Popen')
    def test_card_observation_uses_calibration_only_in_allowed_stages(self, launch):
        self.motion.card_target = (0., 10.)
        self.command['payload'] = dict(action='look_at_cards', reason='observe')
        self.public.update(mode='player_hides', phase='reveal_capture')
        self.assertEqual(self.invoke()['status'], 'cancelled')
        self.public.update(phase='waiting_strategy', final_submission=7)
        self.assertEqual(self.invoke()['status'], 'cancelled')
        launch.assert_not_called()
        self.public['phase'] = 'reveal_capture'
        launch.return_value.returncode = 0
        launch.return_value.communicate.return_value = (
            b'{"status":"controller_completed","action":"look_at_cards"}\n', None)
        self.assertEqual(self.invoke()['status'], 'success')
        self.assertEqual(launch.call_args.args[0][-5:], ['look_at_cards', '--card-target', '0.0', '10.0', '--run'])

    def test_result_gestures_follow_the_robot_role_and_require_opt_in(self):
        self.command['payload'] = dict(action='bow', reason='result')
        self.public.update(phase='finished', result={'outcome': 'guesser_win'})
        self.assertEqual(self.invoke()['error']['code'], 'ACTION_UNSUPPORTED')
        self.motion.result_style = 'full-body'
        with patch.object(self.motion, 'run_action', return_value={'status': 'success'}) as run:
            self.assertEqual(self.invoke()['result'], {'action': 'bow', 'executed': True})
            self.assertEqual(run.call_args.args[:3], (Path('game_gesture.py'), 'lose', ['--managed']))
            self.public['mode'] = 'player_hides'
            self.assertEqual(self.invoke()['status'], 'cancelled')
            self.command['payload']['action'] = 'celebrate'
            self.assertEqual(self.invoke()['result'], {'action': 'celebrate', 'executed': True})
            self.assertEqual(run.call_args.args[:3], (Path('game_gesture.py'), 'win_fast', ['--managed']))
            self.public['result']['outcome'] = 'invalid'
            self.assertEqual(self.invoke()['status'], 'cancelled')
            self.assertEqual(run.call_count, 2)

    def test_think_requires_full_body_and_returns_to_center(self):
        self.command['payload'] = dict(action='think', reason='thinking')
        self.public.update(mode='player_hides', phase='waiting_answer')
        # 默认 head 模式：全身思考未启用
        self.assertEqual(self.invoke()['error']['code'], 'ACTION_UNSUPPORTED')
        self.motion.result_style = 'full-body'
        with patch.object(self.motion, 'run_action', return_value={'status': 'success'}) as run, \
                patch.object(self.motion, 'run_head', return_value={'status': 'success'}) as head:
            self.assertEqual(self.invoke()['result'], {'action': 'think', 'executed': True})
            self.assertEqual(run.call_args.args[:3], (Path('game_gesture.py'), 'think', ['--managed']))
            self.assertEqual(head.call_args.args[0], 'center')
        # 非 player_hides/waiting_answer 阶段：取消且不下发
        self.public['phase'] = 'waiting_question'
        with patch.object(self.motion, 'run_action', return_value={'status': 'success'}) as run:
            self.assertEqual(self.invoke()['status'], 'cancelled')
            run.assert_not_called()

    @patch('robot_strategy.team_motion.subprocess.Popen')
    def test_only_controller_completion_returns_success(self, launch):
        process = launch.return_value
        process.returncode = 0
        process.communicate.return_value = (
            b'{"status":"started","action":"nod"}\n'
            b'{"status":"controller_completed","action":"nod","physical_verified":false}\n', None
        )
        self.assertEqual(self.invoke()['result'], {'action': 'nod', 'executed': True})
        self.assertEqual(launch.call_args.args[0][-2:], ['nod', '--run'])
        process.communicate.return_value = (b'{"status":"sdk_returned"}\n', None)
        with self.assertRaises(MotionUncertain):
            self.invoke()

    @patch('robot_strategy.team_motion.subprocess.Popen')
    def test_timeout_blocks_motion_without_reporting_idle(self, launch):
        process = launch.return_value
        process.communicate.return_value = (b'{"status":"started","action":"nod"}\n', None)
        with patch('robot_strategy.team_motion.time.monotonic', return_value=2):
            with self.assertRaisesRegex(MotionUncertain, 'ACTION_TIMEOUT'):
                self.motion.run_head('nod', self.path, deadline=1.5)
        process.kill.assert_called_once()

        self.running['status'] = 'accepted'
        motion = Mock(side_effect=MotionUncertain('ACTION_TIMEOUT'))
        agent = DAgent(self.client, 'robot', motion)
        self.assertFalse(agent.run_task('motion', self.command))
        self.assertEqual([call.args[0] for call in self.client.event.call_args_list],
                         ['task.accepted', 'task.started'])
        agent.heartbeat()
        self.assertEqual(self.client.event.call_args.args[1]['module_status'], 'unknown')

    @patch('robot_strategy.team_motion.subprocess.Popen')
    def test_startup_timeout_without_joint_commands_reports_failure(self, launch):
        launch.return_value.communicate.return_value = b'', None
        with patch('robot_strategy.team_motion.time.monotonic', return_value=2):
            outcome = self.motion.run_head('nod', self.path, deadline=1.5)
        self.assertEqual(outcome['status'], 'failed')
        self.assertEqual(outcome['error']['code'], 'ACTION_TIMEOUT')

    def test_duplicate_pull_runs_motion_once(self):
        self.running['status'] = 'accepted'
        motion = Mock(return_value=dict(status='success', result={'action': 'nod', 'executed': True}, error=None))
        agent = DAgent(self.client, 'robot', motion)

        def pull(path):
            if path == self.path:
                return self.running
            return {'command': self.command}

        self.client.request.side_effect = pull
        self.client.next_command.side_effect = lambda lane: pull('/next')['command']
        with patch.object(agent.stop, 'wait', side_effect=[None, None]) as wait:
            wait.side_effect = lambda _: agent.stop.set() if wait.call_count == 2 else None
            agent.run_lane('motion')
        motion.assert_called_once()

    def test_discarded_result_does_not_stop_the_strategy_lane(self):
        self.running['status'] = 'accepted'
        agent = DAgent(self.client, 'mock', None)
        strategy_command = dict(self.command, command_type='strategy.decide')
        agent.strategy = Mock(return_value={'status': 'success', 'result': {}, 'error': None})

        def event(kind, *args):
            if kind == 'task.result':
                raise RefereeError('COMMAND_NOT_RUNNABLE')

        self.client.event.side_effect = event
        self.assertTrue(agent.run_task('strategy', strategy_command))
        self.assertFalse(agent.active)
        self.assertFalse(agent.stop.is_set())

    def test_strategy_only_heartbeat_reports_no_motion_capability(self):
        agent = DAgent(self.client, 'mock', None)
        agent.heartbeat()
        payload = self.client.event.call_args.args[1]
        self.assertEqual(payload['capabilities'], ['strategy.decide'])
        self.assertEqual(payload['runtime_mode'], 'mock')
        self.assertEqual(agent.lanes, ('strategy',))

    def test_preflight_reads_health_and_each_lane_without_events(self):
        client = RefereeClient('http://127.0.0.1:8780', 'test-token')
        responses = [{'protocol_version': '1.0'}, {'command': None}, {'command': None}]
        with patch.object(client, 'request', side_effect=responses) as request:
            self.assertEqual(client.check(('strategy', 'motion')), responses[0])
            self.assertEqual([call.args[0] for call in request.call_args_list], [
                '/health',
                '/modules/D/commands/next?lane=strategy&wait_ms=0',
                '/modules/D/commands/next?lane=motion&wait_ms=0',
            ])
        with self.assertRaises(ValueError):
            RefereeClient('http://127.0.0.1:8780', '错误令牌')
