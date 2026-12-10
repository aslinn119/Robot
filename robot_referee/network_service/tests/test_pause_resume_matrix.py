"""Pause/resume regression checks using real coordinator lifecycle events."""
import unittest
import test_listen_recovery as fixtures


class PauseResumeMatrixTests(unittest.TestCase):
    def build(self):
        f = fixtures.ListenRecoveryTests('runTest')
        f.setUp()
        self.addCleanup(f.doCleanups)
        return f

    def test_resume_repeats_locked_question_without_new_strategy_or_count(self):
        f = self.build()
        question = dict(f.c.state['locked_question'])
        f.c.control('pause')
        f.fail(f.listen, 'CANCELLED')
        f.c.control('resume')
        speech = f.take()
        text = speech['payload']['text']
        self.assertIn(str(question['number']), text)
        self.assertIn({'gt':'大于', 'lt':'小于', 'eq':'等于'}[question['comparison']], text)
        self.assertEqual(f.c.state['locked_question'], question)
        self.assertEqual(f.c.state['remaining_questions'], 7)
        f.done(speech, {'spoken': True})
        listen = f.take()
        self.assertEqual(listen['payload']['question_id'], question['question_id'])

    def test_all_executors_wait_for_terminal_without_opening_paused_listen(self):
        for role, kind in [('A','speech.say'), ('B','vision.capture'), ('B','registration.confirm'), ('D','motion.execute'), ('D','strategy.decide')]:
            for lifecycle in ('accepted', 'running'):
                with self.subTest(role=role, kind=kind, lifecycle=lifecycle):
                    f = self.build()
                    # Isolate executor lifecycle from its business payload.
                    if role == 'B':
                        f.ids['B'] = 'b' * 32
                        f.event('B', 'module.heartbeat', dict(instance_id=f.ids['B'],module_status='ready',active_command_ids=[],capabilities=['vision.capture','registration.confirm'],runtime_mode='mock'))
                    payload = {'text':'test', 'purpose':'feedback', 'answer_id':None, 'sync_group_id':None} if kind == 'speech.say' else {'action':'nod','reason':'spoken_answer','answer_id':None,'sync_group_id':None} if kind == 'motion.execute' else {}
                    cid = f.c.command(kind, payload)
                    command = f.c.tasks[cid]['command']
                    f.event(role, 'task.accepted', {}, command)
                    if lifecycle == 'running':
                        f.event(role, 'task.started', {}, command)
                    f.c.control('pause')
                    f.fail(f.listen, 'CANCELLED')
                    epoch = f.c.state['input_epoch']
                    self.assertFalse(any(t['status']=='queued' and t['command']['command_type']=='speech.listen' for t in f.c.tasks.values()))
                    f.c.control('resume')
                    self.assertTrue(f.c.state['paused'])
                    self.assertTrue(f.c.tasks[cid]['cancel_requested'])
                    f.fail(command, 'CANCELLED')
                    f.c.tick()
                    self.assertFalse(f.c.state['paused'])
                    self.assertEqual(f.c.state['input_epoch'], epoch + 1)
                    self.assertEqual(f.c.state['remaining_questions'], 7)

    def test_b_resume_rebuilds_only_b_work_and_keeps_private_value_off_speech(self):
        for phase in ('registration_capture', 'registration_confirm', 'reveal_capture'):
            with self.subTest(phase=phase):
                f = self.build()
                f.c.state['phase'] = phase
                f.c.state['mode'] = 'robot_hides' if phase.startswith('registration') else 'player_hides'
                f.c.candidate = dict(id='c'*32, version=1, value=8, evidence_id='e'*32)
                f.c.control('pause')
                f.fail(f.listen, 'CANCELLED')
                f.c.control('resume')
                self.assertFalse(f.c.state['paused'])
                queued = [t['command'] for t in f.c.tasks.values() if t['status']=='queued']
                self.assertEqual(len(queued), 1)
                command = queued[0]
                self.assertEqual(command['target'], 'B')
                self.assertEqual(command['input_epoch'], f.c.state['input_epoch'])
                self.assertEqual(command['command_type'], 'registration.confirm' if phase=='registration_confirm' else 'vision.capture')
                if phase=='registration_confirm':
                    self.assertNotEqual(command['payload']['candidate_id'], 'c'*32)
                    self.assertEqual(command['payload']['candidate_version'], 2)

    def test_exit_cancels_requested_resume_and_late_terminal_cannot_restart(self):
        f = self.build()
        f.c.control('pause')
        f.c.control('resume')
        f.c.control('exit')
        f.fail(f.listen, 'CANCELLED')
        f.c.tick()
        self.assertEqual(f.c.state['phase'], 'finished')
        self.assertFalse(f.c.state.get('resume_requested'))
        self.assertFalse(any(t['status']=='queued' and t['command']['command_type']=='speech.listen' for t in f.c.tasks.values()))

    def test_resumed_final_confirmation_restates_original_guess_and_binding(self):
        f = self.build()
        f.c.state.update(phase='waiting_final_confirm',pending=dict(kind='final_submit',number=7,pending_id='f'*32,pending_version=1,comparison=None,answer=None))
        f.c.control('pause')
        f.fail(f.listen, 'CANCELLED')
        f.c.control('resume')
        speech = f.take()
        self.assertIn('7', speech['payload']['text'])
        self.assertIn('确认', speech['payload']['text'])
        self.assertIsNone(f.c.state['final_submission'])
        f.done(speech, {'spoken':True})
        listen = f.take()
        self.assertEqual(listen['payload']['pending_id'], f.c.state['pending']['pending_id'])
        self.assertNotEqual(listen['payload']['pending_id'], 'f'*32)
        self.assertEqual(f.c.state['remaining_questions'], 7)

if __name__ == '__main__':
    unittest.main()
